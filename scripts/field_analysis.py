#!/usr/bin/env python3
"""
field_analysis.py
=================
Generate analytical outputs from search_results matrix and top_cited CSVs:
  1. Field map (Markdown) — per-section recommended reading lists
  2. Visualizations — TIFF 600 dpi (JFB-compliant, <4 MB per figure)
  3. Numerical summary — key statistics for paper Introduction/Section 1

Outputs go to data/analysis/.

Usage:
    python scripts/field_analysis.py
"""

import logging
import sys
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SEARCH_DIR = PROJECT_ROOT / "data" / "search_results"
TOP_DIR = PROJECT_ROOT / "data" / "top_cited"
OUT_DIR = PROJECT_ROOT / "data" / "analysis"
FIG_DIR = OUT_DIR / "figures"
LOG_DIR = PROJECT_ROOT / "logs"

# JFB figure requirements
FIG_DPI = 600
FIG_FORMAT = "tiff"
FIG_MAX_MB = 4.0
# TIFF compression: LZW = lossless, big size reduction
FIG_KWARGS = {
    "dpi": FIG_DPI,
    "format": FIG_FORMAT,
    "bbox_inches": "tight",
    "pil_kwargs": {"compression": "tiff_lzw"},
}

# Section assignments
SECTION_MAP = {
    "bio_all":                ("Section 1 — Field overview",      "Bioprinting baseline (no AI filter)"),
    "bio_x_aim":              ("Section 1 — Core intersection",   "Bioprinting x AI (must-read)"),
    "bio_aif_bioink_design":  ("Section 3.1 — Bioink design",     "AI-driven bioink formulation"),
    "bio_aif_process_opt":    ("Section 3.2 — Process optimization", "Print parameter tuning"),
    "bio_aif_monitoring":     ("Section 3.3 — Real-time monitoring", "QC and defect detection"),
    "bio_aif_viability":      ("Section 3.4 — Viability prediction", "Cell survival, differentiation"),
    "bio_aif_scaffold":       ("Section 3.5 — Scaffold/function", "Topology and mechanical performance"),
    "bio_aif_translation":    ("Section 3.6 — Clinical translation", "Patient-specific manufacturing"),
    "bio_app_bone":           ("Section 6 — Bone",                "Bone tissue engineering"),
    "bio_app_cartilage":      ("Section 6 — Cartilage",           "Cartilage/osteochondral"),
    "bio_app_skin":           ("Section 6 — Skin",                "Skin and wound healing"),
    "bio_app_vascular":       ("Section 6 — Vascular",            "Vascular tissue"),
    "bio_app_neural":         ("Section 6 — Neural",              "Nerve/brain"),
    "bio_app_organoid":       ("Section 6 — Organoid",            "Organoid/tumor models"),
    "bio_app_liver":          ("Section 6 — Liver",               "Hepatic (emerging)"),
    "bio_app_cornea":         ("Section 6 — Cornea",              "Corneal (emerging)"),
    "bio_app_cardiac":        ("Section 6 — Cardiac",             "Cardiac (emerging)"),
}

AIF_QUERIES = [
    "bio_aif_bioink_design", "bio_aif_process_opt", "bio_aif_monitoring",
    "bio_aif_viability", "bio_aif_scaffold", "bio_aif_translation",
]
APP_QUERIES = [
    "bio_app_bone", "bio_app_cartilage", "bio_app_skin", "bio_app_vascular",
    "bio_app_neural", "bio_app_organoid", "bio_app_liver", "bio_app_cornea",
    "bio_app_cardiac",
]


def setup_logging():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = LOG_DIR / f"field_analysis_{ts}.log"
    logger = logging.getLogger("analysis")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    fmt = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(fh)
    logger.addHandler(sh)
    return logger


def check_fig_size(path: Path, logger: logging.Logger):
    size_mb = path.stat().st_size / (1024 * 1024)
    status = "OK" if size_mb <= FIG_MAX_MB else "OVER LIMIT"
    logger.info(f"  {path.name}: {size_mb:.2f} MB [{status}]")
    if size_mb > FIG_MAX_MB:
        logger.warning(f"  {path.name} exceeds {FIG_MAX_MB} MB JFB limit")


