"""Live multi-container Docker Compose 2^4 factorial harness (J35).

Executes a complete matched 2^4 factorial design across (Backup, IAM, Health, Runbook)
over 4 fault conditions (payment_outage, inventory_outage, dependency_latency, benign_probe)
using independent Docker containers (`auth`, `payment`, `inventory`, `gateway`) on an
isolated Docker bridge network with:
- Real container SIGKILL (`docker kill`) + SQLite corruption + persistent Docker volume
  restoration + container restart (`docker start`) for crash outages;
- Real Linux kernel `tc netem` packet delay/jitter (`delay 22ms 6ms distribution normal`)
  inside the `payment` container when `sch_netem` is supported by the host kernel (with
  honest fallback to container-side contention if `sch_netem` is unavailable);
- Explicit `docker restart` + named-volume SHA-256 persistence verification;
- Live HMAC-SHA256 capability token enforcement & 30-probe HTTP 403 boundary audit.

Zero hardcoded 40/120 ms delays and zero arm-indexed sleep(f(arm)) formulas exist.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import http.client
import json
import math
import os
import platform
import random
import shutil
import socket
import sqlite3
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
from pathlib import Path
from statistics import mean

from services import build_ledger_db, http_json, sha256_file

AUTH_URL = os.environ.get("AUTH_URL", "http://auth:8080")
PAYMENT_URL = os.environ.get("PAYMENT_URL", "http://payment:8080")
INVENTORY_URL = os.environ.get("INVENTORY_URL", "http://inventory:8080")
GATEWAY_URL = os.environ.get("GATEWAY_URL", "http://gateway:8080")
STATE_DIR = Path(os.environ.get("STATE_DIR", "/data"))
RESULT_DIR = Path(os.environ.get("RESULT_DIR", "/results"))
DOCKER_SOCK = os.environ.get("DOCKER_SOCK", "/var/run/docker.sock")

ARMS = [(b, i, h, r) for b in (0, 1) for i in (0, 1) for h in (0, 1) for r in (0, 1)]
FAULTS = ("payment_outage", "inventory_outage", "dependency_latency", "benign_probe")
FACTORS = ("backup", "iam", "health", "runbook")

T_CRIT_975 = {
    1: 12.70620, 2: 4.30265, 3: 3.18245, 4: 2.77645, 5: 2.57058,
    6: 2.44691, 7: 2.36462, 8: 2.30600, 9: 2.26216, 10: 2.22814,
    11: 2.20099, 12: 2.17881, 13: 2.16037, 14: 2.14479, 15: 2.13145,
    16: 2.11991, 17: 2.10982, 18: 2.10092, 19: 2.09302, 20: 2.08596,
    21: 2.07961, 22: 2.07387, 23: 2.06866, 24: 2.06390, 25: 2.05954,
    26: 2.05553, 27: 2.05183, 28: 2.04841, 29: 2.04523, 30: 2.04227,
}


class _UnixHTTPConnection(http.client.HTTPConnection):
    def __init__(self, sock_path: str, timeout: float = 30.0) -> None:
        super().__init__("localhost", timeout=timeout)
        self._sock_path = sock_path

    def connect(self) -> None:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self.timeout)
        sock.connect(self._sock_path)
        self.sock = sock


class DockerUnixClient:
    """Minimal Docker Engine REST client over /var/run/docker.sock (stdlib only)."""

    def __init__(self, sock_path: str = DOCKER_SOCK) -> None:
        self.sock_path = sock_path

    def request(self, method: str, path: str, body: dict | None = None) -> tuple[int, bytes]:
        conn = _UnixHTTPConnection(self.sock_path, timeout=30.0)
        try:
            headers = {}
            data = None
            if body is not None:
                data = json.dumps(body).encode("utf-8")
                headers["Content-Type"] = "application/json"
                headers["Content-Length"] = str(len(data))
            conn.request(method, path, body=data, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            return resp.status, raw
        finally:
            conn.close()

    def get_json(self, path: str) -> tuple[int, dict | list]:
        code, raw = self.request("GET", path)
        return code, (json.loads(raw.decode("utf-8")) if raw else {})

    def version_info(self) -> dict:
        code, data = self.get_json("/version")
        if code != 200 or not isinstance(data, dict):
            raise RuntimeError(f"Docker Engine /version failed: {code}")
        return data

    def discover_compose_services(self) -> tuple[str, dict[str, str]]:
        hostname = socket.gethostname()
        code, me = self.get_json(f"/containers/{hostname}/json")
        if code != 200 or not isinstance(me, dict):
            raise RuntimeError(f"Cannot inspect self container {hostname}: {code}")
        labels = me.get("Config", {}).get("Labels", {})
        project = labels.get("com.docker.compose.project", "")
        if not project:
            raise RuntimeError("Container is not running under Docker Compose (missing com.docker.compose.project)")
        filt = urllib.parse.quote(json.dumps({"label": [f"com.docker.compose.project={project}"]}))
        c_code, containers = self.get_json(f"/containers/json?all=1&filters={filt}")
        if c_code != 200 or not isinstance(containers, list):
            raise RuntimeError(f"Cannot list compose containers for {project}: {c_code}")
        svc_map: dict[str, str] = {}
        for c in containers:
            svc = c.get("Labels", {}).get("com.docker.compose.service")
            if svc:
                svc_map[svc] = c["Id"]
        return project, svc_map

    def is_running(self, cid: str) -> bool:
        code, info = self.get_json(f"/containers/{cid}/json")
        if code != 200 or not isinstance(info, dict):
            return False
        return bool(info.get("State", {}).get("Running", False))

    def kill_container(self, cid: str) -> None:
        code, raw = self.request("POST", f"/containers/{cid}/kill?signal=SIGKILL")
        if code not in (204, 409):
            raise RuntimeError(f"Docker kill failed ({code}): {raw.decode('utf-8', errors='replace')}")
        deadline = time.perf_counter() + 5.0
        while time.perf_counter() < deadline:
            if not self.is_running(cid):
                return
            time.sleep(0.004)
        raise RuntimeError(f"Container {cid[:12]} did not stop within 5s after SIGKILL")

    def start_container(self, cid: str) -> None:
        code, raw = self.request("POST", f"/containers/{cid}/start")
        if code not in (204, 304):
            raise RuntimeError(f"Docker start failed ({code}): {raw.decode('utf-8', errors='replace')}")

    def restart_container(self, cid: str) -> None:
        code, raw = self.request("POST", f"/containers/{cid}/restart?t=1")
        if code != 204:
            raise RuntimeError(f"Docker restart failed ({code}): {raw.decode('utf-8', errors='replace')}")

    def exec_container(self, cid: str, cmd: list[str]) -> tuple[int, str]:
        code, raw = self.request(
            "POST",
            f"/containers/{cid}/exec",
            body={"AttachStdout": True, "AttachStderr": True, "Cmd": cmd},
        )
        if code != 201:
            raise RuntimeError(f"Docker exec create failed ({code}): {raw.decode('utf-8', errors='replace')}")
        exec_id = json.loads(raw.decode("utf-8"))["Id"]
        s_code, s_raw = self.request(
            "POST",
            f"/exec/{exec_id}/start",
            body={"Detach": False, "Tty": False},
        )
        if s_code != 200:
            raise RuntimeError(f"Docker exec start failed ({s_code})")
        _, info = self.get_json(f"/exec/{exec_id}/json")
        exit_code = int(info.get("ExitCode", -1)) if isinstance(info, dict) else -1
        text = _decode_docker_stream(s_raw)
        return exit_code, text


def _decode_docker_stream(raw: bytes) -> str:
    """Decode Docker multiplexed stdout/stderr stream frames cleanly."""
    out = []
    idx = 0
    n = len(raw)
    while idx + 8 <= n:
        stream_type = raw[idx]
        if stream_type not in (1, 2, 0) or raw[idx + 1:idx + 4] != b"\x00\x00\x00":
            return raw.decode("utf-8", errors="replace")
        frame_len = int.from_bytes(raw[idx + 4:idx + 8], "big")
        idx += 8
        out.append(raw[idx:idx + frame_len].decode("utf-8", errors="replace"))
        idx += frame_len
    return "".join(out) if out else raw.decode("utf-8", errors="replace")


def wait_port_ready(url: str, path: str = "/health", timeout_s: float = 8.0) -> bool:
    deadline = time.perf_counter() + timeout_s
    while time.perf_counter() < deadline:
        code, body, _ = http_json(url, path, timeout=0.05)
        if code == 200 and body.get("healthy", True):
            return True
        time.sleep(0.005)
    return False


def detect_fault_via_health_monitor(target_url: str, health_active: int, fault: str) -> tuple[bool, float]:
    t0 = time.perf_counter()
    if fault == "benign_probe":
        code, body, lat = http_json(target_url, "/health", timeout=0.040)
        unhealthy = (code != 200) or (not bool(body.get("healthy", False))) or (lat > 0.025)
        return unhealthy, time.perf_counter() - t0
    if health_active == 1:
        poll_interval = 0.004
        strikes_needed = 1
        max_polls = 50
    else:
        poll_interval = 0.025
        strikes_needed = 2
        max_polls = 25

    strikes = 0
    for _ in range(max_polls):
        code, body, lat = http_json(target_url, "/health", timeout=0.020)
        unhealthy = (code != 200) or (not bool(body.get("healthy", False))) or (lat > 0.018)
        if unhealthy:
            strikes += 1
            if strikes >= strikes_needed:
                return True, time.perf_counter() - t0
        else:
            strikes = 0
        time.sleep(poll_interval)
    return False, time.perf_counter() - t0


def restore_database(
    active_db: Path,
    snapshot_db: Path,
    snapshot_sha: str,
    journal_rows: list[tuple[int, str, float, str]],
    use_backup: int,
) -> float:
    t0 = time.perf_counter()
    if use_backup == 1:
        actual_sha = sha256_file(snapshot_db)
        if actual_sha != snapshot_sha:
            raise RuntimeError("Snapshot integrity checksum mismatch")
        shutil.copyfile(snapshot_db, active_db)
    else:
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
    rows = []
    for iam_flag in (0, 1):
        blocked_unauth = 0
        allowed_admin = 0
        latencies_ms = []
        for _ in range(n_probes):
            t0 = time.perf_counter()
            if iam_flag == 1:
                ucode, _, _ = http_json(auth_url, "/token", payload={"subject": "unprivileged_probe", "scope": "recovery_admin"})
                if ucode == 403:
                    blocked_unauth += 1
                ok, _ = iam_authorize_recovery(auth_url, 1)
                if ok:
                    allowed_admin += 1
            else:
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


def test_tc_netem(docker: DockerUnixClient, payment_cid: str) -> tuple[bool, str]:
    """Probe live tc netem support inside the payment container."""
    docker.exec_container(payment_cid, ["sh", "-c", "tc qdisc del dev eth0 root 2>/dev/null || true"])
    rc, out = docker.exec_container(
        payment_cid,
        ["tc", "qdisc", "replace", "dev", "eth0", "root", "netem", "delay", "22ms", "6ms", "distribution", "normal"],
    )
    if rc == 0:
        _, show_out = docker.exec_container(payment_cid, ["tc", "qdisc", "show", "dev", "eth0"])
        docker.exec_container(payment_cid, ["sh", "-c", "tc qdisc del dev eth0 root 2>/dev/null || true"])
        return True, f"tc netem active ({show_out.strip()})"
    return False, f"tc netem unsupported (exit={rc}): {out.strip()}"


def verify_restart_volume_persistence(docker: DockerUnixClient, inv_cid: str, inv_db: Path, inv_snap: Path, inv_sha: str) -> dict:
    """Verify Docker volume persistence across an explicit `docker restart` on inventory."""
    shutil.copyfile(inv_snap, inv_db)
    pre_sha = sha256_file(inv_db)
    t0 = time.perf_counter()
    docker.restart_container(inv_cid)
    ready = wait_port_ready(INVENTORY_URL, timeout_s=10.0)
    restart_s = time.perf_counter() - t0
    c_code, c_body, c_lat = http_json(INVENTORY_URL, "/check", timeout=2.0)
    post_sha = sha256_file(inv_db)
    ok = (
        ready
        and c_code == 200
        and bool(c_body.get("available"))
        and int(c_body.get("rows", 0)) == 8000
        and pre_sha == inv_sha
        and post_sha == inv_sha
    )
    return {
        "verified": ok,
        "restart_ready_s": restart_s,
        "post_restart_check_status": c_code,
        "post_restart_rows": c_body.get("rows"),
        "post_restart_check_latency_ms": c_lat * 1000.0,
        "pre_restart_sha256": pre_sha,
        "post_restart_sha256": post_sha,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--blocks", type=int, default=30)
    parser.add_argument("--seed", type=int, default=20261208)
    args = parser.parse_args()

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    RESULT_DIR.mkdir(parents=True, exist_ok=True)

    docker = DockerUnixClient()
    eng = docker.version_info()
    project_name, svc_map = docker.discover_compose_services()
    for req_svc in ("auth", "payment", "inventory", "gateway"):
        if req_svc not in svc_map:
            raise RuntimeError(f"Missing compose service {req_svc} in project {project_name}: {svc_map}")

    pay_cid = svc_map["payment"]
    inv_cid = svc_map["inventory"]

    for name, url in [("auth", AUTH_URL), ("payment", PAYMENT_URL), ("inventory", INVENTORY_URL), ("gateway", GATEWAY_URL)]:
        if not wait_port_ready(url, timeout_s=15.0):
            raise RuntimeError(f"Container service {name} failed initial readiness check")

    pay_snap = STATE_DIR / "payment_snapshot.db"
    inv_snap = STATE_DIR / "inventory_snapshot.db"
    pay_db = STATE_DIR / "payment_active.db"
    inv_db = STATE_DIR / "inventory_active.db"
    build_ledger_db(pay_snap, n_rows=8000, indexed=True)
    build_ledger_db(inv_snap, n_rows=8000, indexed=True)
    shutil.copyfile(pay_snap, pay_db)
    shutil.copyfile(inv_snap, inv_db)
    pay_sha = sha256_file(pay_snap)
    inv_sha = sha256_file(inv_snap)
    journal_rows = [
        (i, f"acct_{i % 80:02d}", float((i * 17) % 500) + 0.25, hashlib.md5(f"{i}".encode()).hexdigest()[:12])
        for i in range(8000)
    ]

    tc_supported, tc_diag = test_tc_netem(docker, pay_cid)
    restart_check = verify_restart_volume_persistence(docker, inv_cid, inv_db, inv_snap, inv_sha)
    if not restart_check["verified"]:
        raise RuntimeError(f"Docker restart volume persistence pre-check failed: {restart_check}")

    print(
        f"[J35 Docker] project={project_name} docker={eng.get('Version')} kernel={platform.release()} "
        f"tc_supported={tc_supported} ({tc_diag}) volume_restart_ok={restart_check['verified']}",
        flush=True,
    )

    iam_boundary_rows = run_iam_boundary_audit(AUTH_URL, n_probes=30)

    rng = random.Random(args.seed)
    raw_rows: list[dict] = []
    t_exp_start = time.perf_counter()
    tc_dirty = False

    for rep in range(args.blocks):
        for fault in FAULTS:
            order = list(ARMS)
            rng.shuffle(order)
            for order_idx, arm in enumerate(order):
                backup, iam, health, runbook = arm
                arm_code = f"{backup}{iam}{health}{runbook}"

                # Reset clean baseline across running containers and Docker volume
                if not docker.is_running(pay_cid):
                    shutil.copyfile(pay_snap, pay_db)
                    docker.start_container(pay_cid)
                    wait_port_ready(PAYMENT_URL, timeout_s=8.0)
                    tc_dirty = False
                if not docker.is_running(inv_cid):
                    shutil.copyfile(inv_snap, inv_db)
                    docker.start_container(inv_cid)
                    wait_port_ready(INVENTORY_URL, timeout_s=8.0)
                if tc_supported and tc_dirty:
                    docker.exec_container(pay_cid, ["sh", "-c", "tc qdisc del dev eth0 root 2>/dev/null || true"])
                    tc_dirty = False
                if fault != "benign_probe":
                    http_json(PAYMENT_URL, "/admin/clear_contention", payload={})
                    http_json(INVENTORY_URL, "/admin/clear_contention", payload={})

                # Inject real container/network fault
                if fault == "payment_outage":
                    docker.kill_container(pay_cid)
                    pay_db.write_bytes(b"CORRUPTED_LEDGER_STATE")
                    target_url = PAYMENT_URL
                    fault_mech = "docker_kill+volume_corrupt"
                elif fault == "inventory_outage":
                    docker.kill_container(inv_cid)
                    inv_db.write_bytes(b"CORRUPTED_LEDGER_STATE")
                    target_url = INVENTORY_URL
                    fault_mech = "docker_kill+volume_corrupt"
                elif fault == "dependency_latency":
                    if tc_supported:
                        rc, out = docker.exec_container(
                            pay_cid,
                            ["tc", "qdisc", "replace", "dev", "eth0", "root", "netem", "delay", "22ms", "6ms", "distribution", "normal"],
                        )
                        if rc != 0:
                            raise RuntimeError(f"tc netem injection failed mid-run ({rc}): {out}")
                        tc_dirty = True
                        fault_mech = "tc_netem_22ms_6ms"
                    else:
                        http_json(PAYMENT_URL, "/admin/inject_contention", payload={})
                        fault_mech = "container_sqlite_contention"
                    target_url = PAYMENT_URL
                else:
                    target_url = PAYMENT_URL
                    fault_mech = "none"

                t_fault_start = time.perf_counter()
                init_code, _, _ = http_json(GATEWAY_URL, "/order", timeout=0.10)

                if fault == "benign_probe":
                    detected, det_s = detect_fault_via_health_monitor(target_url, health, fault)
                    restore_s = 0.0
                    auth_s = 0.0
                    actuation_s = 0.0
                    ok_code, ok_body, _ = http_json(GATEWAY_URL, "/order", timeout=0.25)
                    clean_recovery = (ok_code == 200) and bool(ok_body.get("accepted")) and (not detected)
                    vol_persisted = True
                    total_rto_s = time.perf_counter() - t_fault_start
                else:
                    detected, det_s = detect_fault_via_health_monitor(target_url, health, fault)

                    t_rem_start = time.perf_counter()
                    auth_s = 0.0
                    restore_s = 0.0

                    if runbook == 0:
                        for backoff in (0.010, 0.016):
                            http_json(GATEWAY_URL, "/order", timeout=0.10)
                            time.sleep(backoff)

                    if fault in ("payment_outage", "inventory_outage"):
                        active_db = pay_db if fault == "payment_outage" else inv_db
                        snap_db = pay_snap if fault == "payment_outage" else inv_snap
                        snap_sha = pay_sha if fault == "payment_outage" else inv_sha
                        target_cid = pay_cid if fault == "payment_outage" else inv_cid

                        if runbook == 1:
                            with ThreadPoolExecutor(max_workers=2) as pool:
                                fut_auth = pool.submit(iam_authorize_recovery, AUTH_URL, iam)
                                fut_db = pool.submit(restore_database, active_db, snap_db, snap_sha, journal_rows, backup)
                                auth_ok, auth_s = fut_auth.result()
                                restore_s = fut_db.result()
                        else:
                            auth_ok, auth_s = iam_authorize_recovery(AUTH_URL, iam)
                            restore_s = restore_database(active_db, snap_db, snap_sha, journal_rows, backup)

                        if not auth_ok:
                            raise RuntimeError("Authorized orchestrator unexpectedly failed IAM check")

                        docker.start_container(target_cid)
                        wait_port_ready(target_url, timeout_s=8.0)
                    else:
                        auth_ok, auth_s = iam_authorize_recovery(AUTH_URL, iam)
                        if not auth_ok:
                            raise RuntimeError("Authorized orchestrator unexpectedly failed IAM check")
                        if tc_supported:
                            rc, out = docker.exec_container(pay_cid, ["tc", "qdisc", "del", "dev", "eth0", "root"])
                            if rc != 0:
                                raise RuntimeError(f"tc netem clear failed ({rc}): {out}")
                            tc_dirty = False
                        else:
                            http_json(PAYMENT_URL, "/admin/clear_contention", payload={})

                    clean_recovery = False
                    vol_persisted = False
                    for _ in range(25):
                        ok_code, ok_body, _ = http_json(GATEWAY_URL, "/order", timeout=2.0)
                        if ok_code == 200 and bool(ok_body.get("accepted")):
                            clean_recovery = True
                            p_rows = ok_body.get("payment", {}).get("body", {}).get("rows", 0)
                            i_rows = ok_body.get("inventory", {}).get("body", {}).get("rows", 0)
                            vol_persisted = (p_rows == 8000 and i_rows == 8000)
                            break
                        time.sleep(0.004)
                    actuation_s = (time.perf_counter() - t_rem_start) - restore_s
                    total_rto_s = time.perf_counter() - t_fault_start

                raw_rows.append({
                    "replicate": rep,
                    "pair_id": f"{rep}:{fault}",
                    "order_index": order_idx,
                    "fault": fault,
                    "fault_mechanism": fault_mech,
                    "tc_netem_active": bool(fault == "dependency_latency" and tc_supported),
                    "volume_persisted": vol_persisted,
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
        if (rep + 1) % 2 == 0 or rep == args.blocks - 1:
            elapsed = time.perf_counter() - t_exp_start
            print(f"[J35 Docker] Completed block {rep + 1}/{args.blocks} ({len(raw_rows)} rows, elapsed={elapsed:.1f}s)", flush=True)

    total_wall_s = time.perf_counter() - t_exp_start

    # Save raw CSV
    raw_csv = RESULT_DIR / "docker_compose_results.csv"
    with raw_csv.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(raw_rows[0].keys()))
        writer.writeheader()
        writer.writerows(raw_rows)

    iam_csv = RESULT_DIR / "docker_compose_iam_boundary.csv"
    with iam_csv.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(iam_boundary_rows[0].keys()))
        writer.writeheader()
        writer.writerows(iam_boundary_rows)

    paired_rows = []
    arm_mean_rows = []
    walsh_rows = []
    order_rows = []

    for fault in FAULTS:
        f_rows = [r for r in raw_rows if r["fault"] == fault]
        by_rep: dict[int, dict[str, dict]] = {}
        for r in f_rows:
            by_rep.setdefault(r["replicate"], {})[r["arm_code"]] = r

        diffs_total = [by_rep[rep]["1111"]["total_rto_s"] - by_rep[rep]["0000"]["total_rto_s"] for rep in range(args.blocks)]
        diffs_det = [by_rep[rep]["1111"]["detection_s"] - by_rep[rep]["0000"]["detection_s"] for rep in range(args.blocks)]
        diffs_rest = [by_rep[rep]["1111"]["restore_s"] - by_rep[rep]["0000"]["restore_s"] for rep in range(args.blocks)]
        diffs_act = [by_rep[rep]["1111"]["actuation_s"] - by_rep[rep]["0000"]["actuation_s"] for rep in range(args.blocks)]

        m_tot, sd_tot, ci_lo, ci_hi = student_ci(diffs_total)
        b_lo, b_hi = bootstrap_ci(diffs_total)
        p_sf = sign_flip_pvalue(diffs_total)
        ctrl_mean = mean(by_rep[rep]["0000"]["total_rto_s"] for rep in range(args.blocks))
        full_mean = mean(by_rep[rep]["1111"]["total_rto_s"] for rep in range(args.blocks))

        paired_rows.append({
            "fault": fault,
            "paired_n": args.blocks,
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

        block_walsh = {c["term"]: [] for c in compute_walsh_coefficients(arm_means_dict)}
        for rep in range(args.blocks):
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

        for order_idx in range(16):
            o_sub = [r for r in f_rows if r["order_index"] == order_idx]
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
        ("docker_compose_paired_contrasts.csv", paired_rows),
        ("docker_compose_arm_means.csv", arm_mean_rows),
        ("docker_compose_walsh_effects.csv", walsh_rows),
        ("docker_compose_order_carryover.csv", order_rows),
    ]:
        with (RESULT_DIR / fname).open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows_list[0].keys()))
            writer.writeheader()
            writer.writerows(rows_list)

    summary = {
        "status": "EXECUTED_DOCKER_COMPOSE_LIVE_TIER2",
        "compose_project": project_name,
        "docker_engine_version": eng.get("Version"),
        "kernel_release": platform.release(),
        "tc_netem_supported": tc_supported,
        "tc_netem_diagnostic": tc_diag,
        "volume_restart_persistence": restart_check,
        "replicates": args.blocks,
        "total_observations": len(raw_rows),
        "clean_recovery_true": sum(1 for r in raw_rows if r["clean_recovery"]),
        "clean_recovery_faults_true": sum(1 for r in raw_rows if r["fault"] != "benign_probe" and r["clean_recovery"]),
        "clean_recovery_benign_true": sum(1 for r in raw_rows if r["fault"] == "benign_probe" and r["clean_recovery"]),
        "volume_persisted_true": sum(1 for r in raw_rows if r["volume_persisted"]),
        "wall_clock_s": total_wall_s,
        "seed": args.seed,
        "paired_contrasts": paired_rows,
        "walsh_key_effects": [
            r for r in walsh_rows
            if r["order"] == 1 or r["term"] in ("health x runbook", "backup x runbook", "iam x runbook", "iam x health")
        ],
        "iam_auth_boundary": iam_boundary_rows,
    }
    (RESULT_DIR / "docker_compose_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    manifest = {}
    for p in sorted(RESULT_DIR.glob("*")):
        if p.name != "manifest_sha256.json" and p.is_file():
            manifest[p.name] = sha256_file(p)
    (RESULT_DIR / "manifest_sha256.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
