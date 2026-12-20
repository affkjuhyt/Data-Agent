"""Catalogue look-ups the agent's tools share: the metrics an asker may use, found by name or
synonym, described, and the members of the value index that look like a text.

Only metrics the asker is not denied (SpaceLayer.blocked_metric_ids) are found or described
(permissions before generation, invariant 13); they read metadata only, never a row of data.
"""

from __future__ import annotations

from typing import Any

from services.worker_agent.semantic import compiler as c
from services.worker_agent.semantic.loader import SpaceLayer
from services.worker_agent.understand.resolver import MetricEntry
from services.worker_agent.understand.text import norm
from services.worker_agent.understand.value_retrieval import similarity

MAX_FOUND = 8
MAX_VALUES = 10
VALUE_SIMILARITY = 0.5


def _visible(layer: SpaceLayer) -> dict[str, MetricEntry]:
    """The metrics this asker may use, by code: certified, in force, not denied (invariant 13)."""
    return {
        m.code: m
        for m in layer.vocabulary.metrics
        if m.metric_id in layer.versions and m.metric_id not in layer.blocked_metric_ids
    }


def search_metrics(layer: SpaceLayer, text: str) -> list[dict[str, Any]]:
    words = set(norm(text).split())
    if not words:
        return []
    synonyms: dict[str, set[str]] = {}
    for phrase, target in layer.vocabulary.synonyms.items():
        if target[0] == "metric":
            synonyms.setdefault(target[1], set()).update(phrase.split())
    scored = []
    for code, m in _visible(layer).items():
        named = set(norm(m.name).split()) | set(norm(code.replace("_", " ")).split())
        named |= synonyms.get(str(m.metric_id), set())
        overlap = len(words & named)
        if overlap:
            scored.append((overlap, m.certified, m.name, code))
    scored.sort(key=lambda s: (-s[0], not s[1], s[2]))
    return [
        {"metric": code, "name": name, "certified": certified}
        for _, certified, name, code in scored[:MAX_FOUND]
    ]


def describe_metric(layer: SpaceLayer, code: str) -> dict[str, Any] | str:
    m = _visible(layer).get(code)
    if m is None:
        return f"không có chỉ số {code} (hoặc bạn không được xem)"
    version = layer.versions[m.metric_id]
    cuts = [
        {"dimension": d.code, "name": d.name}
        for d in layer.vocabulary.dimensions
        if d.dimension_id in version.allowed_dimension_ids and not d.is_time
    ]
    time = c.time_dimension_of(version, layer.layer)
    return {
        "metric": code,
        "name": m.name,
        "unit": version.unit,
        "period": version.period_semantics,
        "time_grain": version.time_grain,
        "time_dimension": time.code if time else None,
        "dimensions": cuts,
    }


def search_values(layer: SpaceLayer, text: str, dimension: str | None) -> list[dict[str, Any]]:
    wanted = norm(text)
    if not wanted:
        return []
    scored = []
    for v in layer.vocabulary.values:
        if dimension and v.dimension_code != dimension:
            continue
        label = norm(v.label)
        score = 1.0 if wanted == label else similarity(wanted, label)
        if score >= VALUE_SIMILARITY:
            scored.append((score, v.dimension_code, v.value_code, v.label))
    # An approved synonym of a value names it as its label does ("Mỹ" for "United States").
    for phrase, target in layer.vocabulary.synonyms.items():
        if target[0] == "value" and phrase == wanted and (not dimension or target[1] == dimension):
            label = next(
                (
                    v.label
                    for v in layer.vocabulary.values
                    if (v.dimension_code, v.value_code) == (target[1], target[2])
                ),
                target[2],
            )
            scored.append((1.0, target[1], target[2], label))
    scored.sort(key=lambda s: -s[0])
    seen: set[tuple[str, str]] = set()
    out = []
    for score, dim, value, label in scored:
        if (dim, value) in seen:
            continue
        seen.add((dim, value))
        out.append({"dimension": dim, "value": value, "label": label, "score": round(score, 2)})
    return out[:MAX_VALUES]