# ============================================================
# Numerical summary
# ============================================================
def numerical_summary(matrix_df, logger):
    stats = {}
    for col in ["bio_all", "bio_x_aim", "aim_all"]:
        if col in matrix_df.columns:
            stats[f"total_{col}"] = int(matrix_df[col].sum())

    years = matrix_df["Year"].tolist()
    if 2015 in years and 2025 in years:
        r2015 = matrix_df[matrix_df["Year"] == 2015].iloc[0]
        r2025 = matrix_df[matrix_df["Year"] == 2025].iloc[0]
        for col in ["bio_all", "bio_x_aim", "aim_all"]:
            if col in matrix_df.columns:
                v2015 = int(r2015[col])
                v2025 = int(r2025[col])
                stats[f"{col}_2015"] = v2015
                stats[f"{col}_2025"] = v2025
                stats[f"{col}_growth_x"] = round(v2025 / v2015, 1) if v2015 > 0 else None

    if 2024 in years and 2025 in years:
        v24 = int(matrix_df[matrix_df["Year"] == 2024]["bio_x_aim"].iloc[0])
        v25 = int(matrix_df[matrix_df["Year"] == 2025]["bio_x_aim"].iloc[0])
        stats["bio_x_aim_2024"] = v24
        stats["bio_x_aim_2025"] = v25
        stats["bio_x_aim_yoy_2024_to_2025"] = round(v25 / v24, 2) if v24 else None

    aif_totals = {}
    for q in AIF_QUERIES:
        if q in matrix_df.columns:
            aif_totals[q] = int(matrix_df[q].sum())
    stats["aif_totals"] = aif_totals

    app_totals = {}
    for q in APP_QUERIES:
        if q in matrix_df.columns:
            app_totals[q] = int(matrix_df[q].sum())
    stats["app_totals"] = app_totals

    return stats


def write_summary_md(stats, master_df, logger):
    lines = []
    lines.append("# Numerical Summary — Bioprinting + AI Field\n")
    lines.append(f"_Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}_\n")

    lines.append("\n## 1. Headline numbers\n")
    lines.append(f"- Total bioprinting publications (2015-2026): **{stats.get('total_bio_all', 'NA')}**")
    lines.append(f"- Total AI publications (2015-2026): **{stats.get('total_aim_all', 'NA')}**")
    lines.append(f"- Bioprinting x AI intersection (2015-2026): **{stats.get('total_bio_x_aim', 'NA')}**")

    lines.append("\n## 2. Growth (2015 -> 2025)\n")
    lines.append("| Domain | 2015 | 2025 | Growth |")
    lines.append("|---|---|---|---|")
    for col, label in [("bio_all", "Bioprinting"),
                        ("aim_all", "AI"),
                        ("bio_x_aim", "Bioprinting x AI")]:
        v15 = stats.get(f"{col}_2015", "NA")
        v25 = stats.get(f"{col}_2025", "NA")
        gx = stats.get(f"{col}_growth_x")
        gx_str = f"{gx}x" if gx else "NA"
        lines.append(f"| {label} | {v15} | {v25} | {gx_str} |")

    if "bio_x_aim_yoy_2024_to_2025" in stats:
        lines.append("\n## 3. 2024 -> 2025 acceleration in Bioprinting x AI\n")
        lines.append(f"- 2024: **{stats['bio_x_aim_2024']}** publications")
        lines.append(f"- 2025: **{stats['bio_x_aim_2025']}** publications")
        lines.append(f"- Year-on-year multiplier: **{stats['bio_x_aim_yoy_2024_to_2025']}x**")

    lines.append("\n## 4. AI function distribution (Section 3 sub-axes)\n")
    lines.append("| AIF sub-axis | Total publications |")
    lines.append("|---|---|")
    aif = stats.get("aif_totals", {})
    for q in AIF_QUERIES:
        lines.append(f"| {SECTION_MAP[q][0]} | {aif.get(q, 0)} |")

    lines.append("\n## 5. Application distribution (Section 6)\n")
    lines.append("| Tissue / target | Total publications |")
    lines.append("|---|---|")
    app = stats.get("app_totals", {})
    for q in APP_QUERIES:
        lines.append(f"| {SECTION_MAP[q][0].split(' - ')[1] if ' - ' in SECTION_MAP[q][0] else SECTION_MAP[q][0]} | {app.get(q, 0)} |")

    lines.append("\n## 6. Master unique top-cited corpus\n")
    lines.append(f"- Unique papers in top-20 across queries: **{len(master_df)}**")
    lines.append(f"- Cross-domain (in 3+ queries): **{(master_df['appears_count'] >= 3).sum()}**")
    lines.append(f"- Multi-domain (in 2+ queries): **{(master_df['appears_count'] >= 2).sum()}**")

    fp = OUT_DIR / "numerical_summary.md"
    fp.write_text("\n".join(lines), encoding="utf-8")
    logger.info(f"Numerical summary saved: {fp}")


