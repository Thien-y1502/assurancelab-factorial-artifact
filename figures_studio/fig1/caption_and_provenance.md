# Figure 1 Caption and Provenance

## English Caption
Two-layer non-circular microservice fault-injection and Walsh-Hadamard causal attribution architecture. The upper engineering layer executes independent localhost HTTP service processes (`Gateway`, `Payment`, `Inventory`, `Auth`) under four fault regimes (`payment_outage`, `inventory_outage`, `dependency_latency`, and `benign_probe`) and four physical/software actuators `(B, I, H, R)` with stage-wise telemetry. Across the observable telemetry boundary, the lower scientific layer allocates all 16 arm bundles within 30 randomized matched blocks, decomposes block-mean recovery surfaces via the orthonormal Walsh-Hadamard basis, and enforces negative-control and authorization-boundary falsification before emitting bounded mechanism conclusions.

## Provenance & QA
- Generator: `figures_studio/fig1/script.py` (Matplotlib vector PDF/SVG with `svg.fonttype='none'`, `pdf.fonttype=42`, 600 DPI PNG)
- Semantic Ledger: `figures_studio/fig1/plot_data.csv`
- Visual QA: Inspected `fig1.png` (`600` DPI); zero text overlap, zero clipped boxes, orthogonal boundary bus routed cleanly outside labels, Okabe-Ito colorblind-safe palette.
