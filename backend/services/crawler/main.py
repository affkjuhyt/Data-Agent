"""crawler entrypoint (docs/ARCHITECTURE.md §1): claim acquire.run.queued events and work each run,
and acquire.schema.test_requested to test a schema version on its stored sample (schema_tests.py), and
acquire.schema.draft_proposed to check and test the schema the model proposed (inference.py, KB-04).

Every run arrives as an event: manual ones (POST /v1/crawl-sources/{id}/runs), scheduled ones
(worker-agent's Temporal schedule for crawl_source.schedule_cron, schedules/targets.py) and
re-extractions after a revert.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
from collections.abc import Awaitable, Callable

from libs.dataagent_db.outbox_relay import Event, OutboxTableSource, relay
from services.crawler import inference, runs, schema_tests
from services.crawler.storage import RawStore, S3RawStore

POLL_SECONDS = float(os.environ.get("CRAWLER_POLL_SECONDS", "2"))

HANDLERS: dict[str, Callable[[Event, RawStore], Awaitable[None]]] = {
    runs.QUEUED: runs.handle,
    schema_tests.TEST_REQUESTED: schema_tests.handle,
    inference.DRAFT_PROPOSED: inference.handle_draft,
}


async def run(stop: asyncio.Event) -> None:
    source = OutboxTableSource(schema="acquire", event_types=frozenset(HANDLERS))
    store = S3RawStore()
    log = logging.getLogger(__name__)

    async def with_store(
        event: Event, handler: Callable[[Event, RawStore], Awaitable[None]]
    ) -> None:
        await handler(event, store)

    while not stop.is_set():
        handled = 0
        try:
            # One run per claim: a run can take minutes at one request per second.
            handled = await relay(source, HANDLERS, batch=1, run=with_store)
        except Exception:
            log.exception("crawler batch failed")
        if not handled:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)


def main() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
    stop = asyncio.Event()
    loop = asyncio.new_event_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    loop.run_until_complete(run(stop))


if __name__ == "__main__":
    main()
