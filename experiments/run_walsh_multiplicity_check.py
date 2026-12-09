from __future__ import annotations

import csv
import hashlib
import json
import pathlib
from typing import Dict, List

import numpy as np
from scipy import stats

ROOT = pathlib.Path(__file__).resolve().parents[1]
RES_DIR = ROOT / "experiments" / "results"

FACTORS = ["backup", "iam", "health", "runbook"]
NON_EMPTY_TERMS = [
    ("backup", (1, 0, 0, 0)),
    ("iam", (0, 1, 0, 0)),
    ("health", (0, 0, 1, 0)),
    ("runbook", (0, 0, 0, 1)),
    ("backup x iam", (1, 1, 0, 0)),
    ("backup x health", (1, 0, 1, 0)),
    ("backup x runbook", (1, 0, 0, 1)),
    ("iam x health", (0, 1, 1, 0)),
    ("iam x runbook", (0, 1, 0, 1)),
    ("health x runbook", (0, 0, 1, 1)),
    ("backup x iam x health", (1, 1, 1, 0)),
    ("backup x iam x runbook", (1, 1, 0, 1)),
    ("backup x health x runbook", (1, 0, 1, 1)),
    ("iam x health x runbook", (0, 1, 1, 1)),
    ("backup x iam x health x runbook", (1, 1, 1, 1)),
]


def holm_bonferroni(pvals: List[float]) -> List[float]:
    m = len(pvals)
    order = np.argsort(pvals)
    adj = np.empty(m, dtype=float)
    running_max = 0.0
    for rank, idx in enumerate(order):
        val = (m - rank) * pvals[idx]
        running_max = max(running_max, val)
        adj[idx] = min(1.0, running_max)
    return adj.tolist()


def compute_walsh_blocks(csv_path: pathlib.Path, faults_order: List[str]) -> Dict[str, Dict[str, np.ndarray]]:
    # Map (fault, replicate, tuple(bits)) -> total_rto_s
    data: Dict[str, Dict[int, Dict[tuple, float]]] = {f: {} for f in faults_order}
    with csv_path.open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            fault = row["fault"]
            rep = int(row["replicate"])
            bits = (int(row["backup"]), int(row["iam"]), int(row["health"]), int(row["runbook"]))
            data[fault].setdefault(rep, {})[bits] = float(row["total_rto_s"]) * 1000.0  # ms

    out: Dict[str, Dict[str, np.ndarray]] = {}
    for fault in faults_order:
        reps = sorted(data[fault].keys())
        out[fault] = {}
        for tname, mask in NON_EMPTY_TERMS:
            vals = []
            for rep in reps:
                arm_map = data[fault][rep]
                # Standard 2^4 factorial contrast: 1/8 * sum_{x in {0,1}^4} y(x) * (-1)^(|mask| - sum(mask_i * x_i))
                # Equivalently, let s_i = 2*x_i - 1 in {-1, +1}; average over +1 minus average over -1
                pos = []
                neg = []
                for bits, y in arm_map.items():
                    prod = 1
                    for m, b in zip(mask, bits):
                        if m:
                            prod *= 1 if b == 1 else -1
                    if prod == 1:
                        pos.append(y)
                    else:
                        neg.append(y)
                vals.append(float(np.mean(pos) - np.mean(neg)))
            out[fault][tname] = np.array(vals, dtype=float)
    return out