# ============================================================
# Field map
# ============================================================
def write_field_map(logger):
    lines = []
    lines.append("# Field Map — Recommended reading by paper section\n")
    lines.append(f"_Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}_\n")
    lines.append("Each section lists the top 10 most-cited papers from the corresponding query.\n")
    lines.append("Two views: **All-time citations** and **Recent impact** (citations per year).\n")
    lines.append("Use this as a triage list — read all-time top first, then recent impact for emerging work.\n")

    for q, (sect, desc) in SECTION_MAP.items():
        lines.append(f"\n---\n\n## {sect}\n")
        lines.append(f"_{desc}_  (query: `{q}`)\n")

        for tag, suffix in [("All-time", ""), ("Recent impact (cit/yr)", "_recent_impact")]:
            fp = TOP_DIR / f"top_{q}{suffix}.csv"
            if not fp.exists():
                continue
            df = pd.read_csv(fp)
            if df.empty:
                lines.append(f"\n_No data for {tag}._\n")
                continue
            lines.append(f"\n### {tag} top 10\n")
            lines.append("| # | Cit | Cit/Yr | Year | OA | Title | Journal |")
            lines.append("|---|---|---|---|---|---|---|")
            for _, r in df.head(10).iterrows():
                title = str(r.get("title", "")).replace("|", "/")[:90]
                journal = str(r.get("journal", "")).replace("|", "/")[:30]
                oa = "Y" if r.get("is_oa") else "N"
                lines.append(
                    f"| {r['rank']} | {r['citations_openalex']} | "
                    f"{r['citations_per_year']} | {r['year']} | {oa} | "
                    f"{title} | {journal} |"
                )

    fp = OUT_DIR / "field_map.md"
    fp.write_text("\n".join(lines), encoding="utf-8")
    logger.info(f"Field map saved: {fp}")


# ============================================================
# Visualizations
# ============================================================
def fig_growth_curves(matrix_df, logger):
    """Figure: growth of bio, AI, and intersection over years."""
    fig, ax = plt.subplots(figsize=(7, 5))
    years = matrix_df["Year"]
    if "bio_all" in matrix_df.columns:
        ax.plot(years, matrix_df["bio_all"], marker="o", linewidth=2,
                label="3D bioprinting (all)", color="#2E75B6")
    if "bio_x_aim" in matrix_df.columns:
        ax.plot(years, matrix_df["bio_x_aim"], marker="s", linewidth=2,
                label="Bioprinting x AI", color="#C00000")
    ax.set_xlabel("Year", fontsize=11)
    ax.set_ylabel("Publications per year", fontsize=11)
    ax.set_title("Growth of bioprinting and AI-bioprinting literature, 2015-2026",
                 fontsize=12, pad=10)
    ax.legend(fontsize=10, frameon=False, loc="upper left")
    ax.grid(True, alpha=0.3, linestyle="--")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fp = FIG_DIR / "fig1_growth_curves.tiff"
    fig.savefig(fp, **FIG_KWARGS)
    plt.close(fig)
    check_fig_size(fp, logger)


def fig_growth_log(matrix_df, logger):
    """Figure: log-scale growth, all 3 axes (shows acceleration)."""
    fig, ax = plt.subplots(figsize=(7, 5))
    years = matrix_df["Year"]
    if "aim_all" in matrix_df.columns:
        ax.semilogy(years, matrix_df["aim_all"], marker="^", linewidth=2,
                    label="AI (all literature)", color="#7030A0")
    if "bio_all" in matrix_df.columns:
        ax.semilogy(years, matrix_df["bio_all"], marker="o", linewidth=2,
                    label="3D bioprinting", color="#2E75B6")
    if "bio_x_aim" in matrix_df.columns:
        ax.semilogy(years, matrix_df["bio_x_aim"], marker="s", linewidth=2,
                    label="Bioprinting x AI", color="#C00000")
    ax.set_xlabel("Year", fontsize=11)
    ax.set_ylabel("Publications per year (log scale)", fontsize=11)
    ax.set_title("Comparative growth (log scale): AI grows fast, "
                 "bioprinting+AI grows faster",
                 fontsize=12, pad=10)
    ax.legend(fontsize=10, frameon=False, loc="upper left")
    ax.grid(True, alpha=0.3, linestyle="--", which="both")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fp = FIG_DIR / "fig2_growth_logscale.tiff"
    fig.savefig(fp, **FIG_KWARGS)
    plt.close(fig)
    check_fig_size(fp, logger)


