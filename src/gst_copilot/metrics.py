"""Prometheus metrics at GET /metrics, in the text exposition format (M12, ADR 0036).

Standard library only. Requests are labelled by route template (e.g. /clients/{client_id}),
never the raw path, so the number of series stays small. Counts are per API process;
Prometheus sums them across processes.
"""

import threading
import time
from collections import defaultdict

from gst_copilot import __version__

BUCKETS = (0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0)
_started = time.time()
_lock = threading.Lock()
_requests: dict[tuple[str, str, str], int] = defaultdict(int)
_duration_buckets: dict[str, list[int]] = defaultdict(lambda: [0] * len(BUCKETS))
_duration_sum: dict[str, float] = defaultdict(float)
_duration_count: dict[str, int] = defaultdict(int)


def observe(method: str, route: str, status: int, seconds: float) -> None:
    with _lock:
        _requests[(method, route, str(status))] += 1
        buckets = _duration_buckets[route]
        for i, bound in enumerate(BUCKETS):
            if seconds <= bound:
                buckets[i] += 1
        _duration_sum[route] += seconds
        _duration_count[route] += 1


# Answer quality (ADR 0063). Small, fixed label sets: mode, outcome, stage, vote.
_answers: dict[tuple[str, str], int] = defaultdict(int)  # (mode, outcome)
_invalid_citations = 0
_tokens: dict[str, int] = defaultdict(int)  # prompt | completion
_feedback: dict[str, int] = defaultdict(int)  # up | down
_stage_buckets: dict[str, list[int]] = defaultdict(lambda: [0] * len(BUCKETS))
_stage_sum: dict[str, float] = defaultdict(float)
_stage_count: dict[str, int] = defaultdict(int)
STAGES = ("embed", "retrieve", "rerank", "expand", "first_token", "generate")


def answer_outcome(refused: bool, partial: bool, truncated: bool) -> str:
    if refused:
        return "refused"
    if truncated:
        return "truncated"
    return "partial" if partial else "answered"


def observe_answer(
    mode: str,
    outcome: str,
    invalid_citations: int = 0,
    timings_ms: dict[str, float] | None = None,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
) -> None:
    """One finished (or failed: outcome="error") answer."""
    global _invalid_citations
    with _lock:
        _answers[(mode[:20], outcome)] += 1
        _invalid_citations += invalid_citations
        _tokens["prompt"] += prompt_tokens or 0
        _tokens["completion"] += completion_tokens or 0
        for stage, ms in (timings_ms or {}).items():
            if stage not in STAGES:
                continue
            sec = ms / 1000
            buckets = _stage_buckets[stage]
            for i, bound in enumerate(BUCKETS):
                if sec <= bound:
                    buckets[i] += 1
            _stage_sum[stage] += sec
            _stage_count[stage] += 1


def observe_feedback(rating: int) -> None:
    with _lock:
        _feedback["up" if rating > 0 else "down"] += 1


def reset() -> None:
    global _invalid_citations
    with _lock:
        _requests.clear()
        _duration_buckets.clear()
        _duration_sum.clear()
        _duration_count.clear()
        _answers.clear()
        _tokens.clear()
        _feedback.clear()
        _stage_buckets.clear()
        _stage_sum.clear()
        _stage_count.clear()
        _invalid_citations = 0


def _histogram(
    lines: list[str],
    name: str,
    label: str,
    buckets: dict[str, list[int]],
    sums: dict[str, float],
    counts: dict[str, int],
) -> None:
    for key in sorted(counts):
        v = _esc(key)
        for bound, n in zip(BUCKETS, buckets[key], strict=True):
            lines.append(f'{name}_bucket{{{label}="{v}",le="{bound}"}} {n}')
        lines.append(f'{name}_bucket{{{label}="{v}",le="+Inf"}} {counts[key]}')
        lines.append(f'{name}_sum{{{label}="{v}"}} {sums[key]:.6f}')
        lines.append(f'{name}_count{{{label}="{v}"}} {counts[key]}')


def _esc(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def render() -> str:
    lines = [
        "# HELP gst_build_info Version of the running app.",
        "# TYPE gst_build_info gauge",
        f'gst_build_info{{version="{_esc(__version__)}"}} 1',
        "# HELP process_start_time_seconds Start time of the process since unix epoch.",
        "# TYPE process_start_time_seconds gauge",
        f"process_start_time_seconds {_started:.3f}",
        "# HELP http_requests_total HTTP requests by method, route and status.",
        "# TYPE http_requests_total counter",
    ]
    with _lock:
        for (method, route, status), n in sorted(_requests.items()):
            lines.append(
                f'http_requests_total{{method="{_esc(method)}",route="{_esc(route)}",'
                f'status="{status}"}} {n}'
            )
        lines += [
            "# HELP http_request_duration_seconds Time to answer, by route.",
            "# TYPE http_request_duration_seconds histogram",
        ]
        for route in sorted(_duration_count):
            r = _esc(route)
            for bound, n in zip(BUCKETS, _duration_buckets[route], strict=True):
                lines.append(
                    f'http_request_duration_seconds_bucket{{route="{r}",le="{bound}"}} {n}'
                )
            count = _duration_count[route]
            lines.append(f'http_request_duration_seconds_bucket{{route="{r}",le="+Inf"}} {count}')
            lines.append(
                f'http_request_duration_seconds_sum{{route="{r}"}} {_duration_sum[route]:.6f}'
            )
            lines.append(f'http_request_duration_seconds_count{{route="{r}"}} {count}')
        lines += [
            "# HELP gst_answers_total Answers by mode and outcome "
            "(answered, partial, truncated, refused, error).",
            "# TYPE gst_answers_total counter",
        ]
        for (mode, outcome), n in sorted(_answers.items()):
            lines.append(f'gst_answers_total{{mode="{_esc(mode)}",outcome="{outcome}"}} {n}')
        lines += [
            "# HELP gst_answer_invalid_citations_total Citations to passages the model was "
            "not given (removed before the user saw them).",
            "# TYPE gst_answer_invalid_citations_total counter",
            f"gst_answer_invalid_citations_total {_invalid_citations}",
            "# HELP gst_llm_tokens_total Language model tokens, prompt and completion.",
            "# TYPE gst_llm_tokens_total counter",
        ]
        for kind in ("prompt", "completion"):
            lines.append(f'gst_llm_tokens_total{{kind="{kind}"}} {_tokens[kind]}')
        lines += [
            "# HELP gst_feedback_total Helpful (up) and not helpful (down) votes on answers.",
            "# TYPE gst_feedback_total counter",
        ]
        for vote in ("up", "down"):
            lines.append(f'gst_feedback_total{{vote="{vote}"}} {_feedback[vote]}')
        lines += [
            "# HELP gst_answer_stage_seconds Time in each answer stage.",
            "# TYPE gst_answer_stage_seconds histogram",
        ]
        _histogram(
            lines, "gst_answer_stage_seconds", "stage", _stage_buckets, _stage_sum, _stage_count
        )
    return "\n".join(lines) + "\n"
