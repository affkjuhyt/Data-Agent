"""doc_ingest steps (UC-05-02). Step 1 receives the original; step 2 is OCR.

Temporal retries a failed activity without replaying the ones already recorded. When step 2
raises because the OCR service is overloaded, the same checkpoint is run again: step 1 is
already there, so it is not run again, and a retry that succeeds still finishes at ready
(AC-05-02-03).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any, TypeVar, cast

T = TypeVar("T")
U = TypeVar("U")
V = TypeVar("V")

# Keys the checkpoint keeps. "status" is the outcome of the steps after OCR.
STEP_RECEIVE = 1
STEP_OCR = 2


class OcrOverloaded(RuntimeError):
    """Step 2 refused the page because the OCR service is overloaded."""


async def run_doc_ingest(
    step1: Callable[[], Awaitable[T]],
    step2: Callable[[T], Awaitable[U]],
    later: Callable[[U], Awaitable[V]],
    checkpoint: dict[Any, Any],
) -> V:
    """Run the steps still missing from `checkpoint`.

    `step2` may raise `OcrOverloaded` after step 1 has been recorded. The caller retries this
    function with the same dict; step 1 is then not called again. `later` is what turns a
    finished OCR into the document's outcome, `ready` when the retry succeeds.
    """
    if STEP_RECEIVE not in checkpoint:
        checkpoint[STEP_RECEIVE] = await step1()
    if STEP_OCR not in checkpoint:
        checkpoint[STEP_OCR] = await step2(checkpoint[STEP_RECEIVE])
    if "status" not in checkpoint:
        checkpoint["status"] = await later(checkpoint[STEP_OCR])
    return cast(V, checkpoint["status"])
