"""A small in-process metrics registry.

Counters and histograms, rendered in the Prometheus text format. Deliberately not a
client library: the numbers we care about are produced by code we already control,
and a dependency here would buy nothing that `render()` does not.
"""
from __future__ import annotations

import threading
from collections import defaultdict

_LOCK = threading.Lock()


class Registry:
    """Counters and histograms, keyed by name plus labels."""

    def __init__(self) -> None:
        self._counters: dict[tuple, float] = defaultdict(float)
        self._observations: dict[tuple, list[float]] = defaultdict(list)
        self._max_samples = 5000

    @staticmethod
    def _key(name: str, labels: dict | None) -> tuple:
        return (name, tuple(sorted((labels or {}).items())))

    @staticmethod
    def _render_name(name: str, labels: dict | None, extra: dict | None = None) -> str:
        merged = dict(labels or {})
        merged.update(extra or {})
        if not merged:
            return name
        body = ",".join(f'{k}="{v}"' for k, v in sorted(merged.items()))
        return f"{name}{{{body}}}"

    def inc(self, name: str, value: float = 1, **labels) -> None:
        with _LOCK:
            self._counters[self._key(name, labels)] += value

    def observe(self, name: str, value: float, **labels) -> None:
        key = self._key(name, labels)
        with _LOCK:
            bucket = self._observations[key]
            bucket.append(float(value))
            if len(bucket) > self._max_samples:
                del bucket[: len(bucket) - self._max_samples]

    def percentile(self, name: str, pct: float, **labels) -> float | None:
        with _LOCK:
            values = sorted(self._observations.get(self._key(name, labels), []))
        if not values:
            return None
        index = min(len(values) - 1, int(round((pct / 100) * (len(values) - 1))))
        return values[index]

    def summary(self, name: str, **labels) -> dict:
        with _LOCK:
            values = sorted(self._observations.get(self._key(name, labels), []))
        if not values:
            return {"count": 0}
        return {
            "count": len(values),
            "p50": values[len(values) // 2],
            "p95": values[min(len(values) - 1, int(len(values) * 0.95))],
            "p99": values[min(len(values) - 1, int(len(values) * 0.99))],
            "max": values[-1],
        }

    def snapshot(self) -> dict:
        with _LOCK:
            return {
                "counters": {self._render_name(name, dict(labels)): value
                             for (name, labels), value in self._counters.items()},
                "histograms": {self._render_name(name, dict(labels)): len(values)
                               for (name, labels), values in self._observations.items()},
            }

    def reset(self) -> None:
        with _LOCK:
            self._counters.clear()
            self._observations.clear()

    def render(self) -> str:
        """Prometheus text exposition."""
        lines: list[str] = []
        with _LOCK:
            for (name, label_items), value in sorted(self._counters.items()):
                lines.append(f"{self._render_name(name, dict(label_items))} {value:g}")
            for (name, label_items), values in sorted(self._observations.items()):
                if not values:
                    continue
                labels = dict(label_items)
                ordered = sorted(values)
                lines.append(f"{self._render_name(name + '_count', labels)} {len(ordered)}")
                lines.append(f"{self._render_name(name + '_sum', labels)} {sum(ordered):g}")
                for pct in (50, 95, 99):
                    index = min(len(ordered) - 1,
                                int(round((pct / 100) * (len(ordered) - 1))))
                    lines.append(
                        f"{self._render_name(name, labels, {'quantile': f'{pct / 100:g}'})} "
                        f"{ordered[index]:g}"
                    )
        return "\n".join(lines) + "\n"


registry = Registry()


# ------------------------------------------------------------------ helpers
def inc(name: str, value: float = 1, **labels) -> None:
    registry.inc(name, value, **labels)


def observe(name: str, value: float, **labels) -> None:
    registry.observe(name, value, **labels)


def record_latency(layer: str, seconds: float) -> None:
    registry.observe("salaar_layer_latency_seconds", seconds, layer=layer)


def record_tokens(kind: str, tokens: int) -> None:
    registry.inc("salaar_tokens_total", tokens, kind=kind)


def record_event(event: str, **labels) -> None:
    registry.inc("salaar_events_total", 1, event=event, **labels)
