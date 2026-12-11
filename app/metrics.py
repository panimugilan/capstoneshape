"""Thread-safe in-process Prometheus text metrics collector."""

import threading


class MetricsRegistry:
    """Tracks HTTP requests, error totals, and latency sums for /metrics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._requests_total: dict[tuple[str, str, int], int] = {}
        self._duration_ms_sum: float = 0.0
        self._duration_count: int = 0

    def record_request(self, method: str, path: str, status_code: int, duration_ms: float) -> None:
        """Record a completed HTTP request."""
        key = (method.upper(), path, status_code)
        with self._lock:
            self._requests_total[key] = self._requests_total.get(key, 0) + 1
            self._duration_ms_sum += duration_ms
            self._duration_count += 1

    def render_prometheus(self, db_ready: bool) -> str:
        """Render metrics in Prometheus exposition text format."""
        lines = [
            "# HELP http_requests_total Total HTTP requests handled by method, path, and status.",
            "# TYPE http_requests_total counter",
        ]
        with self._lock:
            for (method, path, status), count in sorted(self._requests_total.items()):
                lines.append(
                    f'http_requests_total{{method="{method}",path="{path}",status="{status}"}} {count}'
                )
            duration_sum = self._duration_ms_sum
            duration_count = self._duration_count

        lines.extend(
            [
                "# HELP http_request_duration_ms_sum Total request handling duration in milliseconds.",
                "# TYPE http_request_duration_ms_sum counter",
                f"http_request_duration_ms_sum {duration_sum:.2f}",
                "# HELP http_request_duration_ms_count Total count of timed HTTP requests.",
                "# TYPE http_request_duration_ms_count counter",
                f"http_request_duration_ms_count {duration_count}",
                "# HELP db_connectivity_up Whether the database readiness check succeeds (1=up, 0=down).",
                "# TYPE db_connectivity_up gauge",
                f"db_connectivity_up {1 if db_ready else 0}",
            ]
        )
        return "\n".join(lines) + "\n"
