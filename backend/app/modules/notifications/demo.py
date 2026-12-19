"""Optional in-process job runner for a single free web instance."""
import asyncio
import logging
import os
from contextlib import asynccontextmanager

from . import worker


async def _loop(stop):
    while not stop.is_set():
        try:
            await asyncio.to_thread(worker.run, once=True)
        except Exception as exc:
            logging.getLogger(__name__).error("Job pass failed (%s)", type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=60)
        except TimeoutError:
            pass


@asynccontextmanager
async def demo_worker():
    if os.getenv("FIRSTGEAR_EMBEDDED_WORKER") != "1":
        yield
        return
    stop = asyncio.Event()
    task = asyncio.create_task(_loop(stop))
    try:
        yield
    finally:
        stop.set()
        await task
