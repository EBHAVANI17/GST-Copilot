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


def reset() -> None:
    with _lock:
        _requests.clear()
        _duration_buckets.clear()
        _duration_sum.clear()
        _duration_count.clear()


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
    return "\n".join(lines) + "\n"
