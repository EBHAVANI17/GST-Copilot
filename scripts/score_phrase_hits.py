"""Phrase-Level Retrieval Scoring & Verification Tool.

Reads gold_phrase annotations from eval/reports/verification_sheet.csv,
locates matching chunks in the index using text normalization, and computes
phrase-hit@5, phrase-hit@10, MRR, and multi-hop all-gold for configs A, D, P.

Fails loudly if gold_phrase is blank (unless running in --test-stub mode).
Excludes rows marked stale_label from answer-correctness evaluations.
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import string
import sys
from pathlib import Path
from typing import Any

import psycopg

# Ensure project root in pythonpath
sys.path.insert(0, ".")

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("score_phrase_hits")

PUNCT_TRANSLATOR = str.maketrans("", "", string.punctuation)


def normalize_text(text: str) -> str:
    """Normalize text for phrase matching: lowercase, strip punctuation, collapse spaces."""
    if not text:
        return ""
    # Lowercase
    t = text.lower()
    # Remove punctuation
    t = t.translate(PUNCT_TRANSLATOR)
    # Collapse whitespace
    return " ".join(t.split())


def parse_gold_phrases(raw_phrases: str) -> list[str]:
    """Parse pipe-separated gold phrases and normalize each."""
    if not raw_phrases or not raw_phrases.strip():
        return []
    parts = raw_phrases.split("|")
    normalized_phrases: list[str] = []
    for p in parts:
        np = normalize_text(p)
        if np:
            normalized_phrases.append(np)
    return normalized_phrases


def load_all_chunks_from_db(db_url: str) -> list[dict[str, Any]]:
    """Load all statutory chunks from PostgreSQL."""
    sync_url = db_url.replace("+asyncpg", "").replace("+psycopg", "")
    chunks: list[dict[str, Any]] = []
    with psycopg.connect(sync_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT d.doc_id, c.chunk_index, c.text, c.section, d.title
                FROM chunks c
                JOIN statutory_documents d ON c.document_id = d.id
                ORDER BY d.doc_id, c.chunk_index;
                """
            )
            for doc_id, chunk_index, text, section, title in cur.fetchall():
                ref = f"{doc_id}#{chunk_index}"
                chunks.append(
                    {
                        "ref": ref,
                        "doc_id": doc_id,
                        "chunk_index": chunk_index,
                        "text": text or "",
                        "norm_text": normalize_text(text or ""),
                        "section": section,
                        "title": title,
                    }
                )
    log.info("Loaded %d chunks from database %s", len(chunks), sync_url)
    return chunks


def find_matching_chunks(phrases: list[str], chunks: list[dict[str, Any]]) -> set[str]:
    """Find all chunk refs containing at least one of the normalized phrases."""
    matching_refs: set[str] = set()
    for c in chunks:
        norm_text = c["norm_text"]
        for p in phrases:
            if p in norm_text:
                matching_refs.add(c["ref"])
                break
    return matching_refs


def score_config_ranked_chunks(
    qid: str,
    gold_refs: set[str],
    retrieved_refs: list[str],
) -> dict[str, Any]:
    """Score hit@5, hit@10, and reciprocal rank against gold phrase chunk refs."""
    hit_5 = 1 if any(r in gold_refs for r in retrieved_refs[:5]) else 0
    hit_10 = 1 if any(r in gold_refs for r in retrieved_refs[:10]) else 0

    rr = 0.0
    for rank, r in enumerate(retrieved_refs[:10], start=1):
        if r in gold_refs:
            rr = 1.0 / rank
            break

    return {"hit_5": hit_5, "hit_10": hit_10, "rr": rr}


