# Non-Circular Matched Factorial Evaluation of Cyber-Resilience Controls

**Public Reproducibility Code, Benchmark Data, and Publication Figure Artifact (`v1.0.0`)**

Live 5-container Docker Compose (SIGKILL + named-volume SQLite recovery + Linux kernel tc netem 22ms/6ms), localhost HTTP microservice testbed, Walsh-Hadamard attribution, and V2 vector figures (N=1,920 per substrate).

## Repository Structure

- `experiments/` — Executable simulation, statistical analysis, and verification scripts along with exact CSV/JSON result tables.
- `reproducibility/` — Archived baseline verification scripts and preserved benchmark data records (when applicable).
- `figures_studio/` — Standalone LaTeX/TikZ (`.tikz.tex`) and Python/Matplotlib (`script.py`, `q1_figure_kit.py`) figure generators with traceable `plot_data.csv`, `provenance.json`, PDF, SVG, and 600 DPI PNG outputs.
- `requirements.txt` — Python dependencies required to execute reproducibility and plotting scripts.
- `SHA256SUMS.txt` — Cryptographic integrity manifest for all archived files.
- `CITATION.cff` & `.zenodo.json` — Structured citation and Zenodo archival metadata.

## License & Scope

Released under the [MIT License](LICENSE). This repository contains strictly the standalone academic code, benchmark data, and figure-generation pipelines required to reproduce the published manuscript results.