def main() -> None:
    dc_csv = RES_DIR / "docker_compose_results.csv"
    lh_csv = RES_DIR / "dynamic_http_factorial_raw.csv"
    orig_walsh = RES_DIR / "docker_compose_walsh_effects.csv"

    # Verify against docker_compose_walsh_effects.csv (beta_ms = 0.5 * (mean_pos - mean_neg))
    orig_map = {}
    faults: List[str] = []
    with orig_walsh.open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["fault"] not in faults:
                faults.append(row["fault"])
            orig_map[(row["fault"], row["term"])] = (float(row["beta_ms"]), float(row["effect_ms"]))

    blocks = compute_walsh_blocks(dc_csv, faults)

    rows = []
    for fault in faults:
        pvals_15 = []
        tmp_rows = []
        for tname, mask in NON_EMPTY_TERMS:
            order = sum(mask)
            arr_beta = blocks[fault][tname] * 0.5
            n = len(arr_beta)
            mean_beta = float(np.mean(arr_beta))
            sd_beta = float(np.std(arr_beta, ddof=1))
            se_beta = sd_beta / np.sqrt(n)
            tstat, pval = stats.ttest_1samp(arr_beta, 0.0)
            ci_half = float(stats.t.ppf(0.975, df=n - 1) * se_beta)
            _, wilcox_p = stats.wilcoxon(arr_beta)
            orig_beta, orig_eff = orig_map[(fault, tname)]
            diff = abs(mean_beta - orig_beta)
            if diff > 1e-6:
                raise RuntimeError(f"Mismatch {fault}/{tname}: {mean_beta} vs {orig_beta}")
            pvals_15.append(float(pval))
            tmp_rows.append(
                {
                    "fault": fault,
                    "order": order,
                    "term": tname,
                    "beta_ms": mean_beta,
                    "effect_ms": orig_eff,
                    "beta_ci95_low_ms": mean_beta - ci_half,
                    "beta_ci95_high_ms": mean_beta + ci_half,
                    "t_stat": float(tstat),
                    "p_raw": float(pval),
                    "wilcoxon_p": float(wilcox_p),
                }
            )
        adj_15 = holm_bonferroni(pvals_15)
        for r, ap in zip(tmp_rows, adj_15):
            r["p_holm_15"] = ap
            rows.append(r)

    adj_60 = holm_bonferroni([r["p_raw"] for r in rows])
    for r, ap60 in zip(rows, adj_60):
        r["p_holm_60"] = ap60

    # Localhost outlier sensitivity on B*I (the +759.1 ms block-0 case) and all 4 main effects + B*I
    lh_blocks = compute_walsh_blocks(lh_csv, faults)
    lh_sens = []
    for fault in faults:
        for tname in ["backup", "iam", "health", "runbook", "backup x iam", "iam x runbook"]:
            arr = lh_blocks[fault][tname]
            mean_all = float(np.mean(arr))
            med_all = float(np.median(arr))
            trim10 = float(stats.trim_mean(arr, 0.10))
            _, p_all = stats.ttest_1samp(arr, 0.0)
            _, wil_all = stats.wilcoxon(arr)
            # Leave block 0 out
            arr_no0 = arr[1:]
            mean_no0 = float(np.mean(arr_no0))
            _, p_no0 = stats.ttest_1samp(arr_no0, 0.0)
            lh_sens.append(
                {
                    "fault": fault,
                    "term": tname,
                    "block0_ms": float(arr[0]),
                    "mean_all_ms": mean_all,
                    "median_ms": med_all,
                    "trim10_ms": trim10,
                    "p_ttest_all": float(p_all),
                    "p_wilcoxon_all": float(wil_all),
                    "mean_excl_b0_ms": mean_no0,
                    "p_ttest_excl_b0": float(p_no0),
                }
            )

    # Check auth_s vs actuation_s overlap in Docker Compose
    with dc_csv.open("r", encoding="utf-8") as f:
        dc_rows = list(csv.DictReader(f))
    sum_diffs_rb0 = [abs(float(r["total_rto_s"]) - (float(r["detection_s"]) + float(r["restore_s"]) + float(r["actuation_s"]))) for r in dc_rows if r["runbook"] == "0"]
    sum_diffs_rb1 = [abs(float(r["total_rto_s"]) - (float(r["detection_s"]) + float(r["restore_s"]) + float(r["actuation_s"]))) for r in dc_rows if r["runbook"] == "1"]
    auth_pos_rb0 = [float(r["auth_s"]) for r in dc_rows if r["runbook"] == "0" and float(r["auth_s"]) > 0]
    auth_pos_rb1 = [float(r["auth_s"]) for r in dc_rows if r["runbook"] == "1" and float(r["auth_s"]) > 0]

    out_csv = RES_DIR / "docker_compose_walsh_multiplicity.csv"
    with out_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    out_json = RES_DIR / "walsh_multiplicity_and_sensitivity.json"
    out_json.write_text(
        json.dumps(
            {
                "docker_compose_holm_significant_p60": [r for r in rows if r["p_holm_60"] < 0.05],
                "docker_compose_all_60": rows,
                "localhost_sensitivity": lh_sens,
                "timing_decomposition_gap_ms": {
                    "runbook_0_mean_init_overhead_ms": float(np.mean(sum_diffs_rb0) * 1000.0),
                    "runbook_1_mean_init_overhead_ms": float(np.mean(sum_diffs_rb1) * 1000.0),
                    "runbook_0_auth_mean_ms": float(np.mean(auth_pos_rb0) * 1000.0),
                    "runbook_1_auth_mean_ms": float(np.mean(auth_pos_rb1) * 1000.0),
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    manifest_path = ROOT / "experiments" / "manifest_sha256.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for p in (out_csv, out_json):
            rel = str(p.relative_to(ROOT / "experiments")).replace("\\", "/")
            manifest[rel] = {"bytes": p.stat().st_size, "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    print("=== HOLM-60 SIGNIFICANT TERMS IN DOCKER COMPOSE ===")
    for r in rows:
        if r["p_holm_60"] < 0.05 or r["p_raw"] < 0.05:
            print(
                f"{r['fault']:16s} | {r['term']:20s} | beta={r['beta_ms']:+7.2f} | eff={r['effect_ms']:+7.2f} | p_raw={r['p_raw']:.2e} | p_H15={r['p_holm_15']:.2e} | p_H60={r['p_holm_60']:.2e} | wil_p={r['wilcoxon_p']:.2e}"
            )
    print("\n=== LOCALHOST B*I SENSITIVITY ===")
    for r in lh_sens:
        if r["term"] == "backup x iam" or r["fault"] == "payment_outage":
            print(
                f"{r['fault']:16s} | {r['term']:5s} | b0={r['block0_ms']:+7.2f} | mean={r['mean_all_ms']:+7.2f} | trim10={r['trim10_ms']:+7.2f} | med={r['median_ms']:+7.2f} | p_all={r['p_ttest_all']:.3e} | mean_no0={r['mean_excl_b0_ms']:+7.2f} | p_no0={r['p_ttest_excl_b0']:.3e}"
            )


if __name__ == "__main__":
    main()
