# Experiment Execution Report (`05_J35_Matched_Factorial`)

## Execution Status
1. **Local Multi-Process HTTP Microservice Suite (`run_local_upgrades.py`):** `EXECUTED` (`2026-12-08`, `py -3.12`, Windows 11 host, `seed = 20261208`, `B = 30` matched randomized blocks $\times 4$ fault regimes $\times 16$ arms $= 1{,}920$ observations; elapsed wall-clock `811.9 s`).
2. **Live Multi-Container Docker Compose Suite (`docker-compose.causal.yml` + `run_docker_factorial.py`):** `EXECUTED` (`2026-12-09`, isolated Compose project `j35_causal_v2` on `Docker 29.9.2`, Linux kernel `6.18.58.1-microsoft-standard-WSL2`, `seed = 20261208`, `B = 30` matched randomized blocks $\times 4$ fault regimes $\times 16$ arms $= 1{,}920$ observations; elapsed wall-clock `992.95 s`; `1,920 / 1,920` clean recovery and `1,920 / 1,920` volume persistence; cleaned up cleanly via `docker compose -p j35_causal_v2 down -v` with zero interference to `cryptolearn-ptit-*` containers).

## Live Docker Container & Kernel Fault-Injection Verification
- **Multi-Container Bridge Topology (`10.235.35.0/24`):** 5 containers (`auth` `10.235.35.10`, `payment` `10.235.35.11`, `inventory` `10.235.35.12`, `gateway` `10.235.35.13`, `causal-runner` `10.235.35.14`) built from `experiments/Dockerfile.causal` (`python:3.12-slim` + `iproute2`) with `cap_add: [NET_ADMIN]` and named Docker volume `service_state:/data`.
- **`tc netem` Kernel Verification:** `tc qdisc replace dev eth0 root netem delay 22ms 6ms distribution normal` **SUCCEEDED** (`tc_netem_supported: true`, `qdisc netem ... delay 22ms 6ms`). Used directly inside `payment` container for `dependency_latency`, remediated via `tc qdisc del dev eth0 root`.
- **Real Container Kill/Start & Volume Persistence:**
  - `payment_outage` and `inventory_outage` issue `SIGKILL` via Docker Engine API (`POST /containers/{id}/kill?signal=SIGKILL`), corrupt the active SQLite file on Docker volume `service_state:/data`, restore (`B=1` SHA-256 verified snapshot copy vs `B=0` 8,000-row SQLite rebuild), and `docker start` the killed container (`POST /containers/{id}/start`).
  - Explicit `docker restart` + named-volume integrity pre-check (`inventory` container): `restart_ready_s = 1.70 s`, `post_restart_rows = 8000`, `pre_restart_sha256 == post_restart_sha256 == 4728b4d62cd59e2656e64e5a607126b82022195cc3cf8e1ca027348902d79f7a`.

## Verified Summary Metrics

### A. Localhost Multi-Process HTTP Suite (`experiments/results/summary.json`, preserved)
- `payment_outage`: `-242.92 ms` (`95%` Student CI `[-271.47, -214.37]` ms; sign-flip $p = 5.0\times 10^{-5}$)
- `inventory_outage`: `-213.04 ms` (`[-245.39, -180.68]` ms; sign-flip $p = 5.0\times 10^{-5}$)
- `dependency_latency`: `-110.64 ms` (`[-173.15, -48.13]` ms; sign-flip $p = 3.5\times 10^{-4}$); block-0 outlier verified exact at `+759.0556 ms` (`+759.1 ms`, `1111` at `o=7` minus `0000` at `o=13`).
- `benign_probe`: `-0.26 ms` (`[-6.64, +6.13]` ms; sign-flip $p = 0.9339$); `1,440/1,440` faults clean, `448/480` (`93.33%`) benign within `18 ms` SLO.
- IAM boundary (`iam_auth_boundary.csv`): `I=0` blocks `0/30`; `I=1` blocks `30/30` (`100%`) HTTP 403 (`27.03 ms` mean gate latency).

### B. Live Multi-Container Docker Compose Suite (`experiments/results/docker_compose_summary.json`)
- **Paired Full-vs-Empty Contrasts (`1111` minus `0000`, $B=30$ blocks/fault, `docker_compose_paired_contrasts.csv`):**
  - `payment_outage` (`docker_kill+volume_corrupt`): `751.47 -> 593.05 ms`, diff `-158.42 ms` (Student CI `[-176.27, -140.57]` ms, Boot CI `[-176.13, -141.74]` ms, sign-flip $p = 5.0\times 10^{-5}$)
  - `inventory_outage` (`docker_kill+volume_corrupt`): `772.51 -> 591.64 ms`, diff `-180.87 ms` (Student CI `[-201.50, -160.24]` ms, Boot CI `[-200.33, -161.28]` ms, sign-flip $p = 5.0\times 10^{-5}$)
  - `dependency_latency` (`tc_netem_22ms_6ms`): `313.74 -> 128.46 ms`, diff `-185.29 ms` (Student CI `[-193.36, -177.22]` ms, Boot CI `[-192.65, -177.76]` ms, sign-flip $p = 5.0\times 10^{-5}$)
  - `benign_probe`: `8.21 -> 8.35 ms`, diff `+0.14 ms` (Student CI `[-0.25, +0.53]` ms, Boot CI `[-0.21, +0.52]` ms, sign-flip $p = 0.4619$)
- **Clean Recovery & Volume Persistence:** `1,920 / 1,920` (`100.0%`) clean recovery across all faults (`1,440/1,440`) and benign probes (`480/480`); `1,920 / 1,920` (`100.0%`) volume persistence.
- **Walsh–Hadamard Main & Key Interaction Effects (`docker_compose_walsh_effects.csv`):**
  - Backup ($B$): `-20.30 ms` (`[-27.85, -12.75]`, payment), `-21.11 ms` (`[-27.57, -14.65]`, inventory), `-0.17 ms` (`[-3.34, +3.00]`, `tc netem` latency)
  - IAM ($I$): `+3.14 ms` (`[-3.02, +9.31]`, payment), `+0.20 ms` (`[-7.98, +8.38]`, inventory), `+0.68 ms` (`[-3.05, +4.40]`, `tc netem` latency), with `I x R = -21.03 ms` (`[-34.73, -7.33]`) on payment outage
  - Health ($H$): `-44.21 ms` (payment), `-40.50 ms` (inventory), `-53.34 ms` (`tc netem` latency)
  - Runbook ($R$): `-104.63 ms` (payment), `-108.29 ms` (inventory), `-131.79 ms` (`tc netem` latency)
  - `H x R`: `-8.81 ms` (payment), `-5.52 ms` (inventory), `-4.60 ms` (`tc netem` latency)
- **IAM Boundary Audit (`docker_compose_iam_boundary.csv`):** `I=0` blocks `0/30` (`0.0%`, `0.0001 ms`); `I=1` blocks `30/30` (`100.0%`) unauthorized `recovery_admin` probes via HTTP 403 (`2.28 ms` mean gate latency over Docker bridge).
