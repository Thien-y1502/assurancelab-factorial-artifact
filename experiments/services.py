"""Real local HTTP microservices for the J35 Tier-2 non-circular fault-injection testbed.

Each microservice (AuthService, PaymentService, InventoryService, GatewayService) runs
as an independent OS process bound to a localhost TCP port and communicates strictly via
HTTP/1.1 JSON requests. No arm-indexed sleep formulas exist anywhere in this codebase.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HMAC_SECRET = b"j35-noncircular-capability-key-202612"


def make_token(subject: str, scope: str, issued_at: float) -> str:
    payload = f"{subject}:{scope}:{issued_at:.6f}"
    sig = hmac.new(HMAC_SECRET, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}:{sig}"


def verify_token(token: str, required_scope: str) -> tuple[bool, str]:
    parts = token.split(":")
    if len(parts) != 4:
        return False, "malformed_token"
    subject, scope, issued_s, sig = parts
    payload = f"{subject}:{scope}:{issued_s}"
    expected = hmac.new(HMAC_SECRET, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return False, "bad_signature"
    if scope != required_scope:
        return False, "insufficient_scope"
    return True, "ok"


def build_ledger_db(db_path: Path, n_rows: int = 8000, indexed: bool = True) -> None:
    if db_path.exists():
        db_path.unlink()
    con = sqlite3.connect(db_path)
    try:
        con.execute("PRAGMA journal_mode=DELETE;")
        con.execute("PRAGMA synchronous=NORMAL;")
        con.execute("CREATE TABLE ledger (id INTEGER PRIMARY KEY, acct TEXT NOT NULL, amount REAL NOT NULL, checksum TEXT NOT NULL);")
        rows = [
            (i, f"acct_{i % 80:02d}", float((i * 17) % 500) + 0.25, hashlib.md5(f"{i}".encode()).hexdigest()[:12])
            for i in range(n_rows)
        ]
        con.executemany("INSERT INTO ledger (id, acct, amount, checksum) VALUES (?, ?, ?, ?);", rows)
        if indexed:
            con.execute("CREATE INDEX idx_ledger_acct ON ledger(acct);")
        con.commit()
    finally:
        con.close()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http_json(url: str, path: str, payload: dict | None = None, headers: dict[str, str] | None = None, timeout: float = 2.0) -> tuple[int, dict, float]:
    t0 = time.perf_counter()
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(
        url + path,
        data=data,
        method="POST" if payload is not None else "GET",
        headers=req_headers,
    )
    try:
        with _NO_PROXY_OPENER.open(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            return resp.status, body, time.perf_counter() - t0
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except Exception:
            body = {"error": raw}
        return err.code, body, time.perf_counter() - t0
    except Exception as err:
        return 599, {"error": str(err)}, time.perf_counter() - t0


class ReuseHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class FastHandler(BaseHTTPRequestHandler):
    def address_string(self) -> str:
        return self.client_address[0]

    def log_message(self, fmt: str, *args: object) -> None:
        return


def run_auth_server(host: str, port: int) -> None:
    class AuthHandler(FastHandler):
        def send_json(self, code: int, obj: dict) -> None:
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                self.send_json(200, {"healthy": True, "service": "auth"})
            else:
                self.send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            req = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/token":
                subject = str(req.get("subject", "operator"))
                scope = str(req.get("scope", "read_only"))
                # Enforce least-privilege scope table
                allowed_scopes = {
                    "recovery_orchestrator": {"recovery_admin", "read_only"},
                    "unprivileged_probe": {"read_only"},
                    "gateway": {"order_exec", "read_only"},
                }
                if scope not in allowed_scopes.get(subject, set()):
                    self.send_json(403, {"error": "scope_denied", "subject": subject, "scope": scope})
                    return
                tok = make_token(subject, scope, time.time())
                self.send_json(200, {"token": tok, "scope": scope})
            elif self.path == "/verify":
                tok = str(req.get("token", ""))
                req_scope = str(req.get("required_scope", "recovery_admin"))
                ok, reason = verify_token(tok, req_scope)
                self.send_json(200 if ok else 403, {"valid": ok, "reason": reason})
            else:
                self.send_json(404, {"error": "not_found"})

        def log_message(self, fmt: str, *args: object) -> None:
            return

    ReuseHTTPServer((host, port), AuthHandler).serve_forever()


def run_dependency_server(name: str, host: str, port: int, db_path: Path, bootstrap_db: bool = False) -> None:
    if bootstrap_db and not db_path.exists():
        db_path.parent.mkdir(parents=True, exist_ok=True)
        build_ledger_db(db_path, n_rows=8000, indexed=True)
    state = {"contention": False, "expected_rows": 8000}

    def check_db() -> tuple[bool, int, str]:
        if not db_path.exists():
            return False, 0, "missing_db"
        try:
            con = sqlite3.connect(db_path, timeout=1.0)
            try:
                cur = con.execute("SELECT COUNT(*) FROM ledger;")
                cnt = int(cur.fetchone()[0])
                if state["contention"]:
                    # Genuine unindexed cross-join / CPU-bound ledger verification query
                    # creating organic processing contention without any hardcoded sleep().
                    con.execute(
                        "SELECT COUNT(*) FROM ledger a JOIN ledger b ON a.acct = b.acct "
                        "WHERE a.id < 550 AND b.id < 550;"
                    ).fetchone()
                    # Also run real SHA-256 verification across records to saturate handler
                    acc = hashlib.sha256()
                    for (chk,) in con.execute("SELECT checksum FROM ledger WHERE id < 1200;"):
                        acc.update(chk.encode("ascii"))
                        for _ in range(5):
                            acc.update(acc.digest())
                else:
                    # Fast indexed point lookup
                    con.execute("SELECT SUM(amount) FROM ledger WHERE acct = 'acct_00';").fetchone()
                return cnt == state["expected_rows"], cnt, "ok"
            finally:
                con.close()
        except Exception as exc:
            return False, 0, str(exc)

    class DepHandler(FastHandler):
        def send_json(self, code: int, obj: dict) -> None:
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                if not db_path.exists():
                    self.send_json(503, {"healthy": False, "reason": "missing_db"})
                    return
                try:
                    con = sqlite3.connect(db_path, timeout=0.5)
                    cnt = int(con.execute("SELECT COUNT(*) FROM ledger;").fetchone()[0])
                    con.close()
                    healthy = (cnt == state["expected_rows"]) and (not state["contention"])
                    self.send_json(200 if healthy else 503, {"healthy": healthy, "rows": cnt, "contention": state["contention"]})
                except Exception as exc:
                    self.send_json(503, {"healthy": False, "reason": str(exc)})
            elif self.path == "/check":
                t0 = time.perf_counter()
                ok, cnt, msg = check_db()
                dur = time.perf_counter() - t0
                if not ok:
                    self.send_json(503, {"service": name, "available": False, "rows": cnt, "reason": msg, "db_latency_s": dur})
                    return
                self.send_json(200, {"service": name, "available": True, "rows": cnt, "contention": state["contention"], "db_latency_s": dur})
            else:
                self.send_json(404, {"error": "not_found"})

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            _ = json.loads(self.rfile.read(length) or b"{}")
            if self.path == "/admin/inject_contention":
                state["contention"] = True
                self.send_json(200, {"contention": True})
            elif self.path == "/admin/clear_contention":
                state["contention"] = False
                self.send_json(200, {"contention": False})
            else:
                self.send_json(404, {"error": "not_found"})

        def log_message(self, fmt: str, *args: object) -> None:
            return

    ReuseHTTPServer((host, port), DepHandler).serve_forever()


def run_gateway_server(host: str, port: int, payment_url: str, inventory_url: str, auth_url: str, slo_s: float = 0.018) -> None:
    class GatewayHandler(FastHandler):
        def send_json(self, code: int, obj: dict) -> None:
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                self.send_json(200, {"healthy": True, "service": "gateway"})
                return
            if self.path != "/order":
                self.send_json(404, {"error": "not_found"})
                return
            p_code, p_body, p_lat = http_json(payment_url, "/check", timeout=0.045)
            i_code, i_body, i_lat = http_json(inventory_url, "/check", timeout=0.045)
            slo_ok = (p_lat <= slo_s) and (i_lat <= slo_s)
            accepted = (p_code == 200) and (i_code == 200) and slo_ok
            self.send_json(
                200 if accepted else 503,
                {
                    "accepted": accepted,
                    "slo_ok": slo_ok,
                    "payment": {"status": p_code, "latency_s": p_lat, "body": p_body},
                    "inventory": {"status": i_code, "latency_s": i_lat, "body": i_body},
                },
            )

    ReuseHTTPServer((host, port), GatewayHandler).serve_forever()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--role", required=True, choices=["auth", "payment", "inventory", "gateway"])
    parser.add_argument("--host", type=str, default=os.environ.get("BIND_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--db-path", type=str, default="")
    parser.add_argument("--payment-url", type=str, default="")
    parser.add_argument("--inventory-url", type=str, default="")
    parser.add_argument("--auth-url", type=str, default="")
    parser.add_argument("--slo-s", type=float, default=0.018)
    parser.add_argument("--bootstrap-db", action="store_true")
    args = parser.parse_args()
    if args.role == "auth":
        run_auth_server(args.host, args.port)
    elif args.role in ("payment", "inventory"):
        run_dependency_server(args.role, args.host, args.port, Path(args.db_path), bootstrap_db=args.bootstrap_db)
    elif args.role == "gateway":
        run_gateway_server(args.host, args.port, args.payment_url, args.inventory_url, args.auth_url, slo_s=args.slo_s)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
