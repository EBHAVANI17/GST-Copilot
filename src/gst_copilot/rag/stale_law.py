"""Stale-Law Guardrail & Statutory Amendment Registry.

Detects when retrieved statutory chunks touch provisions with critical
subsequent statutory amendments (e.g., Section 16(4) Finance Act 2022 extension).
Only verified primary sources trigger warnings; unverified entries remain non-warning.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from gst_copilot.rag.retriever import RetrievedChunk

log = logging.getLogger("gst_copilot.rag.stale_law")

REGISTER_PATH = Path(__file__).parent / "amended_register.yaml"
MANIFEST_PATH = Path(__file__).resolve().parents[3] / "corpus" / "manifest.csv"


def get_corpus_as_of_by_doc() -> dict[str, str]:
    """Per-document corpus_as_of dates from verified_as_of in corpus/manifest.csv."""
    out: dict[str, str] = {}
    if MANIFEST_PATH.exists():
        try:
            import csv

            with open(MANIFEST_PATH, encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    doc = (row.get("doc_id") or "").strip()
                    as_of = (row.get("verified_as_of") or "").strip()
                    if doc and as_of:
                        out[doc] = as_of
        except Exception as e:
            log.warning("Could not read verified_as_of from %s: %s", MANIFEST_PATH, e)
    return out


def get_corpus_as_of_date() -> str:
    """Derive the corpus_as_of date from verified_as_of in corpus/manifest.csv (min)."""
    by_doc = get_corpus_as_of_by_doc()
    if by_doc:
        return min(by_doc.values())
    return "2021-08-31"


@dataclass(frozen=True)
class AmendmentEntry:
    doc_id: str
    section: str
    sub_clause: str
    title: str
    amended_by: str
    source_url: str
    status: str
    summary: str
    warning: str


@dataclass(frozen=True)
class StaleLawAudit:
    corpus_as_of: str
    has_amendments: bool
    matched_sections: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    warning_banner: str | None = None
    corpus_as_of_by_doc: dict[str, str] = field(default_factory=dict)
    rule_note: str | None = None


@lru_cache(maxsize=1)
def load_amended_register() -> tuple[str, list[AmendmentEntry]]:
    """Load and cache the statutory amended register."""
    if not REGISTER_PATH.exists():
        log.warning("Amended register not found at %s", REGISTER_PATH)
        return "2021-08-31", []

    with open(REGISTER_PATH, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

    corpus_as_of = get_corpus_as_of_date()
    entries: list[AmendmentEntry] = []
    for item in data.get("amendments", []):
        entries.append(
            AmendmentEntry(
                doc_id=item.get("doc_id", "").strip(),
                section=str(item.get("section", "")).strip().lower(),
                sub_clause=str(item.get("sub_clause", "")).strip().lower(),
                title=item.get("title", "").strip(),
                amended_by=item.get("amended_by", "").strip(),
                source_url=item.get("source_url", "").strip(),
                status=item.get("status", "unverified").strip().lower(),
                summary=item.get("summary", "").strip(),
                warning=item.get("warning", "").strip(),
            )
        )
    return corpus_as_of, entries


def check_stale_law(chunks: list[RetrievedChunk]) -> StaleLawAudit:
    """Audit a set of retrieved chunks against the statutory amended register.

    Only entries with status 'verified' trigger warnings.
    Entries marked 'unverified' do not trigger warnings.
    """
    corpus_as_of, register = load_amended_register()
    by_doc = get_corpus_as_of_by_doc()
    rule_note = "Rule text may be older than statute text; verify the latest notification."
    if not chunks or not register:
        return StaleLawAudit(
            corpus_as_of=corpus_as_of,
            has_amendments=False,
            corpus_as_of_by_doc=by_doc,
            rule_note=rule_note,
        )

    matched_sections: list[str] = []
    warnings: list[str] = []
    seen_warnings: set[str] = set()

    for chunk in chunks:
        c_doc = (chunk.doc_id or "").strip()
        c_sec = (chunk.section or "").strip().lower()
        c_text = (chunk.text or "").lower()

        for entry in register:
            if entry.doc_id == c_doc and entry.section == c_sec:
                # If a sub_clause is specified, ensure it is present in chunk text
                if entry.sub_clause and entry.sub_clause not in c_text:
                    continue

                sec_label = f"{entry.doc_id} s.{entry.section}{entry.sub_clause}"
                if sec_label not in matched_sections:
                    matched_sections.append(sec_label)

                # STRICT RULE: Only entries with status == 'verified' trigger warnings
                if entry.status == "verified":
                    if entry.warning and entry.warning not in seen_warnings:
                        warnings.append(entry.warning)
                        seen_warnings.add(entry.warning)
                else:
                    log.debug(
                        "Skipping warning for unverified amendment %s (source unverified)",
                        sec_label,
                    )

    has_amendments = len(warnings) > 0
    warning_banner = "\n\n".join(warnings) if warnings else None
    return StaleLawAudit(
        corpus_as_of=corpus_as_of,
        has_amendments=has_amendments,
        matched_sections=matched_sections,
        warnings=warnings,
        warning_banner=warning_banner,
        corpus_as_of_by_doc=by_doc,
        rule_note=rule_note,
    )