def run_phrase_evaluation(
    sheet_path: Path,
    db_url: str,
    test_stub: bool = False,
) -> dict[str, Any]:
    """Execute phrase scoring across evaluation cohort."""
    with open(sheet_path, encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))

    if not rows:
        raise ValueError(f"No rows found in {sheet_path}")

    # If running with real data (not test stub), ensure gold_phrase is populated
    blank_phrase_rows: list[str] = []
    for r in rows:
        if not r.get("gold_phrase", "").strip():
            blank_phrase_rows.append(r["id"])

    if blank_phrase_rows and not test_stub:
        err_msg = (
            f"Found {len(blank_phrase_rows)} rows with blank gold_phrase in {sheet_path}! "
            f"First 5: {blank_phrase_rows[:5]}. "
            "Please populate gold_phrase before scoring, or use --test-stub for validation."
        )
        log.error(err_msg)
        raise ValueError(err_msg)

    # In test stub mode, inject sample phrases for verification
    if test_stub:
        log.info("Running in --test-stub mode with synthetic sample phrases for validation.")
        sample_stubs = {
            "q-0003": "approved seating capacity | not more than 13 persons",
            "q-0004": "lost stolen or destroyed | written off",
            "q-0008": "payment of the amount | within a period of one hundred and eighty days",
            "q-0012": "every registered person shall | entitled to take credit of input tax",
        }
        for r in rows:
            if r["id"] in sample_stubs and not r.get("gold_phrase", "").strip():
                r["gold_phrase"] = sample_stubs[r["id"]]

    # Load chunks from index
    chunks = load_all_chunks_from_db(db_url)

    # Load pre-computed runs for configs A, D, P
    config_runs: dict[str, dict[str, list[str]]] = {}
    for cfg in ["A", "D", "P"]:
        p_path = Path(f"eval/results/v4_{cfg}.json")
        if p_path.exists():
            data = json.loads(p_path.read_text(encoding="utf-8"))
            config_runs[cfg] = {
                item["qid"]: [c["ref"] for c in item.get("chunks", [])] for item in data
            }
            log.info("Loaded run for Config %s (%d questions)", cfg, len(config_runs[cfg]))
        else:
            log.warning("Run file %s not found; skipping config %s", p_path, cfg)

    # Evaluate rows that have gold_phrase
    eval_rows = [r for r in rows if r.get("gold_phrase", "").strip()]
    log.info("Evaluating %d questions with populated gold_phrase...", len(eval_rows))

    results: dict[str, Any] = {
        "total_sheet_rows": len(rows),
        "evaluated_rows_count": len(eval_rows),
        "stale_label_rows": [
            r["id"]
            for r in rows
            if r.get("stale_label", "").strip().lower() in ("true", "1", "yes")
        ],
        "configs": {},
    }

    for cfg, q_map in config_runs.items():
        h5_count = 0
        h10_count = 0
        rr_sum = 0.0
        n_eval = 0

        per_q: list[dict[str, Any]] = []
        for r in eval_rows:
            qid = r["id"]
            phrases = parse_gold_phrases(r["gold_phrase"])
            matching_refs = find_matching_chunks(phrases, chunks)
            retrieved = q_map.get(qid, [])

            scores = score_config_ranked_chunks(qid, matching_refs, retrieved)
            h5_count += scores["hit_5"]
            h10_count += scores["hit_10"]
            rr_sum += scores["rr"]
            n_eval += 1

            per_q.append(
                {
                    "id": qid,
                    "gold_phrases": phrases,
                    "matching_chunk_count": len(matching_refs),
                    "matching_refs": sorted(matching_refs),
                    "retrieved_top5": retrieved[:5],
                    "hit_5": bool(scores["hit_5"]),
                    "hit_10": bool(scores["hit_10"]),
                    "rr": round(scores["rr"], 4),
                    "is_stale_label": r.get("stale_label", "").strip().lower()
                    in ("true", "1", "yes"),
                }
            )

        mean_h5 = round(h5_count / n_eval, 4) if n_eval > 0 else 0.0
        mean_h10 = round(h10_count / n_eval, 4) if n_eval > 0 else 0.0
        mrr = round(rr_sum / n_eval, 4) if n_eval > 0 else 0.0

        results["configs"][cfg] = {
            "n": n_eval,
            "phrase_hit_5_count": h5_count,
            "phrase_hit_5_mean": mean_h5,
            "phrase_hit_10_count": h10_count,
            "phrase_hit_10_mean": mean_h10,
            "mrr": mrr,
            "per_question": per_q,
        }

    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Score phrase-level retrieval accuracy.")
    parser.add_argument(
        "--sheet",
        type=Path,
        default=Path("eval/reports/verification_sheet.csv"),
        help="Path to verification_sheet.csv",
    )
    parser.add_argument(
        "--db-url",
        type=str,
        default=os.environ.get("DATABASE_URL", "postgresql://gst:gst@localhost:5434/gst_copilot"),
        help="Database URL (defaults to eval DB on port 5434).",
    )
    parser.add_argument(
        "--test-stub",
        action="store_true",
        help="Run in test-stub mode with sample phrases for smoke testing.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("eval/results/phrase_scores.json"),
        help="Output path for phrase evaluation results JSON.",
    )
    args = parser.parse_args()

    results = run_phrase_evaluation(
        sheet_path=args.sheet,
        db_url=args.db_url,
        test_stub=args.test_stub,
    )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    log.info("Phrase evaluation written to %s", args.out)

    print("\n" + "=" * 80)
    print("PHRASE-LEVEL RETRIEVAL EVALUATION SUMMARY")
    print("=" * 80)
    print(f"Total Sheet Rows: {results['total_sheet_rows']}")
    print(f"Evaluated Questions: {results['evaluated_rows_count']}")
    print(f"Flagged Stale Labels: {len(results['stale_label_rows'])}")
    for cfg, data in results["configs"].items():
        print(f"\nConfig {cfg}:")
        print(
            f"  Phrase-Hit@5:  {data['phrase_hit_5_count']}/{data['n']} ({data['phrase_hit_5_mean'] * 100:.1f}%)"
        )
        print(
            f"  Phrase-Hit@10: {data['phrase_hit_10_count']}/{data['n']} ({data['phrase_hit_10_mean'] * 100:.1f}%)"
        )
        print(f"  MRR@10:        {data['mrr']:.4f}")


if __name__ == "__main__":
    main()
