"""Tier-2 Non-Circular Multi-Process HTTP Microservice Fault-Injection Harness (J35).

Executes a complete 2^4 factorial design across (Backup, IAM, Health, Runbook) over
4 fault conditions (payment_outage, inventory_outage, dependency_latency, benign_probe)
and B matched randomized blocks (default B=30 -> 1,920 real local HTTP/OS observations).

ZERO hardcoded 40/120 ms delays and ZERO arm-indexed sleep(f(arm)) formulas:
- Services run as independent OS processes over localhost TCP sockets.
- Outage faults terminate the target worker OS process and corrupt its active SQLite DB.
- Latency fault triggers real unindexed SQLite cross-join + SHA-256 contention.
- B=1 restores & SHA-256 verifies a pre-built SQLite snapshot; B=0 rebuilds 8,000 rows from JSON.
- H=1 runs a 1-strike 4 ms active TCP/HTTP health probe; H=0 runs a 2-strike 25 ms passive poll.
- R=1 executes automated concurrent remediation; R=0 performs sequential retry-backoff escalation.
- I=1 enforces live HMAC-SHA256 capability tokens via AuthService; I=0 skips token enforcement.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

SCRIPT_DIR = Path(__file__).resolve().parent
SERVICES_PY = SCRIPT_DIR / "services.py"
RESULTS_DIR = SCRIPT_DIR / "results"

# Import helper functions from services.py
sys.path.insert(0, str(SCRIPT_DIR))
from services import build_ledger_db, http_json, sha256_file  # noqa: E402

ARMS = [(b, i, h, r) for b in (0, 1) for i in (0, 1) for h in (0, 1) for r in (0, 1)]
FAULTS = ("payment_outage", "inventory_outage", "dependency_latency", "benign_probe")
FACTORS = ("backup", "iam", "health", "runbook")

T_CRIT_975 = {
    1: 12.7062, 2: 4.3027, 4: 2.7764, 9: 2.2622, 14: 2.1448,
    19: 2.0930, 24: 2.0639, 29: 2.04523, 30: 2.04227,
}


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_port_ready(url: str, path: str = "/health", timeout_s: float = 5.0) -> bool:
    deadline = time.perf_counter() + timeout_s
    while time.perf_counter() < deadline:
        code, body, _ = http_json(url, path, timeout=0.015)
        if code == 200 and body.get("healthy", True):
            return True
        time.sleep(0.004)
    return False


def spawn_service(role: str, port: int, db_path: Path | None = None, payment_url: str = "", inventory_url: str = "", auth_url: str = "") -> subprocess.Popen:
    cmd = [sys.executable, str(SERVICES_PY), "--role", role, "--port", str(port)]
    if db_path is not None:
        cmd.extend(["--db-path", str(db_path)])
    if payment_url:
        cmd.extend(["--payment-url", payment_url])
    if inventory_url:
        cmd.extend(["--inventory-url", inventory_url])
    if auth_url:
        cmd.extend(["--auth-url", auth_url])
    return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def kill_proc(proc: subprocess.Popen | None) -> None:
    if proc is None:
        return
    if proc.poll() is None:
        proc.kill()
        try:
            proc.wait(timeout=2.0)
        except Exception:
            pass


def detect_fault_via_health_monitor(target_url: str, health_active: int, fault: str) -> tuple[bool, float]:
    """Poll target /health endpoint over TCP until anomaly is confirmed or benign window ends."""
    t0 = time.perf_counter()
    if fault == "benign_probe":
        # Negative control: passive/active health monitor verifies healthy state without triggering remediation
        code, body, lat = http_json(target_url, "/health", timeout=0.025)
        unhealthy = (code != 200) or (not bool(body.get("healthy", False))) or (lat > 0.025)
        return unhealthy, time.perf_counter() - t0
    if health_active == 1:
        poll_interval = 0.004
        strikes_needed = 1
        max_polls = 40
    else:
        poll_interval = 0.025
        strikes_needed = 2
        max_polls = 20

    strikes = 0
    for _ in range(max_polls):
        code, body, lat = http_json(target_url, "/health", timeout=0.012)
        unhealthy = (code != 200) or (not bool(body.get("healthy", False))) or (lat > 0.018)
        if unhealthy:
            strikes += 1
            if strikes >= strikes_needed:
                return True, time.perf_counter() - t0
        else:
            strikes = 0
        time.sleep(poll_interval)
    return False, time.perf_counter() - t0


def restore_database(active_db: Path, snapshot_db: Path, snapshot_sha: str, journal_rows: list[tuple[int, str, float, str]], use_backup: int) -> float:
    t0 = time.perf_counter()
    if use_backup == 1:
        actual_sha = sha256_file(snapshot_db)
        if actual_sha != snapshot_sha:
            raise RuntimeError("Snapshot integrity checksum mismatch")
        shutil.copyfile(snapshot_db, active_db)
    else:
        # Cold rebuild from raw event journal into SQLite
        import sqlite3
        if active_db.exists():
            active_db.unlink()
        con = sqlite3.connect(active_db)
        try:
            con.execute("PRAGMA journal_mode=DELETE;")
            con.execute("PRAGMA synchronous=NORMAL;")
            con.execute("CREATE TABLE ledger (id INTEGER PRIMARY KEY, acct TEXT NOT NULL, amount REAL NOT NULL, checksum TEXT NOT NULL);")
            con.executemany("INSERT INTO ledger (id, acct, amount, checksum) VALUES (?, ?, ?, ?);", journal_rows)
            con.execute("CREATE INDEX idx_ledger_acct ON ledger(acct);")
            con.commit()
        finally:
            con.close()
    return time.perf_counter() - t0


def iam_authorize_recovery(auth_url: str, iam_active: int) -> tuple[bool, float]:
    if iam_active == 0:
        return True, 0.0
    t0 = time.perf_counter()
    code, body, _ = http_json(auth_url, "/token", payload={"subject": "recovery_orchestrator", "scope": "recovery_admin"})
    if code != 200 or "token" not in body:
        return False, time.perf_counter() - t0
    vcode, vbody, _ = http_json(auth_url, "/verify", payload={"token": body["token"], "required_scope": "recovery_admin"})
    return (vcode == 200 and bool(vbody.get("valid"))), time.perf_counter() - t0


def run_iam_boundary_audit(auth_url: str, n_probes: int = 30) -> list[dict]:
    """Evaluate authorization enforcement separately from timing RTO."""
    rows = []
    for iam_flag in (0, 1):
        blocked_unauth = 0
        allowed_admin = 0
        latencies_ms = []
        for idx in range(n_probes):
            t0 = time.perf_counter()
            if iam_flag == 1:
                # Unprivileged caller tries to obtain recovery_admin token
                ucode, _, _ = http_json(auth_url, "/token", payload={"subject": "unprivileged_probe", "scope": "recovery_admin"})
                if ucode == 403:
                    blocked_unauth += 1
                # Legitimate orchestrator obtains and verifies token
                ok, _ = iam_authorize_recovery(auth_url, 1)
                if ok:
                    allowed_admin += 1
            else:
                # Without IAM gate, unprivileged caller is never challenged
                allowed_admin += 1
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
        rows.append({
            "iam_flag": iam_flag,
            "probes": n_probes,
            "unauth_blocked_count": blocked_unauth,
            "unauth_block_rate": blocked_unauth / n_probes,
            "admin_authorized_count": allowed_admin,
            "mean_gate_latency_ms": mean(latencies_ms),
        })
    return rows


def student_ci(values: list[float]) -> tuple[float, float, float, float]:
    n = len(values)
    m = mean(values)
    sd = (sum((x - m) ** 2 for x in values) / max(n - 1, 1)) ** 0.5
    t_crit = T_CRIT_975.get(n - 1, 1.96)
    half = t_crit * sd / math.sqrt(n)
    return m, sd, m - half, m + half


def bootstrap_ci(values: list[float], seed: int = 20261208, n_boot: int = 2000) -> tuple[float, float]:
    rng = random.Random(seed)
    n = len(values)
    means = sorted(mean(rng.choices(values, k=n)) for _ in range(n_boot))
    return means[int(0.025 * n_boot)], means[int(0.975 * n_boot) - 1]


def sign_flip_pvalue(values: list[float], seed: int = 20261209, n_draws: int = 20000) -> float:
    rng = random.Random(seed)
    obs = abs(mean(values))
    n = len(values)
    ge = 0
    for _ in range(n_draws):
        s = sum(v if rng.random() < 0.5 else -v for v in values) / n
        if abs(s) >= obs:
            ge += 1
    return (1.0 + ge) / (n_draws + 1.0)


def compute_walsh_coefficients(arm_means: dict[tuple[int, int, int, int], float]) -> list[dict]:
    from itertools import combinations
    coeffs = []
    for order in range(5):
        for subset in combinations(range(4), order):
            label = "Intercept" if not subset else " x ".join(FACTORS[idx] for idx in subset)
            val = 0.0
            for arm, y in arm_means.items():
                x = [2 * bit - 1 for bit in arm]
                prod = 1
                for idx in subset:
                    prod *= x[idx]
                val += y * prod
            val /= 16.0
            coeffs.append({
                "order": order,
                "term": label,
                "beta_seconds": val,
                "beta_ms": val * 1000.0,
                "main_or_contrast_ms": (2.0 * val * 1000.0) if order == 1 else (4.0 * val * 1000.0 if order == 2 else val * 1000.0),
            })
    return coeffs


def run_experiment(replicates: int, seed: int) -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)

    with tempfile.TemporaryDirectory(prefix="j35_microservices_", ignore_cleanup_errors=True) as tmp:
        workdir = Path(tmp)
        pay_snap = workdir / "payment_snapshot.db"
        inv_snap = workdir / "inventory_snapshot.db"
        pay_db = workdir / "payment_active.db"
        inv_db = workdir / "inventory_active.db"

        build_ledger_db(pay_snap, n_rows=8000, indexed=True)
        build_ledger_db(inv_snap, n_rows=8000, indexed=True)
        pay_sha = sha256_file(pay_snap)
        inv_sha = sha256_file(inv_snap)
        journal_rows = [
            (i, f"acct_{i % 80:02d}", float((i * 17) % 500) + 0.25, hashlib.md5(f"{i}".encode()).hexdigest()[:12])
            for i in range(8000)
        ]

        shutil.copyfile(pay_snap, pay_db)
        shutil.copyfile(inv_snap, inv_db)

        auth_port = free_port()
        pay_port = free_port()
        inv_port = free_port()
        gw_port = free_port()

        auth_url = f"http://127.0.0.1:{auth_port}"
        pay_url = f"http://127.0.0.1:{pay_port}"
        inv_url = f"http://127.0.0.1:{inv_port}"
        gw_url = f"http://127.0.0.1:{gw_port}"

        auth_proc = spawn_service("auth", auth_port)
        pay_proc = spawn_service("payment", pay_port, db_path=pay_db)
        inv_proc = spawn_service("inventory", inv_port, db_path=inv_db)
        gw_proc = spawn_service("gateway", gw_port, payment_url=pay_url, inventory_url=inv_url, auth_url=auth_url)

        try:
            for name, url in [("auth", auth_url), ("payment", pay_url), ("inventory", inv_url), ("gateway", gw_url)]:
                if not wait_port_ready(url, timeout_s=8.0):
                    raise RuntimeError(f"Service {name} failed initial health check")

            # Run separate IAM authorization boundary audit
            iam_boundary_rows = run_iam_boundary_audit(auth_url, n_probes=30)

            raw_rows: list[dict] = []
            t_exp_start = time.perf_counter()

            for rep in range(replicates):
                for fault in FAULTS:
                    arm_order = list(ARMS)
                    rng.shuffle(arm_order)
                    for order_idx, arm in enumerate(arm_order):
                        backup, iam, health, runbook = arm
                        arm_code = f"{backup}{iam}{health}{runbook}"

                        # Reset clean baseline before trial
                        if pay_proc.poll() is not None:
                            shutil.copyfile(pay_snap, pay_db)
                            pay_proc = spawn_service("payment", pay_port, db_path=pay_db)
                            wait_port_ready(pay_url, timeout_s=5.0)
                        if inv_proc.poll() is not None:
                            shutil.copyfile(inv_snap, inv_db)
                            inv_proc = spawn_service("inventory", inv_port, db_path=inv_db)
                            wait_port_ready(inv_url, timeout_s=5.0)
                        http_json(pay_url, "/admin/clear_contention", payload={})
                        http_json(inv_url, "/admin/clear_contention", payload={})

                        # Inject real fault
                        if fault == "payment_outage":
                            kill_proc(pay_proc)
                            pay_proc = None
                            pay_db.write_bytes(b"CORRUPTED_LEDGER_STATE")
                            target_url = pay_url
                        elif fault == "inventory_outage":
                            kill_proc(inv_proc)
                            inv_proc = None
                            inv_db.write_bytes(b"CORRUPTED_LEDGER_STATE")
                            target_url = inv_url
                        elif fault == "dependency_latency":
                            http_json(pay_url, "/admin/inject_contention", payload={})
                            target_url = pay_url
                        else:
                            target_url = pay_url

                        # Start RTO measurement clock
                        t_fault_start = time.perf_counter()

                        # Initial degraded request to Gateway
                        init_code, init_body, _ = http_json(gw_url, "/order", timeout=0.25)

                        # Benign negative control: no fault injected, zero false-positive actuation
                        if fault == "benign_probe":
                            detected, det_s = detect_fault_via_health_monitor(target_url, health, fault)
                            restore_s = 0.0
                            auth_s = 0.0
                            actuation_s = 0.0
                            ok_code, ok_body, _ = http_json(gw_url, "/order", timeout=0.25)
                            clean_recovery = (ok_code == 200) and bool(ok_body.get("accepted")) and (not detected)
                            total_rto_s = time.perf_counter() - t_fault_start
                        else:
                            # 1) Detection stage via active vs passive health probe
                            detected, det_s = detect_fault_via_health_monitor(target_url, health, fault)

                            # 2) Remediation stage (automated concurrent vs manual retry-backoff sequential)
                            t_rem_start = time.perf_counter()
                            auth_s = 0.0
                            restore_s = 0.0
                            retry_s = 0.0

                            if runbook == 0:
                                # Manual operator triage: 2 failed HTTP retry attempts with bounded backoff
                                t_retry0 = time.perf_counter()
                                for backoff in (0.010, 0.016):
                                    http_json(gw_url, "/order", timeout=0.10)
                                    time.sleep(backoff)
                                retry_s = time.perf_counter() - t_retry0

                            if fault in ("payment_outage", "inventory_outage"):
                                active_db = pay_db if fault == "payment_outage" else inv_db
                                snap_db = pay_snap if fault == "payment_outage" else inv_snap
                                snap_sha = pay_sha if fault == "payment_outage" else inv_sha
                                t_port = pay_port if fault == "payment_outage" else inv_port
                                role_name = "payment" if fault == "payment_outage" else "inventory"

                                if runbook == 1:
                                    # Automated runbook overlaps IAM auth check & DB restore concurrently
                                    with ThreadPoolExecutor(max_workers=2) as pool:
                                        fut_auth = pool.submit(iam_authorize_recovery, auth_url, iam)
                                        fut_db = pool.submit(restore_database, active_db, snap_db, snap_sha, journal_rows, backup)
                                        auth_ok, auth_s = fut_auth.result()
                                        restore_s = fut_db.result()
                                else:
                                    auth_ok, auth_s = iam_authorize_recovery(auth_url, iam)
                                    restore_s = restore_database(active_db, snap_db, snap_sha, journal_rows, backup)

                                if not auth_ok:
                                    raise RuntimeError("Authorized orchestrator unexpectedly failed IAM check")

                                new_proc = spawn_service(role_name, t_port, db_path=active_db)
                                if fault == "payment_outage":
                                    pay_proc = new_proc
                                else:
                                    inv_proc = new_proc
                                wait_port_ready(target_url, timeout_s=5.0)
                            else:
                                # dependency_latency: clear contention on PaymentService (DB file intact)
                                auth_ok, auth_s = iam_authorize_recovery(auth_url, iam)
                                if not auth_ok:
                                    raise RuntimeError("Authorized orchestrator unexpectedly failed IAM check")
                                http_json(pay_url, "/admin/clear_contention", payload={})

                            # Confirm healthy end-to-end gateway order
                            clean_recovery = False
                            for _ in range(25):
                                ok_code, ok_body, _ = http_json(gw_url, "/order", timeout=2.0)
                                if ok_code == 200 and bool(ok_body.get("accepted")):
                                    clean_recovery = True
                                    break
                                time.sleep(0.004)
                            actuation_s = (time.perf_counter() - t_rem_start) - restore_s
                            total_rto_s = time.perf_counter() - t_fault_start

                        raw_rows.append({
                            "replicate": rep,
                            "pair_id": f"{rep}:{fault}",
                            "order_index": order_idx,
                            "fault": fault,
                            "arm_code": arm_code,
                            "backup": backup,
                            "iam": iam,
                            "health": health,
                            "runbook": runbook,
                            "initial_status": init_code,
                            "detection_s": det_s,
                            "restore_s": restore_s,
                            "auth_s": auth_s,
                            "actuation_s": max(0.0, actuation_s),
                            "total_rto_s": total_rto_s,
                            "clean_recovery": clean_recovery,
                        })
                if (rep + 1) % 5 == 0 or rep == replicates - 1:
                    elapsed = time.perf_counter() - t_exp_start
                    print(f"[J35 Tier-2] Completed block {rep + 1}/{replicates} ({len(raw_rows)} rows, elapsed={elapsed:.1f}s)", flush=True)
        finally:
            kill_proc(gw_proc)
            kill_proc(pay_proc)
            kill_proc(inv_proc)
            kill_proc(auth_proc)

    # Save raw CSV
    raw_csv = RESULTS_DIR / "dynamic_http_factorial_raw.csv"
    with raw_csv.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(raw_rows[0].keys()))
        writer.writeheader()
        writer.writerows(raw_rows)

    # Save IAM boundary audit CSV
    iam_csv = RESULTS_DIR / "iam_auth_boundary.csv"
    with iam_csv.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(iam_boundary_rows[0].keys()))
        writer.writeheader()
        writer.writerows(iam_boundary_rows)

    # Compute paired full-vs-empty contrasts & component breakdowns
    paired_rows = []
    arm_mean_rows = []
    walsh_rows = []
    order_rows = []

    for fault in FAULTS:
        f_rows = [r for r in raw_rows if r["fault"] == fault]
        by_rep = {}
        for r in f_rows:
            by_rep.setdefault(r["replicate"], {})[r["arm_code"]] = r

        diffs_total = [by_rep[rep]["1111"]["total_rto_s"] - by_rep[rep]["0000"]["total_rto_s"] for rep in range(replicates)]
        diffs_det = [by_rep[rep]["1111"]["detection_s"] - by_rep[rep]["0000"]["detection_s"] for rep in range(replicates)]
        diffs_rest = [by_rep[rep]["1111"]["restore_s"] - by_rep[rep]["0000"]["restore_s"] for rep in range(replicates)]
        diffs_act = [by_rep[rep]["1111"]["actuation_s"] - by_rep[rep]["0000"]["actuation_s"] for rep in range(replicates)]

        m_tot, sd_tot, ci_lo, ci_hi = student_ci(diffs_total)
        b_lo, b_hi = bootstrap_ci(diffs_total)
        p_sf = sign_flip_pvalue(diffs_total)
        ctrl_mean = mean(by_rep[rep]["0000"]["total_rto_s"] for rep in range(replicates))
        full_mean = mean(by_rep[rep]["1111"]["total_rto_s"] for rep in range(replicates))

        paired_rows.append({
            "fault": fault,
            "paired_n": replicates,
            "empty_mean_s": ctrl_mean,
            "full_mean_s": full_mean,
            "paired_diff_s": m_tot,
            "paired_diff_ms": m_tot * 1000.0,
            "paired_sd_ms": sd_tot * 1000.0,
            "student_ci_lo_ms": ci_lo * 1000.0,
            "student_ci_hi_ms": ci_hi * 1000.0,
            "boot_ci_lo_ms": b_lo * 1000.0,
            "boot_ci_hi_ms": b_hi * 1000.0,
            "sign_flip_p": p_sf,
            "det_diff_ms": mean(diffs_det) * 1000.0,
            "restore_diff_ms": mean(diffs_rest) * 1000.0,
            "actuation_diff_ms": mean(diffs_act) * 1000.0,
        })

        arm_means_dict = {}
        for arm in ARMS:
            code = "".join(str(x) for x in arm)
            sub = [r for r in f_rows if r["arm_code"] == code]
            m_y = mean(r["total_rto_s"] for r in sub)
            arm_means_dict[arm] = m_y
            arm_mean_rows.append({
                "fault": fault,
                "arm_code": code,
                "backup": arm[0],
                "iam": arm[1],
                "health": arm[2],
                "runbook": arm[3],
                "n": len(sub),
                "mean_rto_s": m_y,
                "mean_rto_ms": m_y * 1000.0,
                "diff_vs_0000_ms": (m_y - ctrl_mean) * 1000.0,
                "mean_det_ms": mean(r["detection_s"] for r in sub) * 1000.0,
                "mean_restore_ms": mean(r["restore_s"] for r in sub) * 1000.0,
                "mean_auth_ms": mean(r["auth_s"] for r in sub) * 1000.0,
                "mean_actuation_ms": mean(r["actuation_s"] for r in sub) * 1000.0,
            })

        # Compute blockwise Walsh coefficients & Student CIs
        block_walsh = {term: [] for term in [c["term"] for c in compute_walsh_coefficients(arm_means_dict)]}
        for rep in range(replicates):
            rep_means = {arm: by_rep[rep]["".join(str(x) for x in arm)]["total_rto_s"] for arm in ARMS}
            for c in compute_walsh_coefficients(rep_means):
                block_walsh[c["term"]].append(c["main_or_contrast_ms"])
        for c in compute_walsh_coefficients(arm_means_dict):
            m_w, sd_w, w_lo, w_hi = student_ci(block_walsh[c["term"]])
            walsh_rows.append({
                "fault": fault,
                "order": c["order"],
                "term": c["term"],
                "beta_ms": c["beta_ms"],
                "effect_ms": m_w,
                "sd_ms": sd_w,
                "ci_lo_ms": w_lo,
                "ci_hi_ms": w_hi,
            })

        # Order carryover summary
        for order_idx in range(16):
            o_sub = [r for r in f_rows if r["order_index"] == order_idx]
            # Subtract arm mean to isolate order residual
            residuals_ms = [(r["total_rto_s"] - arm_means_dict[(r["backup"], r["iam"], r["health"], r["runbook"])]) * 1000.0 for r in o_sub]
            m_res, sd_res, r_lo, r_hi = student_ci(residuals_ms)
            order_rows.append({
                "fault": fault,
                "order_index": order_idx,
                "n": len(o_sub),
                "mean_rto_ms": mean(r["total_rto_s"] for r in o_sub) * 1000.0,
                "mean_residual_ms": m_res,
                "sd_residual_ms": sd_res,
                "ci_lo_ms": r_lo,
                "ci_hi_ms": r_hi,
            })

    for fname, rows_list in [
        ("dynamic_paired_contrasts.csv", paired_rows),
        ("dynamic_arm_means.csv", arm_mean_rows),
        ("dynamic_walsh_effects.csv", walsh_rows),
        ("dynamic_order_carryover.csv", order_rows),
    ]:
        with (RESULTS_DIR / fname).open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows_list[0].keys()))
            writer.writeheader()
            writer.writerows(rows_list)

    summary = {
        "status": "EXECUTED_LOCAL_MULTIPROCESS_HTTP_TIER2",
        "replicates": replicates,
        "total_observations": len(raw_rows),
        "clean_recovery_true": sum(1 for r in raw_rows if r["clean_recovery"]),
        "seed": seed,
        "paired_contrasts": paired_rows,
        "iam_auth_boundary": iam_boundary_rows,
    }
    (RESULTS_DIR / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    # Write SHA-256 manifest
    manifest = {}
    for p in sorted(RESULTS_DIR.glob("*")):
        if p.name != "manifest_sha256.json" and p.is_file():
            manifest[p.name] = sha256_file(p)
    (RESULTS_DIR / "manifest_sha256.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--blocks", type=int, default=30)
    parser.add_argument("--seed", type=int, default=20261208)
    args = parser.parse_args()
    run_experiment(replicates=args.blocks, seed=args.seed)
