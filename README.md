# bioprinting-ai-mining-framework

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.19885393.svg)](https://doi.org/10.5281/zenodo.19885393)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.13+](https://img.shields.io/badge/python-3.13+-blue.svg)](https://www.python.org/downloads/)

A reproducible four-axis literature mining framework for systematic analysis of the
intersection between 3D bioprinting and artificial intelligence (2015–2026).

This repository contains the configuration files and Python scripts used to generate
the quantitative backbone — publication counts, citation distributions, and
functional-domain mappings — of the review article *Next Phase is AI-Native 3D
Bioprinting* (submitted to the *Journal of Functional Biomaterials*).

## Overview

The framework executes a structured, four-axis search over PubMed, augments results
with citation metrics from OpenAlex, and produces summary tables and figures. The
four axes are:

- **BIO** — 3D bioprinting technology (16 title/abstract terms + MeSH "Bioprinting")
- **AIF** — AI function in pipeline, six sub-axes (bioink design, process
  optimization, real-time monitoring, viability prediction, scaffold/function
  matching, clinical translation)
- **AIM** — AI method (general ML, deep learning, computer vision, generative
  models, reinforcement/Bayesian, digital twin)
- **APP** — Target tissue/application (bone, cartilage, skin, vascular, neural,
  organoid/tumor, liver, cornea, cardiac)

A total of 18 PubMed queries are constructed by combining these axes (3 baseline,
6 AIF intersections, 9 APP intersections). All API calls use freely available
public endpoints (NCBI Entrez, OpenAlex, Crossref) under polite-pool conventions.

## Repository structure

```
bioprinting-ai-mining-framework/
├── config/
│   └── search_terms.yaml       # 18-query four-axis configuration
├── scripts/
│   ├── literature_search.py    # PubMed Entrez year-by-year counts
│   ├── top_cited.py            # OpenAlex citation extraction + Crossref check
│   ├── build_master_unique.py  # Deduplication across queries
│   └── field_analysis.py       # Numerical summaries + JFB-compliant TIFF figures
├── data/
│   └── sample/                 # Example outputs (small, for documentation only)
├── requirements.txt
├── CITATION.cff
├── LICENSE
└── README.md
```

## Installation

Requires **Python 3.13+** (tested on 3.13.11).

```bash
git clone https://github.com/zivanovicmkg/bioprinting-ai-mining-framework.git
cd bioprinting-ai-mining-framework
pip install -r requirements.txt
```

Before running, set your contact email in `config/search_terms.yaml` (required by
NCBI Entrez and used as polite-pool identifier for OpenAlex/Crossref).

## Usage

The four scripts run sequentially. Each reads from `config/search_terms.yaml`
and writes outputs to `data/`. Logs go to `logs/` (created automatically).

### 1. PubMed literature counts

```bash
python scripts/literature_search.py            # all 18 queries
python scripts/literature_search.py --list     # list configured queries
python scripts/literature_search.py --test bio_x_aim   # single query
```

Produces per-query year-by-year CSVs and a wide-format `matrix.csv` in
`data/search_results/`.

### 2. Top-cited extraction

```bash
python scripts/top_cited.py                    # default: top 20 per query
python scripts/top_cited.py --top 30           # top 30 per query
python scripts/top_cited.py --skip-crossref    # skip Crossref sanity check (faster)
```

For each query, fetches PMIDs via Entrez, retrieves DOIs and metadata, then queries
OpenAlex in batches of 50 DOIs (pipe-separated OR). Optionally cross-checks the
top candidates against Crossref. Output: `data/top_cited/top_<query>.csv` (alltime
impact) and `top_<query>_recent_impact.csv` (citations per year).

### 3. Master deduplicated table

```bash
python scripts/build_master_unique.py
```

Aggregates all per-query top-N CSVs into a single deduplicated `master_unique.csv`
with `appears_in` and `appears_count` columns indicating cross-domain coverage.

### 4. Numerical summary and figures

```bash
python scripts/field_analysis.py
```

Produces:

- `data/analysis/numerical_summary.md` — headline numbers and growth statistics
- `data/analysis/field_map.md` — per-section recommended reading lists
- `data/analysis/figures/fig*.tiff` — five 600 dpi TIFF figures, all under the
  4 MB JFB submission limit

## Reproducibility notes

- All API endpoints used are open and free (no credentials beyond a contact email).
- A 0.4 s sleep separates consecutive Entrez calls (configurable in YAML).
- OpenAlex queries use the `mailto` polite-pool parameter.
- Total runtime for the full pipeline (18 queries, all citation lookups, figure
  generation) is approximately 30 minutes on a typical workstation.
- Counts can vary slightly across runs as PubMed and OpenAlex indexes update;
  fluctuations of 1–3% in any single query are expected.

## Citation

If you use this framework, please cite both the software and the associated
review article:

**Software:**

> Živanović, M. N. (2026). *bioprinting-ai-mining-framework* (v1.0.0)
> [Computer software]. Zenodo. https://doi.org/10.5281/zenodo.19885393

**Associated paper:**

> Zdravković, N.; …; Živanović, M. N. Next Phase is AI-Native 3D Bioprinting.
> *Journal of Functional Biomaterials* (under review, 2026).

A `CITATION.cff` file is provided for GitHub's "Cite this repository" feature.

## License

- **Code** (`scripts/`, `config/`): MIT License — see [LICENSE](LICENSE).
- **Sample data** (`data/sample/`): CC BY 4.0.

## Author

**Marko N. Živanović** — University of Kragujevac, Serbia
[marko.zivanovic@uni.kg.ac.rs](mailto:marko.zivanovic@uni.kg.ac.rs)

## Acknowledgments

This framework builds on lessons from an earlier prototype
([octe-ai-mining-framework](https://github.com/zivanovicmkg/octe-ai-mining-framework),
v1.0.1, 2025), which addressed a different scientific domain. The present
framework was rewritten around a four-axis structure and configuration-driven
querying suited to systematic-review workflows.
