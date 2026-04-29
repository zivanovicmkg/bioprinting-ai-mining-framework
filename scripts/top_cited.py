#!/usr/bin/env python3
"""
top_cited.py
============
For each query in config/search_terms.yaml:
  1. Fetch all PMIDs from PubMed
  2. Get DOI + metadata via PubMed efetch
  3. Get citation counts via OpenAlex (bulk, pipe-separated DOIs)
  4. Cross-check with Crossref (sanity)
  5. Compute citations-per-year
  6. Save top-20 per query (CSV) + combined Excel + master_unique.csv

Usage:
    python scripts/top_cited.py                       # all queries
    python scripts/top_cited.py --test bio_x_aim      # one query
    python scripts/top_cited.py --top 30              # top 30 instead of 20
    python scripts/top_cited.py --skip-crossref       # faster, no cross-check
"""

import argparse
import csv
import logging
import sys
import time
import warnings
from collections import OrderedDict, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Optional
from urllib.parse import quote

import pandas as pd
import requests
import yaml
from Bio import Entrez
from requests.adapters import HTTPAdapter
from tqdm import tqdm
from urllib3.util.retry import Retry

# Reuse logic from literature_search.py
sys.path.insert(0, str(Path(__file__).resolve().parent))
from literature_search import (
    build_query,
    load_config,
    setup_logging,
    CONFIG_PATH,
    LOG_DIR,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = PROJECT_ROOT / "data" / "top_cited"
CURRENT_YEAR = datetime.now().year

OPENALEX_BASE = "https://api.openalex.org/works"
CROSSREF_BASE = "https://api.crossref.org/works"

warnings.filterwarnings("ignore", category=UserWarning, module="ssl")


# ============================================================
# HTTP session with retry
# ============================================================
def session_with_retry(mailto: str) -> requests.Session:
    s = requests.Session()
    retries = Retry(
        total=6,
        backoff_factor=0.6,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET"]),
    )
    s.mount("https://", HTTPAdapter(max_retries=retries))
    s.headers.update({
        "User-Agent": f"BioprintAIMining/2.0 (mailto:{mailto})",
    })
    return s


# ============================================================
# PubMed: PMIDs + metadata + DOI
# ============================================================
def fetch_pmids(query: str, y0: int, y1: int, sleep_sec: float) -> list[str]:
    """Get all PMIDs across full year range."""
    term = f'({query}) AND ("{y0}"[Date - Publication] : "{y1}"[Date - Publication])'
    handle = Entrez.esearch(db="pubmed", term=term, retmax=100000)
    record = Entrez.read(handle)
    handle.close()
    time.sleep(sleep_sec)
    return record.get("IdList", [])


def fetch_pubmed_metadata(
    pmids: list[str], sleep_sec: float, logger: logging.Logger
) -> list[dict]:
    """Batch-fetch metadata + DOI for a list of PMIDs."""
    results = []
    BATCH = 200
    for i in tqdm(range(0, len(pmids), BATCH), desc="  PubMed metadata", leave=False):
        chunk = pmids[i:i + BATCH]
        if not chunk:
            continue
        try:
            h = Entrez.efetch(
                db="pubmed", id=",".join(chunk),
                rettype="medline", retmode="xml",
            )
            rec = Entrez.read(h)
            h.close()
        except Exception as e:
            logger.error(f"  PubMed efetch error on batch {i}: {e}")
            time.sleep(sleep_sec * 4)
            continue

        for art in rec.get("PubmedArticle", []):
            row = {
                "pmid": "", "title": "", "year": "",
                "journal": "", "doi": "",
            }
            try:
                row["pmid"] = str(art["MedlineCitation"]["PMID"])
            except Exception:
                pass
            try:
                row["title"] = str(art["MedlineCitation"]["Article"].get(
                    "ArticleTitle", ""
                ))
            except Exception:
                pass
            try:
                dp = art["MedlineCitation"]["Article"]["Journal"][
                    "JournalIssue"
                ]["PubDate"]
                row["year"] = dp.get("Year") or dp.get("MedlineDate", "")[:4]
            except Exception:
                pass
            try:
                row["journal"] = str(art["MedlineCitation"]["Article"][
                    "Journal"
                ]["Title"])
            except Exception:
                pass
            try:
                ids = art["PubmedData"]["ArticleIdList"]
                for aid in ids:
                    if aid.attributes.get("IdType") == "doi":
                        row["doi"] = str(aid).strip().lower()
                        break
            except Exception:
                pass
            results.append(row)
        time.sleep(sleep_sec)
    return results


# ============================================================
# OpenAlex: bulk citation counts via DOI filter (pipe-separated OR)
# ============================================================
def fetch_openalex_citations(
    dois: list[str],
    sess: requests.Session,
    mailto: str,
    sleep_sec: float,
    logger: logging.Logger,
) -> dict[str, dict]:
    """Return {doi: {citations, openalex_id, oa_url, is_oa, pmcid}}.

    Uses OpenAlex bulk filter with pipe (|) separator for OR queries.
    Per OpenAlex docs: 'filter=doi:X|Y|Z' returns up to 100 OR-matched works.
    Batch size kept at 50 for URL length safety (max URL = 4096 chars).
    """
    out = {}
    BATCH = 50
    failed_count = 0
    for i in tqdm(range(0, len(dois), BATCH), desc="  OpenAlex", leave=False):
        chunk = [d for d in dois[i:i + BATCH] if d]
        if not chunk:
            continue

        # PIPE separator for OR query (NOT comma — comma is for AND across filters)
        # Each DOI is URL-encoded to handle special chars
        pipe_dois = "|".join(quote(d, safe="") for d in chunk)
        url = (
            f"{OPENALEX_BASE}"
            f"?filter=doi:{pipe_dois}"
            f"&per-page=100"
            f"&mailto={quote(mailto)}"
        )

        try:
            r = sess.get(url, timeout=30)
            if r.status_code == 200:
                j = r.json()
                results = j.get("results", [])
                for item in results:
                    doi_full = (item.get("doi") or "")
                    # OpenAlex returns "https://doi.org/10.xxxx/yyyy"
                    # Normalize to bare DOI for matching with our keys
                    doi = doi_full.lower().replace(
                        "https://doi.org/", ""
                    ).strip()
                    oa = item.get("open_access", {}) or {}
                    out[doi] = {
                        "citations_oa": item.get("cited_by_count", 0),
                        "openalex_id": item.get("id", ""),
                        "oa_url": oa.get("oa_url", "") or "",
                        "is_oa": oa.get("is_oa", False),
                        "oa_status": oa.get("oa_status", ""),
                        "pmcid": (item.get("ids") or {}).get("pmcid", ""),
                    }
            else:
                failed_count += 1
                # Log first 200 chars of error response for debugging
                err_text = r.text[:200] if r.text else "(no body)"
                logger.warning(
                    f"  OpenAlex batch {i}: HTTP {r.status_code} — {err_text}"
                )
        except Exception as e:
            failed_count += 1
            logger.error(f"  OpenAlex batch {i} error: {e}")
        time.sleep(sleep_sec)

    if failed_count:
        logger.warning(
            f"  OpenAlex: {failed_count} batches failed, "
            f"{len(out)} records retrieved"
        )
    return out


# ============================================================
# Crossref: per-DOI citation count (used as sanity check)
# ============================================================
def fetch_crossref_citations(
    dois: list[str],
    sess: requests.Session,
    sleep_sec: float,
    logger: logging.Logger,
) -> dict[str, int]:
    """Return {doi: is-referenced-by-count}. Per-DOI requests, slower."""
    out = {}
    for d in tqdm(dois, desc="  Crossref", leave=False):
        if not d:
            continue
        url = f"{CROSSREF_BASE}/{quote(d, safe='/')}"
        try:
            r = sess.get(url, timeout=20)
            if r.status_code == 200:
                msg = r.json().get("message", {})
                out[d] = int(msg.get("is-referenced-by-count", 0))
            elif r.status_code == 404:
                out[d] = -1  # not in Crossref
            else:
                out[d] = -1
        except Exception:
            out[d] = -1
        time.sleep(sleep_sec * 0.5)  # Crossref is more permissive
    return out


# ============================================================
# Top-N pipeline per query
# ============================================================
def process_query(
    name: str,
    query: str,
    cfg: dict,
    sess: requests.Session,
    top_n: int,
    skip_crossref: bool,
    logger: logging.Logger,
) -> Optional[pd.DataFrame]:
    """Run full pipeline for one query, return DataFrame of top N."""
    y0 = cfg["year_start"]
    y1 = cfg["year_end"]
    sleep_sec = cfg["sleep_sec"]
    mailto = cfg["email"]

    logger.info(f"\n=== Query: {name} ===")

    pmids = fetch_pmids(query, y0, y1, sleep_sec)
    logger.info(f"  PMIDs: {len(pmids)}")
    if not pmids:
        logger.warning(f"  No PMIDs for {name}, skipping")
        return None

    arts = fetch_pubmed_metadata(pmids, sleep_sec, logger)
    logger.info(f"  Articles with metadata: {len(arts)}")
    if not arts:
        return None

    dois = sorted({a["doi"] for a in arts if a.get("doi")})
    logger.info(f"  Articles with DOI: {len(dois)}")

    oa_data = fetch_openalex_citations(dois, sess, mailto, sleep_sec, logger)
    logger.info(f"  OpenAlex hits: {len(oa_data)}")

    # Compose rows
    rows = []
    for a in arts:
        d = a.get("doi", "")
        oa = oa_data.get(d, {})
        try:
            year_int = int(a.get("year", "") or 0)
        except ValueError:
            year_int = 0
        cit_oa = oa.get("citations_oa", 0)
        cpy = (
            cit_oa / max(CURRENT_YEAR - year_int + 1, 1)
            if year_int >= 2000 else 0
        )
        rows.append({
            "pmid": a.get("pmid", ""),
            "doi": d,
            "title": a.get("title", ""),
            "year": a.get("year", ""),
            "journal": a.get("journal", ""),
            "citations_openalex": cit_oa,
            "citations_per_year": round(cpy, 2),
            "is_oa": oa.get("is_oa", False),
            "oa_url": oa.get("oa_url", ""),
            "pmcid": oa.get("pmcid", ""),
            "openalex_id": oa.get("openalex_id", ""),
        })

    df = pd.DataFrame(rows)
    df["citations_openalex"] = pd.to_numeric(
        df["citations_openalex"], errors="coerce"
    ).fillna(0).astype(int)

    # Crossref sanity check on top candidates only (cost-efficient)
    if not skip_crossref:
        top_candidates = df.nlargest(top_n * 2, "citations_openalex")
        cross_dois = top_candidates["doi"].dropna().tolist()
        cross_dois = [d for d in cross_dois if d]
        if cross_dois:
            cr_data = fetch_crossref_citations(
                cross_dois, sess, sleep_sec, logger
            )
            df["citations_crossref"] = df["doi"].map(cr_data).fillna(-1).astype(int)
            def discrepancy(row):
                oa = row["citations_openalex"]
                cr = row["citations_crossref"]
                if cr <= 0 or oa < 10:
                    return ""
                delta = abs(oa - cr) / max(oa, cr)
                return "FLAG" if delta > 0.30 else ""
            df["discrepancy_flag"] = df.apply(discrepancy, axis=1)
        else:
            df["citations_crossref"] = -1
            df["discrepancy_flag"] = ""
    else:
        df["citations_crossref"] = -1
        df["discrepancy_flag"] = ""

    # Sort & take top N (by OpenAlex citations, then year asc as tiebreak)
    df = df.sort_values(
        ["citations_openalex", "year"],
        ascending=[False, True],
    )
    top_alltime = df.head(top_n).copy()
    top_alltime.insert(0, "rank", range(1, len(top_alltime) + 1))

    fp_alltime = OUTPUT_DIR / f"top_{name}.csv"
    top_alltime.to_csv(fp_alltime, index=False, encoding="utf-8")
    logger.info(f"  Saved top-{top_n} alltime: {fp_alltime}")

    df_recent = df.sort_values(
        ["citations_per_year", "citations_openalex"],
        ascending=[False, False],
    )
    top_recent = df_recent.head(top_n).copy()
    top_recent.insert(0, "rank", range(1, len(top_recent) + 1))
    fp_recent = OUTPUT_DIR / f"top_{name}_recent_impact.csv"
    top_recent.to_csv(fp_recent, index=False, encoding="utf-8")
    logger.info(f"  Saved top-{top_n} recent_impact: {fp_recent}")

    return top_alltime


# ============================================================
# Master unique table
# ============================================================
def build_master_unique(
    per_query_dfs: dict[str, pd.DataFrame],
    outdir: Path,
    logger: logging.Logger,
) -> Path:
    appearances = defaultdict(list)
    rows_by_doi = {}

    for qname, df in per_query_dfs.items():
        if df is None or df.empty:
            continue
        for _, r in df.iterrows():
            d = r.get("doi", "") or f"NODOI_{r.get('pmid','')}"
            appearances[d].append(qname)
            if d not in rows_by_doi:
                rows_by_doi[d] = r.to_dict()

    master_rows = []
    for d, base in rows_by_doi.items():
        base = dict(base)
        base["appears_in"] = ";".join(appearances[d])
        base["appears_count"] = len(appearances[d])
        base.pop("rank", None)
        master_rows.append(base)

    master_df = pd.DataFrame(master_rows)
    if master_df.empty:
        logger.warning("Master table empty.")
        return None

    master_df = master_df.sort_values(
        ["appears_count", "citations_openalex"],
        ascending=[False, False],
    )
    master_df.insert(0, "rank", range(1, len(master_df) + 1))

    fp = outdir / "master_unique.csv"
    master_df.to_csv(fp, index=False, encoding="utf-8")
    logger.info(f"\nMaster unique saved: {fp}")
    logger.info(f"  Total unique papers: {len(master_df)}")
    multi = master_df[master_df["appears_count"] >= 2]
    logger.info(f"  Papers in 2+ queries: {len(multi)}")
    multi3 = master_df[master_df["appears_count"] >= 3]
    logger.info(f"  Papers in 3+ queries: {len(multi3)}")
    return fp


# ============================================================
# Combined Excel
# ============================================================
def save_combined_excel(
    per_query_dfs: dict[str, pd.DataFrame],
    outdir: Path,
    logger: logging.Logger,
) -> Path:
    fp = outdir / "top_cited_combined.xlsx"
    with pd.ExcelWriter(fp, engine="openpyxl") as writer:
        for name, df in per_query_dfs.items():
            if df is None or df.empty:
                continue
            sheet = name[:31]
            df.to_excel(writer, index=False, sheet_name=sheet)
    logger.info(f"Combined Excel: {fp}")
    return fp


# ============================================================
# Main
# ============================================================
def main():
    parser = argparse.ArgumentParser(description="Top-cited extractor")
    parser.add_argument("--test", default=None, help="Run single query")
    parser.add_argument("--top", type=int, default=20, help="Top N (default 20)")
    parser.add_argument(
        "--skip-crossref",
        action="store_true",
        help="Skip Crossref cross-check (faster)",
    )
    args = parser.parse_args()

    cfg = load_config(CONFIG_PATH)
    Entrez.email = cfg["email"]

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = LOG_DIR / f"top_cited_{timestamp}.log"
    logger = setup_logging(log_path)

    logger.info(f"Email: {cfg['email']}")
    logger.info(f"Year range: {cfg['year_start']}-{cfg['year_end']}")
    logger.info(f"Top N: {args.top}")
    logger.info(f"Crossref check: {not args.skip_crossref}")

    queries = OrderedDict()
    for q_def in cfg["queries"]:
        queries[q_def["name"]] = build_query(cfg, q_def)

    if args.test:
        if args.test not in queries:
            logger.error(f"Query '{args.test}' not found")
            logger.info("Available: " + ", ".join(queries.keys()))
            sys.exit(1)
        queries = OrderedDict({args.test: queries[args.test]})
        logger.info(f"TEST MODE: {args.test}")

    sess = session_with_retry(cfg["email"])

    per_query_dfs = {}
    for name, q in queries.items():
        df = process_query(
            name, q, cfg, sess, args.top,
            args.skip_crossref, logger,
        )
        per_query_dfs[name] = df

    if len(per_query_dfs) > 1:
        save_combined_excel(per_query_dfs, OUTPUT_DIR, logger)
        build_master_unique(per_query_dfs, OUTPUT_DIR, logger)

    logger.info(f"\nDone. Output dir: {OUTPUT_DIR}")
    logger.info(f"Log: {log_path}")


if __name__ == "__main__":
    main()