def fig_aif_heatmap(matrix_df, logger):
    """Heatmap: AIF sub-axes (rows) vs years (cols)."""
    cols = [c for c in AIF_QUERIES if c in matrix_df.columns]
    if not cols:
        return
    data = matrix_df.set_index("Year")[cols].T
    nice_labels = [SECTION_MAP[c][0].replace("Section 3.", "3.")
                   .replace(" - ", ": ") for c in cols]
    data.index = nice_labels

    fig, ax = plt.subplots(figsize=(9, 5))
    sns.heatmap(data, annot=True, fmt="d", cmap="YlOrRd",
                cbar_kws={"label": "Publications/year"},
                ax=ax, linewidths=0.3, linecolor="white",
                annot_kws={"size": 8})
    ax.set_xlabel("Year", fontsize=11)
    ax.set_ylabel("")
    ax.set_title("AI-function distribution in 3D bioprinting literature",
                 fontsize=12, pad=10)
    plt.setp(ax.get_xticklabels(), rotation=0)
    plt.setp(ax.get_yticklabels(), rotation=0)
    fp = FIG_DIR / "fig3_aif_heatmap.tiff"
    fig.savefig(fp, **FIG_KWARGS)
    plt.close(fig)
    check_fig_size(fp, logger)


def fig_app_distribution(matrix_df, logger):
    """Bar chart: total publications per APP, sorted desc."""
    cols = [c for c in APP_QUERIES if c in matrix_df.columns]
    totals = {SECTION_MAP[c][0].split(" - ")[1] if " - " in SECTION_MAP[c][0]
              else c: int(matrix_df[c].sum()) for c in cols}
    items = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    labels = [k for k, _ in items]
    values = [v for _, v in items]

    fig, ax = plt.subplots(figsize=(8, 5))
    colors = sns.color_palette("crest", n_colors=len(labels))
    bars = ax.barh(labels, values, color=colors)
    for bar, val in zip(bars, values):
        ax.text(val + max(values) * 0.01, bar.get_y() + bar.get_height() / 2,
                str(val), va="center", fontsize=9)
    ax.set_xlabel("Total publications (2015-2026)", fontsize=11)
    ax.set_title("Application distribution: where AI-bioprinting research concentrates",
                 fontsize=12, pad=10)
    ax.invert_yaxis()
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fp = FIG_DIR / "fig4_app_distribution.tiff"
    fig.savefig(fp, **FIG_KWARGS)
    plt.close(fig)
    check_fig_size(fp, logger)


def fig_aif_distribution(matrix_df, logger):
    """Bar chart: total publications per AIF sub-axis."""
    cols = [c for c in AIF_QUERIES if c in matrix_df.columns]
    totals = {SECTION_MAP[c][0].replace("Section 3.", "3.")
              .replace(" - ", ": "): int(matrix_df[c].sum()) for c in cols}
    items = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    labels = [k for k, _ in items]
    values = [v for _, v in items]

    fig, ax = plt.subplots(figsize=(8, 4.5))
    colors = sns.color_palette("rocket_r", n_colors=len(labels))
    bars = ax.barh(labels, values, color=colors)
    for bar, val in zip(bars, values):
        ax.text(val + max(values) * 0.01, bar.get_y() + bar.get_height() / 2,
                str(val), va="center", fontsize=9)
    ax.set_xlabel("Total publications (2015-2026)", fontsize=11)
    ax.set_title("AI-function distribution: which roles dominate the field",
                 fontsize=12, pad=10)
    ax.invert_yaxis()
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    fp = FIG_DIR / "fig5_aif_distribution.tiff"
    fig.savefig(fp, **FIG_KWARGS)
    plt.close(fig)
    check_fig_size(fp, logger)


# ============================================================
# Main
# ============================================================
def main():
    logger = setup_logging()
    logger.info("=== Field analysis ===")
    logger.info(f"Output directory: {OUT_DIR}")

    matrix_path = SEARCH_DIR / "matrix.csv"
    master_path = TOP_DIR / "master_unique.csv"

    if not matrix_path.exists():
        logger.error(f"Missing: {matrix_path}")
        sys.exit(1)
    if not master_path.exists():
        logger.error(f"Missing: {master_path}")
        sys.exit(1)

    matrix_df = pd.read_csv(matrix_path)
    master_df = pd.read_csv(master_path)
    logger.info(f"Matrix: {len(matrix_df)} years x {len(matrix_df.columns)-1} queries")
    logger.info(f"Master: {len(master_df)} unique papers")

    logger.info("\n--- Numerical summary ---")
    stats = numerical_summary(matrix_df, logger)
    write_summary_md(stats, master_df, logger)

    logger.info("\n--- Field map ---")
    write_field_map(logger)

    logger.info("\n--- Generating TIFF figures (600 dpi, JFB-compliant) ---")
    fig_growth_curves(matrix_df, logger)
    fig_growth_log(matrix_df, logger)
    fig_aif_heatmap(matrix_df, logger)
    fig_app_distribution(matrix_df, logger)
    fig_aif_distribution(matrix_df, logger)

    logger.info("\n=== Done ===")
    logger.info(f"Outputs in: {OUT_DIR}")


if __name__ == "__main__":
    main()
