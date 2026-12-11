# 32. Claim-level grounding check on answers

Date: 2026-12-11
Status: Accepted

## Context

The citation check (rag/prompt.py, ADR 0025) knows only that a tag was shown to the model.
ADR 0025 pinned a gap with a test: a question can quote a real tag next to a false
claim, and if the model repeats both, the answer looks cited.

## Decision

`rag/grounding.py` checks each claim against the passages it cites, in code, with no
second model call:

1. The answer is split into claims (lines and sentences); tags after a sentence belong
   to it.
2. Every number in a claim (days, rates, amounts, rule numbers) must appear in a cited
   passage's text, title or section. Ingestion writes numbers as digits (ADR 0005).
3. The share of the claim's content words found in the cited passages must reach
   `GROUNDING_MIN_OVERLAP` (0.5) for "supported"; half of that is "weak".

`/ask` and the `done` event of `/ask/stream` return `grounding`: a score and one status
per claim (supported, weak, unsupported, uncited) with any numbers missing from the
source. The audit entry records the score. The UI shows a grounding badge with the
claims behind it.

## Consequences

- The ADR 0025 case (a real tag next to an invented rate) is now reported as
  unsupported; `tests/test_grounding.py` covers it.
- The check is lexical: it can't prove a paraphrase right and may mark a correct
  paraphrase "weak". It is built to catch the cheap, dangerous failures: an invented
  rate, day count or amount next to a real citation.
- Answers are not blocked or rewritten; the score is information for the reader and
  for evals. Using it as a gate is a change to measure with an eval run first.
