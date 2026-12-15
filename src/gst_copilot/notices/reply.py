"""A first draft of the reply to a notice: structure, references and checklist filled in
from the notice's facts, with the cited law quoted from the indexed corpus.

The draft never argues the merits: those paragraphs are left as [bracketed] prompts for
the professional. It is a starting point that saves the typing, not advice.
"""

import re
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from gst_copilot.db.models import Chunk, Document
from gst_copilot.notices.forms import GENERAL_CHECKLIST, form_info

MAX_QUOTE = 700


@dataclass
class LawExtract:
    ref: str  # "Section 61" or "Rule 99"
    title: str  # the document it came from
    text: str
    source_url: str


async def law_extracts(
    session: AsyncSession, sections: list[str], rules: list[str], as_of: date | None = None
) -> list[LawExtract]:
    """The indexed text of each cited section (from the Act) and rule (from the Rules).
    Sections the corpus does not hold are simply left out."""
    wanted = [("act", s, "Section") for s in sections] + [("rule", r, "Rule") for r in rules]
    out: list[LawExtract] = []
    seen: set[tuple[str, str]] = set()
    for doc_type, ref, label in wanted:
        base = re.match(r"\d+[A-Z]?", ref)
        if not base or (doc_type, base.group(0)) in seen:
            continue
        seen.add((doc_type, base.group(0)))
        stmt = (
            select(Chunk.text, Document.title, Document.source_url)
            .join(Document, Document.id == Chunk.document_id)
            .where(Document.doc_type == doc_type, Chunk.section == base.group(0))
            .order_by(Chunk.chunk_index)
            .limit(1)
        )
        if as_of is not None:
            stmt = stmt.where(
                Document.effective_from.is_(None) | (Document.effective_from <= as_of)
            )
        try:
            async with session.begin_nested():
                row = (await session.execute(stmt)).first()
        except DBAPIError:  # no law index on this database
            return out
        if row is not None:
            text = " ".join(row.text.split())
            if len(text) > MAX_QUOTE:
                text = text[:MAX_QUOTE].rsplit(" ", 1)[0] + " ..."
            out.append(LawExtract(f"{label} {base.group(0)}", row.title, text, row.source_url))
    return out


def _fmt(d: date | None) -> str:
    return d.strftime("%d-%m-%Y") if d else "[date]"


def draft_reply(
    *,
    form: str | None,
    reference_no: str | None,
    din: str | None,
    issued_on: date | None,
    period: str | None,
    sections: list[str],
    rules: list[str],
    client_name: str,
    client_gstin: str,
    firm_name: str,
    summary: str | None,
    law: list[LawExtract],
) -> str:
    info = form_info(form)
    title = info.title if info else "Notice"
    reply_form = info.reply_form if info else None
    provisions = ", ".join([f"section {s}" for s in sections] + [f"rule {r}" for r in rules])
    lines = [
        "To,",
        "The Proper Officer,",
        "[Office / Range / Division]",
        "",
        f"From: {client_name} (GSTIN {client_gstin})",
        f"Through: {firm_name}, authorised representative",
        "",
        f"Date: {_fmt(date.today())}",
        "",
        f"Subject: Reply to {('FORM GST ' + form) if form else 'the notice'}"
        f"{' (' + title.lower() + ')' if info else ''}"
        f" for {period or '[tax period]'}"
        + (f", to be filed in FORM GST {reply_form}" if reply_form else ""),
        "",
        "Reference:",
        f"  Notice / reference number: {reference_no or '[reference]'}",
        f"  DIN: {din or '[DIN]'}",
        f"  Dated: {_fmt(issued_on)}",
    ]
    if provisions:
        lines.append(f"  Provisions cited in the notice: {provisions}")
    lines += [
        "",
        "Respected Sir / Madam,",
        "",
        "1. With reference to the above notice, we submit the following on behalf of the "
        "registered person, within the time allowed.",
        "",
        "2. Background",
        f"   {summary.strip() if summary else '[Brief facts of the business and of the notice.]'}",
        "",
        "3. Point-wise submissions",
        "   3.1 [Discrepancy / allegation 1, as stated in the notice]",
        "       Our submission: [explanation, figures and the documents that support it]",
        "   3.2 [Discrepancy / allegation 2]",
        "       Our submission: [...]",
        "",
    ]
    if law:
        lines.append("4. Legal provisions")
        for i, x in enumerate(law, 1):
            lines.append(f"   4.{i} {x.ref} ({x.title}):")
            lines.append(f'       "{x.text}"')
            lines.append("       [How this provision supports the submission.]")
        lines.append("")
        n = 5
    else:
        n = 4
    lines += [
        f"{n}. Documents enclosed",
    ]
    checklist = list(info.checklist if info else ()) + list(GENERAL_CHECKLIST)
    lines += [f"   ({chr(97 + i)}) {item}" for i, item in enumerate(checklist)]
    lines += [
        "",
        f"{n + 1}. Prayer",
        "   In view of the above, we request that the notice be dropped / the proceedings be "
        "closed [or: that the amount accepted, paid through FORM GST DRC-03, be taken on "
        "record]. We request an opportunity of personal hearing before any adverse order is "
        "passed.",
        "",
        "Yours faithfully,",
        "",
        "[Name, designation]",
        f"For {client_name}",
        "",
        "---",
        "Draft prepared by GST Copilot from the notice's details. Not legal advice: "
        "complete the bracketed parts and check every statement before filing.",
    ]
    return "\n".join(lines)
