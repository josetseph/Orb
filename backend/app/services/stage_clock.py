"""Seconds spent in each stage of one note's ingestion or one retrieval, for the time breakdown in the paper.

``start()`` gives this note (or request) its own totals; asyncio tasks and ``asyncio.to_thread`` copy the context,
and every copy points at the same dict, so a model call made anywhere inside adds to it. Calls can overlap inside
one note, so the stages can add up to more than its wall time. Off (nothing recorded) until ``start()`` is called.
"""

from __future__ import annotations

import functools
import time
from contextlib import contextmanager
from contextvars import ContextVar

_totals: ContextVar[dict | None] = ContextVar("orb_stage_clock", default=None)


def start() -> dict:
    totals: dict = {}
    _totals.set(totals)
    return totals


@contextmanager
def timed(stage: str):
    t = time.perf_counter()
    try:
        yield
    finally:
        totals = _totals.get()
        if totals is not None:
            totals[stage] = totals.get(stage, 0.0) + time.perf_counter() - t


def timing(stage: str):
    """The same as ``timed``, as a decorator."""
    def wrap(fn):
        @functools.wraps(fn)
        def inner(*args, **kwargs):
            with timed(stage):
                return fn(*args, **kwargs)
        return inner
    return wrap


if __name__ == "__main__":
    import asyncio

    def _in_thread() -> None:
        with timed("embed"):
            time.sleep(0.01)

    async def _demo() -> dict:
        clock = start()
        with timed("extraction"):
            await asyncio.gather(asyncio.to_thread(_in_thread), asyncio.to_thread(_in_thread))
        return clock

    out = asyncio.run(_demo())
    assert out["embed"] >= 0.02 and out["extraction"] >= 0.01, out  # thread calls land in the note's totals
    assert _totals.get() is None  # outside the note, nothing is recorded
    print("ok", out)
