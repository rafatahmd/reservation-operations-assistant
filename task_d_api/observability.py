"""Structured request logs and simple latency numbers."""
import json
import logging
import threading
from collections import defaultdict, deque
from datetime import datetime, timezone

log = logging.getLogger("task_d_api.request")


class Metrics:
    """The last 1,000 requests per route, in memory. Resets on restart, one set per process."""

    def __init__(self):
        self._lock = threading.Lock()
        self._times: dict[str, deque] = defaultdict(lambda: deque(maxlen=1000))
        self._errors: dict[str, int] = defaultdict(int)

    def record(self, route: str, status: int, ms: float) -> None:
        with self._lock:
            self._times[route].append(ms)
            self._errors[route] += status >= 500

    def summary(self) -> dict[str, dict]:
        with self._lock:
            snapshot = {route: sorted(times) for route, times in self._times.items()}
            errors = dict(self._errors)

        def at(values, share):
            return round(values[min(int(len(values) * share), len(values) - 1)], 1)
        return {route: {"requests": len(v), "server_errors": errors[route], "p50_ms": at(v, 0.5),
                        "p95_ms": at(v, 0.95)} for route, v in sorted(snapshot.items())}


def log_request(**fields) -> None:
    """One JSON line per request. Never includes bodies, tokens or full URLs."""
    log.info(json.dumps({"at": datetime.now(timezone.utc).isoformat(), "event": "request", **fields}))
