"""Lightweight Prometheus exposition metrics collector (T-061).

Emits Prometheus text format v0.0.4 without heavy runtime dependencies.
Tracks HTTP request counters, latency histograms, rate-limit rejections,
and active WebSocket connections.
"""

from __future__ import annotations

import threading
from collections import defaultdict

LATENCY_BUCKETS_MS = (10.0, 25.0, 50.0, 100.0, 250.0, 500.0, 1000.0, 2500.0)


class MetricsRegistry:
    """Thread-safe in-process Prometheus metrics registry."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._request_counts: dict[tuple[str, str, int], int] = defaultdict(int)
        self._latency_buckets: dict[tuple[str, str, float], int] = defaultdict(int)
        self._latency_sum: dict[tuple[str, str], float] = defaultdict(float)
        self._latency_total: dict[tuple[str, str], int] = defaultdict(int)
        self._rate_limit_hits: dict[str, int] = defaultdict(int)

    def observe_http_request(
        self,
        *,
        method: str,
        path: str,
        status_code: int,
        duration_ms: float,
    ) -> None:
        """Record one completed HTTP request."""
        norm_path = _normalize_path(path)
        with self._lock:
            self._request_counts[(method, norm_path, status_code)] += 1
            self._latency_sum[(method, norm_path)] += duration_ms
            self._latency_total[(method, norm_path)] += 1
            for bound in LATENCY_BUCKETS_MS:
                if duration_ms <= bound:
                    self._latency_buckets[(method, norm_path, bound)] += 1

    def observe_rate_limit_rejection(self, role: str) -> None:
        """Increment counter when a request is rejected with HTTP 429."""
        with self._lock:
            self._rate_limit_hits[role] += 1

    def render_prometheus(self, *, active_ws_connections: int = 0) -> str:
        """Render all metrics in Prometheus exposition text format."""
        lines = [
            "# HELP http_requests_total Total HTTP requests processed by DisasterFlow API.",
            "# TYPE http_requests_total counter",
        ]
        with self._lock:
            for (method, path, code), count in sorted(self._request_counts.items()):
                req_labels = f'method="{method}",path="{path}",status="{code}"'
                lines.append(f"http_requests_total{{{req_labels}}} {count}")

            lines.extend(
                [
                    "# HELP http_request_duration_ms HTTP request latency distribution in ms.",
                    "# TYPE http_request_duration_ms histogram",
                ]
            )
            for (method, path), total_count in sorted(self._latency_total.items()):
                base_labels = f'method="{method}",path="{path}"'
                for bound in LATENCY_BUCKETS_MS:
                    bucket_val = self._latency_buckets[(method, path, bound)]
                    lines.append(
                        f'http_request_duration_ms_bucket{{{base_labels},le="{bound}"}} '
                        f"{bucket_val}"
                    )
                lines.append(
                    f'http_request_duration_ms_bucket{{{base_labels},le="+Inf"}} {total_count}'
                )
                total_ms = self._latency_sum[(method, path)]
                lines.append(f"http_request_duration_ms_sum{{{base_labels}}} {total_ms:.2f}")
                lines.append(f"http_request_duration_ms_count{{{base_labels}}} {total_count}")

            lines.extend(
                [
                    "# HELP rate_limit_rejections_total Total requests rejected with HTTP 429.",
                    "# TYPE rate_limit_rejections_total counter",
                ]
            )
            for role, hits in sorted(self._rate_limit_hits.items()):
                lines.append(f'rate_limit_rejections_total{{role="{role}"}} {hits}')

        lines.extend(
            [
                "# HELP active_websocket_connections Currently connected WebSocket clients.",
                "# TYPE active_websocket_connections gauge",
                f"active_websocket_connections {active_ws_connections}",
                "",
            ]
        )
        return "\n".join(lines)

    def reset(self) -> None:
        """Reset all counters (useful in isolated tests)."""
        with self._lock:
            self._request_counts.clear()
            self._latency_buckets.clear()
            self._latency_sum.clear()
            self._latency_total.clear()
            self._rate_limit_hits.clear()


def _normalize_path(path: str) -> str:
    """Collapse UUID segments so cardinality stays bounded in Prometheus."""
    parts = []
    for segment in path.split("/"):
        if len(segment) == 36 and segment.count("-") == 4:
            parts.append("{id}")
        else:
            parts.append(segment)
    return "/".join(parts)


metrics_registry = MetricsRegistry()
