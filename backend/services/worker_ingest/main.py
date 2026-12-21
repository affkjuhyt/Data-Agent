"""worker-ingest entrypoint: claim ingest outbox events and run source materialization."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
from functools import partial

from libs import metrics
from libs.dataagent_db.outbox_relay import Event, Handler, OutboxTableSource, relay
from services.worker_ingest.worker import HANDLERS

SERVICE = "worker-ingest"

POLL_SECONDS = float(os.environ.get("WORKER_INGEST_POLL_SECONDS", "0.5"))


async def _timed(event: Event, handler: Handler) -> None:
    await metrics.timed_event(SERVICE, event.event_type, partial(handler, event))


async def run(stop: asyncio.Event) -> None:
    source = OutboxTableSource(schema="ingest", event_types=frozenset(HANDLERS))
    while not stop.is_set():
        handled = 0
        try:
            handled = await relay(
                source, HANDLERS, batch=int(os.environ.get("WORKER_INGEST_BATCH", "10")), run=_timed
            )
        except Exception:
            logging.getLogger(__name__).exception("worker-ingest batch failed")
        metrics.polled(SERVICE)
        if not handled:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), timeout=POLL_SECONDS)


def main() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
    # PL-05: /metrics on its own port for Prometheus (deploy/docker/monitoring/prometheus.yml).
    metrics.serve(int(os.environ.get("METRICS_PORT", "0")))
    stop = asyncio.Event()
    loop = asyncio.new_event_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    loop.run_until_complete(run(stop))


if __name__ == "__main__":
    main()
