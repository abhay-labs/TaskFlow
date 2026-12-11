from collections import defaultdict
import threading


class FoundationMetrics:
    """Thread-safe aggregate Prometheus metrics registry (zero PII/tokens/issue content)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._request_counts: dict[tuple[str, str, str], int] = defaultdict(int)
        self._latency_sums: dict[tuple[str, str], float] = defaultdict(float)

    @staticmethod
    def _sanitize_route(path: str) -> str:
        if path.startswith("/health"):
            return "/health"
        if path == "/metrics":
            return "/metrics"
        if path.startswith("/api/v1/foundation"):
            return "/api/v1/foundation"
        if path.startswith("/api/v1/"):
            parts = path.split("/")
            return "/".join(parts[:4])
        return "/other"

    def observe_request(self, method: str, path: str, status_code: int, duration_seconds: float) -> None:
        status_class = f"{status_code // 100}xx"
        route_group = self._sanitize_route(path)
        with self._lock:
            self._request_counts[(method, route_group, status_class)] += 1
            self._latency_sums[(method, route_group)] += duration_seconds

    def render_prometheus(self) -> str:
        lines = [
            "# HELP taskflow_http_requests_total Total HTTP requests by method, route_group, and status_class",
            "# TYPE taskflow_http_requests_total counter",
        ]
        with self._lock:
            for (method, route_group, status_class), count in sorted(self._request_counts.items()):
                lines.append(
                    f'taskflow_http_requests_total{{method="{method}",route_group="{route_group}",status_class="{status_class}"}} {count}'
                )
            lines.append(
                "# HELP taskflow_http_request_duration_seconds_sum Cumulative HTTP latency in seconds"
            )
            lines.append("# TYPE taskflow_http_request_duration_seconds_sum counter")
            for (method, route_group), total_sec in sorted(self._latency_sums.items()):
                lines.append(
                    f'taskflow_http_request_duration_seconds_sum{{method="{method}",route_group="{route_group}"}} {total_sec:.6f}'
                )
        return "\n".join(lines) + "\n"


metrics_registry = FoundationMetrics()
