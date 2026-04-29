#!/usr/bin/env python3
"""
literature_search.py
====================
PubMed literature mining for bioprinting + AI review.
Reads query configuration from config/search_terms.yaml,
runs year-by-year counts for each query, saves per-query CSVs
and a matrix CSV (year x query).

Usage:
    python scripts/literature_search.py                    # all queries
    python scripts/literature_search.py --test bio_x_aim   # single query
    python scripts/literature_search.py --list             # list queries
"""

import argparse
import csv
import logging
import sys
import time
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

import yaml
from Bio import Entrez
from tqdm import tqdm

# ============================================================
# Paths (relative to project root)
# ============================================================
PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config" / "search_terms.yaml"
OUTPUT_DIR = PROJECT_ROOT / "data" / "search_results"
LOG_DIR = PROJECT_ROOT / "logs"


# ============================================================
# Configuration loading
# ============================================================
def load_config(path: Path) -> dict:
    """Load YAML configuration."""
    if not path.exists():
        raise FileNotFoundError(f"Config not found: {path}")
    with open(path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    if cfg.get("email", "").endswith("example.com"):
        raise ValueError(
            "You must set a real email in config/search_terms.yaml "
            "(NCBI rule)."
        )
    return cfg


# ============================================================
# Logging setup
# ============================================================
def setup_logging(log_path: Path) -> logging.Logger:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("litsearch")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(sh)

    return logger


# ============================================================
# Query construction
# ============================================================
def ta_or(terms: list[str]) -> str:
    """Build (Title/Abstract) OR block from a list of terms."""
    parts = [f'"{t}"[Title/Abstract]' for t in terms]
    return "(" + " OR ".join(parts) + ")"


def mesh_or(terms: list[str]) -> str:
    """Build MeSH OR block."""
    parts = [f'"{t}"[MeSH Terms]' for t in terms]
    return "(" + " OR ".join(parts) + ")"


def build_axis_block(cfg: dict, axis: str, sub: str | None = None) -> str:
    """
    Build a single axis block (one of BIO, AIF, AIM, APP).
    Combines [Title/Abstract] OR-block with MeSH OR-block (if present).
    """
    if axis == "bio":
        node = cfg["bio_terms"]
    elif axis == "aif":
        if not sub:
            raise ValueError("AIF axis requires sub-axis")
        node = cfg["aif_terms"][sub]
    elif axis == "aim":
        sub = sub or "general"
        node = cfg["aim_terms"][sub]
    elif axis == "app":
        if not sub:
            raise ValueError("APP axis requires sub-axis")
        node = cfg["app_terms"][sub]
    else:
        raise ValueError(f"Unknown axis: {axis}")

    parts = []
    if "title_abstract" in node and node["title_abstract"]:
        parts.append(ta_or(node["title_abstract"]))
    if "mesh" in node and node["mesh"]:
        parts.append(mesh_or(node["mesh"]))

    if not parts:
        raise ValueError(f"Axis {axis}/{sub} has no terms")
    if len(parts) == 1:
        return parts[0]
    return "(" + " OR ".join(parts) + ")"


def build_query(cfg: dict, query_def: dict) -> str:
    """Build full PubMed query string for one query definition from YAML."""
    blocks = []
    for block in query_def["blocks"]:
        axis = block["axis"]
        sub = block.get("sub")
        blocks.append(build_axis_block(cfg, axis, sub))
    core = " AND ".join(blocks)
    pubtypes = cfg.get("pubtypes", "")
    if pubtypes:
        return f"({core}) AND {pubtypes}"
    return f"({core})"


# ============================================================
# PubMed querying
# ============================================================
def year_filter(y: int) -> str:
    return f'("{y}"[Date - Publication])'


def count_for_year(query: str, year: int, sleep_sec: float) -> int:
    """Run a single PubMed count query for a given year."""
    full_query = f"({query}) AND {year_filter(year)}"
    handle = Entrez.esearch(db="pubmed", term=full_query, retmax=0)
    record = Entrez.read(handle)
    handle.close()
    time.sleep(sleep_sec)
    return int(record.get("Count", "0"))


def run_query_yearly(
    query_name: str,
    query: str,
    years: list[int],
    sleep_sec: float,
    logger: logging.Logger,
) -> dict[int, int]:
    """Run a query across a year range, returning {year: count}."""
    counts = {}
    for y in tqdm(years, desc=f"  {query_name}", leave=False):
        try:
            counts[y] = count_for_year(query, y, sleep_sec)
        except Exception as e:
            logger.error(f"  {query_name} year {y}: {e}")
            counts[y] = -1  # mark as error
    total = sum(c for c in counts.values() if c > 0)
    logger.info(f"  {query_name}: total={total}")
    return counts


# ============================================================
# Output
# ============================================================
def save_yearly_csv(name: str, counts: dict[int, int], outdir: Path) -> Path:
    outdir.mkdir(parents=True, exist_ok=True)
    fp = outdir / f"{name}.csv"
    with open(fp, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Year", "Count"])
        for y in sorted(counts.keys()):
            w.writerow([y, counts[y]])
    return fp


def save_matrix(
    all_counts: dict[str, dict[int, int]],
    years: list[int],
    outdir: Path,
) -> Path:
    fp = outdir / "matrix.csv"
    query_names = list(all_counts.keys())
    with open(fp, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Year"] + query_names)
        for y in years:
            row = [y] + [all_counts[q].get(y, 0) for q in query_names]
            w.writerow(row)
    return fp


def save_query_log(
    queries: OrderedDict[str, str],
    outdir: Path,
) -> Path:
    """Save the actual PubMed query strings used (for transparency)."""
    fp = outdir / "queries_used.txt"
    with open(fp, "w", encoding="utf-8") as f:
        for name, q in queries.items():
            f.write(f"=== {name} ===\n{q}\n\n")
    return fp


# ============================================================
# Main
# ============================================================
def main():
    parser = argparse.ArgumentParser(description="PubMed literature mining")
    parser.add_argument(
        "--test",
        help="Run only this single query by name (for testing)",
        default=None,
    )
    parser.add_argument(
        "--list",
        help="List all configured queries and exit",
        action="store_true",
    )
    args = parser.parse_args()

    cfg = load_config(CONFIG_PATH)

    # List mode
    if args.list:
        print(f"\nConfigured queries ({len(cfg['queries'])}):\n")
        for q in cfg["queries"]:
            print(f"  {q['name']:30s} — {q.get('description', '')}")
        return

    # Setup
    Entrez.email = cfg["email"]
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = LOG_DIR / f"literature_search_{timestamp}.log"
    logger = setup_logging(log_path)

    logger.info(f"Email: {cfg['email']}")
    logger.info(f"Year range: {cfg['year_start']} - {cfg['year_end']}")
    years = list(range(cfg["year_start"], cfg["year_end"] + 1))

    # Build all queries
    queries = OrderedDict()
    for q_def in cfg["queries"]:
        try:
            queries[q_def["name"]] = build_query(cfg, q_def)
        except Exception as e:
            logger.error(f"Failed to build query {q_def['name']}: {e}")
            sys.exit(1)

    # Filter to single test query if requested
    if args.test:
        if args.test not in queries:
            logger.error(f"Query '{args.test}' not found.")
            logger.info("Available: " + ", ".join(queries.keys()))
            sys.exit(1)
        queries = OrderedDict({args.test: queries[args.test]})
        logger.info(f"TEST MODE: only running '{args.test}'")

    logger.info(f"Total queries to run: {len(queries)}")

    # Save the actual query strings
    save_query_log(queries, OUTPUT_DIR)

    # Run all queries
    all_counts = {}
    for name, q in queries.items():
        logger.info(f"\n=== Running: {name} ===")
        logger.info(f"  Query: {q[:200]}{'...' if len(q) > 200 else ''}")
        counts = run_query_yearly(
            name, q, years, cfg["sleep_sec"], logger
        )
        all_counts[name] = counts
        save_yearly_csv(name, counts, OUTPUT_DIR)

    # Matrix (only if multiple queries)
    if len(all_counts) > 1:
        matrix_fp = save_matrix(all_counts, years, OUTPUT_DIR)
        logger.info(f"Matrix saved: {matrix_fp}")

    logger.info(f"\nDone. Results in: {OUTPUT_DIR}")
    logger.info(f"Log: {log_path}")


if __name__ == "__main__":
    main()
