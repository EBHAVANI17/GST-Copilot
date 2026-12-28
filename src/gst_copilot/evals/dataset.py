"""One answered golden question in the shape evaluation tools read (ADR 0058).

Every eval run writes `reports/eval-<time>.dataset.jsonl` next to its report. The
field names are Ragas' SingleTurnSample names, so the file loads straight into Ragas,
and the DeepEval and Promptfoo adapters map from the same records:

    user_input             the golden question
    retrieved_contexts     passage texts the model was shown, in rank order
    retrieved_context_ids  "DOC:SECTION" of each retrieved passage, in rank order
    response               the answer (empty when retrieval-only or the LLM failed)
    reference              the golden reference answer (may be empty)
    reference_context_ids  the (document, section) pairs that hold the answer

plus our own `id`, `type` (lookup, date, multihop, application, unanswerable) and
`refused`. The answers are produced once, by our pipeline; the tools only score them.
"""

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class EvalRecord:
    id: str
    type: str
    user_input: str
    response: str
    retrieved_contexts: list[str] = field(default_factory=list)
    retrieved_context_ids: list[str] = field(default_factory=list)
    reference: str = ""
    reference_context_ids: list[str] = field(default_factory=list)
    refused: bool = False

    @property
    def answerable(self) -> bool:
        return self.type != "unanswerable"

    @property
    def scorable(self) -> bool:
        """An answer an LLM metric can score: there is one, and it is not a refusal."""
        return self.answerable and bool(self.response) and not self.refused


def records_from_report(report: dict[str, Any]) -> list[EvalRecord]:
    """Records from one eval report (the JSON `python -m gst_copilot.evals` writes)."""
    return [
        EvalRecord(
            id=r["id"],
            type=r["type"],
            user_input=r["question"],
            response=r.get("answer") or "",
            retrieved_contexts=list(r.get("contexts", [])),
            retrieved_context_ids=list(r.get("retrieved_ids", [])),
            reference=r.get("reference", ""),
            reference_context_ids=list(r.get("reference_ids", [])),
            refused=bool(r.get("refused")),
        )
        for r in report["rows"]
    ]


def write_dataset(path: Path, records: list[EvalRecord]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(asdict(rec), ensure_ascii=False) + "\n")


def load_dataset(path: Path) -> list[EvalRecord]:
    known = set(EvalRecord.__dataclass_fields__)
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        data = json.loads(line)
        missing = {"id", "type", "user_input", "response"} - set(data)
        if missing:
            raise ValueError(f"{path}:{n}: missing {', '.join(sorted(missing))}")
        out.append(EvalRecord(**{k: v for k, v in data.items() if k in known}))
    return out


def summarise(scores: list[dict[str, float | None]]) -> dict[str, float | None]:
    """Mean of each metric over the rows that have it (None when no row does)."""
    names = sorted({k for s in scores for k in s})
    out: dict[str, float | None] = {}
    for name in names:
        vals = [s[name] for s in scores if s.get(name) is not None]
        out[name] = round(sum(v for v in vals if v is not None) / len(vals), 3) if vals else None
    return out
