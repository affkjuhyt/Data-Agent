"""An alert's summary (monitor.alert.summary): written by the worker's monitor runs, cut for a
reader by the worker's digests and deliveries and by the api's alert routes.

Its first line opens with "<metric> kỳ <period>"; what follows on that line are figures read with
the monitor owner's rights. A reader whose rights are narrower gets the summary without them.
"""

from __future__ import annotations


def headline(metric: str, period: str, figures: str) -> str:
    return f"{metric} kỳ {period}{figures}."


def without_figures(summary: str, period: str | None) -> str:
    """The summary cut after its metric and period; with neither found, its first line goes."""
    first, _, rest = summary.partition("\n")
    marker = f" kỳ {period}"
    head = first[: first.index(marker) + len(marker)] if period and marker in first else None
    return f"{head}.\n{rest}" if head else rest
