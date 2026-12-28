"""Promptfoo support (ADR 0058): compare prompt versions on the golden set.

Two parts:

1. A test generator. Turns golden questions into Promptfoo tests with deterministic
   assertions, so the comparison needs no grader model:

       python -m gst_copilot.evals.promptfoo evals/golden.jsonl -o evals/promptfoo/tests.yaml

   - answerable: every expected keyword appears, a citation tag like
     [CGST-ACT-2017#16] appears, and the answer is not the refusal sentence;
   - unanswerable: the answer is the refusal sentence.

2. The provider Promptfoo calls (evals/promptfoo/provider.py imports `call_api`):
   it answers through the real pipeline (retrieval, reranking, the configured LLM)
   with the prompt version named in the provider's config.

Then: cd evals/promptfoo && npx promptfoo@latest eval && npx promptfoo@latest view
"""

import argparse
import asyncio
import json
import time
from datetime import date
from pathlib import Path
from typing import Any

from gst_copilot.evals.golden import GoldenItem, load_golden
from gst_copilot.rag.prompt import PROMPTS, REFUSAL

# A citation tag as the prompts ask for it: [DOC-ID#chunk].
CITATION_JS = r"/\[[A-Z0-9][A-Z0-9-]*#\d+\]/.test(output)"


def assertions(item: GoldenItem) -> list[dict[str, Any]]:
    if not item.answerable:
        return [{"type": "icontains", "value": REFUSAL, "metric": "correct_refusal"}]
    out: list[dict[str, Any]] = [
        {"type": "not-icontains", "value": REFUSAL, "metric": "answered"},
        {"type": "javascript", "value": CITATION_JS, "metric": "cites_the_law"},
    ]
    if item.expected_keywords:
        out.append({"type": "icontains-all", "value": item.expected_keywords, "metric": "keywords"})
    return out


def to_tests(items: list[GoldenItem]) -> list[dict[str, Any]]:
    tests = []
    for item in items:
        variables: dict[str, Any] = {"question": item.question, "id": item.id, "type": item.type}
        if item.as_of:
            variables["as_of"] = item.as_of.isoformat()
        if item.reference_answer:
            variables["reference"] = item.reference_answer
        tests.append(
            {
                "description": f"{item.id} ({item.type}): {item.question[:70]}",
                "vars": variables,
                "assert": assertions(item),
            }
        )
    return tests


# --- the provider -----------------------------------------------------------------


async def _answer(question: str, version: str, as_of: date | None) -> dict[str, Any]:
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from gst_copilot.config import get_settings
    from gst_copilot.embeddings import get_embedder
    from gst_copilot.rag.llm import get_llm
    from gst_copilot.rag.rerank import get_reranker
    from gst_copilot.rag.service import ask

    s = get_settings()
    llm = get_llm()
    if llm is None:
        return {"error": "No LLM configured: set LLM_BASE_URL and LLM_MODEL."}
    # A fresh engine per call: Promptfoo may call each time in a new event loop.
    engine = create_async_engine(s.database_url)
    try:
        t0 = time.perf_counter()
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            result = await ask(
                question,
                session,
                get_embedder(),
                llm,
                s.retrieval_top_k,
                get_reranker(),
                as_of=as_of,
                prompt_version=version,
            )
        elapsed = round((time.perf_counter() - t0) * 1000)
    finally:
        await engine.dispose()
    prompt_t, completion_t = result.prompt_tokens or 0, result.completion_tokens or 0
    return {
        "output": result.answer or "",
        "tokenUsage": {
            "prompt": prompt_t,
            "completion": completion_t,
            "total": prompt_t + completion_t,
        },
        "latencyMs": elapsed,
        "metadata": {
            "prompt_version": version,
            "refused": result.refused,
            "cited": list(result.cited),
            "retrieved": [c.ref for c in result.retrieved],
        },
    }


def call_api(prompt: str, options: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """Promptfoo's Python provider entry point. `prompt` is the rendered question."""
    config = options.get("config") or {}
    version = str(config.get("prompt_version") or "")
    if version and version not in PROMPTS:
        return {"error": f"Unknown prompt_version {version!r}. Known: {', '.join(PROMPTS)}"}
    raw = (context.get("vars") or {}).get("as_of")
    as_of = date.fromisoformat(raw) if raw else None
    try:
        return asyncio.run(_answer(prompt, version, as_of))
    except Exception as exc:  # noqa: BLE001 (Promptfoo shows the error on that row)
        return {"error": f"{type(exc).__name__}: {exc}"}


def main() -> None:
    p = argparse.ArgumentParser(description="Write Promptfoo tests from a golden set.")
    p.add_argument("golden", type=Path, nargs="+")
    p.add_argument("-o", "--out", type=Path, default=Path("evals/promptfoo/tests.yaml"))
    args = p.parse_args()
    items = [i for path in args.golden for i in load_golden(path)]
    header = (
        "# Generated by: python -m gst_copilot.evals.promptfoo "
        + " ".join(str(g) for g in args.golden)
        + "\n# Do not edit by hand; edit the golden set and regenerate.\n"
    )
    # JSON is valid YAML, and keeps the generator free of a YAML dependency.
    args.out.write_text(header + json.dumps(to_tests(items), indent=2) + "\n", encoding="utf-8")
    print(f"{len(items)} tests -> {args.out}")


if __name__ == "__main__":
    main()
