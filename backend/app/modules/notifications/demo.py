"""Optional in-process job runner for a single free web instance."""
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from secrets import compare_digest
from threading import Lock

from fastapi import APIRouter, HTTPException, Request, Response

from . import worker

router = APIRouter()
_lock = Lock()


def tick():
    # Don't queue requests behind a slow pass. Other replicas use durable job leases.
    if not _lock.acquire(blocking=False):
        return False
    try:
        worker.run(once=True)
        return True
    finally:
        _lock.release()


@router.post("/internal/jobs/run", include_in_schema=False)
def wake(request: Request):
    key = os.getenv("FIRSTGEAR_JOB_TOKEN", "")
    if len(key) < 32:
        raise HTTPException(404, "Not found")
    if not compare_digest(request.headers.get("authorization", "").encode(), f"Bearer {key}".encode()):
        raise HTTPException(401, "Unauthorized")
    return Response(status_code=204 if tick() else 202)


async def _loop(stop):
    while not stop.is_set():
        try:
            await asyncio.to_thread(tick)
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
