# Non-Circular Matched Factorial Evaluation of Cyber-Resilience Controls

**Public Reproducibility Code, Benchmark Data, and Publication Figure Artifact (`v1.0.0`)**

Live 5-container Docker Compose (SIGKILL + SQLite recovery + tc netem), localhost HTTP microservice testbed, Walsh-Hadamard 60-contrast Holm attribution, and V2 vector figures.

## Repository Structure

- `experiments/` — Executable simulation, statistical analysis, and verification scripts along with exact CSV/JSON result tables.
- `reproducibility/` — Archived baseline verification scripts and preserved benchmark data records (when applicable).
- `figures_studio/` — Standalone LaTeX/TikZ (`.tikz.tex`) and Python/Matplotlib (`script.py`, `q1_figure_kit.py`) figure generators with traceable `plot_data.csv`, `provenance.json`, PDF, SVG, and 600 DPI PNG outputs.
- `requirements.txt` — Python dependencies required to execute reproducibility and plotting scripts.
- `SHA256SUMS.txt` — Cryptographic integrity manifest for all archived files.
- `CITATION.cff` & `.zenodo.json` — Structured citation and Zenodo archival metadata.

## Quick CPU Start (scikit-learn / NumPy / SciPy — No PyTorch Required)

To verify all published paired contrasts, $2^4$ Walsh--Hadamard attributions (cross-checked via `sklearn.linear_model.LinearRegression`), HTTP~403 IAM boundary audits, and analytic saturation diagnostics completely offline on CPU (no Docker daemon or PyTorch required):

```bash
pip install -r requirements_cpu.txt
py -3.12 run_sklearn_repro.py
```

Outputs and publication-ready summary plots are written to `outputs_cpu/` in under 5 seconds.

## License & Scope

Released under the [MIT License](LICENSE). This repository contains strictly the standalone academic code, benchmark data, and figure-generation pipelines required to reproduce the published manuscript results.
