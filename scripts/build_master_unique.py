#!/usr/bin/env python3
"""
build_master_unique.py
======================
Aggregate all per-query top_*.csv files into a single deduplicated master.
Reads existing CSVs in data/top_cited/ — does not re-run any queries.

Output:
  data/top_cited/master_unique.csv
  data/top_cited/top_cited_combined.xlsx (all sheets)
"""

import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data" / "top_cited"


def main():
    # Collect all top_<name>.csv (excluding *_recent_impact.csv)
    csvs = sorted(DATA_DIR.glob("top_*.csv"))
    csvs = [c for c in csvs if not c.stem.endswith("_recent_impact")]

    if not csvs:
        print("No top_*.csv files found.")
        sys.exit(1)

    print(f"Found {len(csvs)} per-query CSV files.")

    appearances = defaultdict(list)
    rows_by_doi = {}
    per_query_dfs = {}

    for fp in csvs:
        # Extract query name from filename: top_<name>.csv -> <name>
        qname = fp.stem.replace("top_", "", 1)
        try:
            df = pd.read_csv(fp)
        except Exception as e:
            print(f"  Skipping {fp.name}: {e}")
            continue
        if df.empty:
            continue
        per_query_dfs[qname] = df

        for _, r in df.iterrows():
            d = r.get("doi", "") or f"NODOI_{r.get('pmid','')}"
            appearances[d].append(qname)
            if d not in rows_by_doi:
                rows_by_doi[d] = r.to_dict()

    if not rows_by_doi:
        print("No data to aggregate.")
        sys.exit(1)

    # Build master
    master_rows = []
    for d, base in rows_by_doi.items():
        base = dict(base)
        base["appears_in"] = ";".join(sorted(set(appearances[d])))
        base["appears_count"] = len(set(appearances[d]))
        base.pop("rank", None)
        master_rows.append(base)

    master = pd.DataFrame(master_rows)
    master["citations_openalex"] = pd.to_numeric(
        master["citations_openalex"], errors="coerce"
    ).fillna(0).astype(int)

    master = master.sort_values(
        ["appears_count", "citations_openalex"],
        ascending=[False, False],
    )
    master.insert(0, "rank", range(1, len(master) + 1))

    fp_master = DATA_DIR / "master_unique.csv"
    master.to_csv(fp_master, index=False, encoding="utf-8")
    print(f"\nMaster saved: {fp_master}")
    print(f"  Total unique papers: {len(master)}")
    print(f"  In 2+ queries: {(master['appears_count'] >= 2).sum()}")
    print(f"  In 3+ queries: {(master['appears_count'] >= 3).sum()}")
    print(f"  In 4+ queries: {(master['appears_count'] >= 4).sum()}")

    # Combined Excel
    fp_xlsx = DATA_DIR / "top_cited_combined.xlsx"
    with pd.ExcelWriter(fp_xlsx, engine="openpyxl") as writer:
        # First sheet: master
        master.to_excel(writer, index=False, sheet_name="master_unique")
        # Then per-query
        for qname, df in per_query_dfs.items():
            sheet = qname[:31]
            df.to_excel(writer, index=False, sheet_name=sheet)
    print(f"Combined Excel: {fp_xlsx}")


if __name__ == "__main__":
    main()
