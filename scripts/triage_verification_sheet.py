"""Phase 2 Label Triage Helper.

Computes lexical_overlap, checks gold_chunk_found against eval DB (5434),
assigns suspicion levels (HIGH, MEDIUM, LOW), and sorts verification sheet
with HIGH suspicion rows first to facilitate targeted human triage.

DOES NOT modify eval/golden/ or set verified = True.
"""

from __future__ import annotations

import csv
import re
import sys
from pathlib import Path
from typing import Any

import psycopg

# Ensure project root is in python path
sys.path.insert(0, ".")

from eval.runners.run_retrieval_ablations import chunk_matches_source, normalize_gold_source

from gst_copilot.rag.retriever import RetrievedChunk

STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "can",
    "do",
    "does",
    "for",
    "how",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "the",
    "to",
    "under",
    "what",
    "which",
    "with",
    "any",
    "all",
    "shall",
    "may",
}


def get_content_tokens(text: str) -> set[str]:
    """Extract lowercased alphanumeric tokens excluding common stopwords."""
    words = re.findall(r"\b[a-zA-Z0-9_]+\b", text.lower())
    return {w for w in words if w not in STOPWORDS}


def run_triage() -> None:
    csv_path = Path("eval/reports/verification_sheet.csv")
    if not csv_path.exists():
        print(f"Error: {csv_path} does not exist", file=sys.stderr)
        sys.exit(1)

    # 1. Connect to eval DB (port 5434) and fetch all chunks with doc_id
    db_url = "postgresql://gst:gst@localhost:5434/gst_copilot"
    print(f"Connecting to eval DB at {db_url}...")
    with psycopg.connect(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT d.doc_id, c.section, c.chunk_index, c.text
                FROM chunks c
                JOIN statutory_documents d ON c.document_id = d.id;
            """)
            db_chunks = [
                RetrievedChunk(
                    doc_id=r[0],
                    section=r[1],
                    chunk_index=r[2],
                    text=r[3],
                    title="",
                    source_url="",
                    score=0.0,
                )
                for r in cur.fetchall()
            ]
    print(f"Loaded {len(db_chunks)} chunks from eval DB.")

    # 2. Read verification sheet
    with open(csv_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)

    print(f"Loaded {len(rows)} questions from {csv_path}.")

    # Add new fieldnames if not present
    new_cols = ["lexical_overlap", "gold_chunk_found", "suspicion"]
    out_fields = [f for f in fieldnames if f not in new_cols] + new_cols

    processed_rows: list[dict[str, Any]] = []
    high_count = 0
    med_count = 0
    low_count = 0

    print("\n--- Computing Label Triage Metrics ---")
    for r in rows:
        r["id"]
        question = r["question"]
        gold_sources_raw = r.get("gold_sources", "")
        excerpt = r.get("gold_chunk_excerpt", "")

        golds = [s.strip() for s in gold_sources_raw.replace(";", "|").split("|") if s.strip()]
        norm_golds = [normalize_gold_source(g) for g in golds]

        # Check presence of each gold source in database
        matching_chunks: list[RetrievedChunk] = []
        all_found = True
        for ng in norm_golds:
            matches = [c for c in db_chunks if chunk_matches_source(c, ng, mode="section")]
            if not matches:
                all_found = False
            matching_chunks.extend(matches)

        gold_chunk_found = all_found and len(matching_chunks) > 0

        # Compute lexical overlap ratio against the specific gold chunk text (excerpt)
        gold_chunk_text = excerpt.strip()
        if not gold_chunk_text and matching_chunks:
            gold_chunk_text = matching_chunks[0].text

        q_tokens = get_content_tokens(question)
        c_tokens = get_content_tokens(gold_chunk_text)

        inter = q_tokens & c_tokens
        overlap_ratio = round(len(inter) / len(q_tokens), 4) if q_tokens else 0.0

        # Suspicion determination:
        # HIGH if gold_chunk_found == False or lexical_overlap < 0.3
        # MEDIUM if lexical_overlap < 0.5
        # LOW otherwise
        if not gold_chunk_found or overlap_ratio < 0.3:
            suspicion = "HIGH"
            high_count += 1
        elif overlap_ratio < 0.5:
            suspicion = "MEDIUM"
            med_count += 1
        else:
            suspicion = "LOW"
            low_count += 1

        row_dict = dict(r)
        row_dict["lexical_overlap"] = f"{overlap_ratio:.4f}"
        row_dict["gold_chunk_found"] = str(gold_chunk_found)
        row_dict["suspicion"] = suspicion
        processed_rows.append(row_dict)

    # Sort rows: HIGH suspicion first, then MEDIUM, then LOW. Tie-break on lexical_overlap ascending
    rank_map = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    processed_rows.sort(
        key=lambda x: (rank_map[x["suspicion"]], float(x["lexical_overlap"]), x["id"])
    )

    # Write back to verification_sheet.csv
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=out_fields)
        writer.writeheader()
        writer.writerows(processed_rows)

    print(f"\nSuccessfully wrote {len(processed_rows)} sorted rows to {csv_path}")
    print(
        f"Summary: Total={len(processed_rows)} | HIGH={high_count} | "
        f"MEDIUM={med_count} | LOW={low_count}"
    )

    print("\n=== TOP HIGH SUSPICION QUESTIONS FOR HUMAN TRIAGE ===")
    for r in processed_rows:
        if r["suspicion"] == "HIGH":
            print(
                f"[{r['suspicion']}] {r['id']} "
                f"(overlap={r['lexical_overlap']}, found={r['gold_chunk_found']})"
            )
            print(f"  Q: {r['question']}")
            print(f"  Gold: {r['gold_sources']}")


if __name__ == "__main__":
    run_triage()
