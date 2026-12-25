"""Lightweight in-memory pub/sub for live UI updates over Server-Sent Events (SSE)."""

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator

_subscribers: dict[int, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[str]]]] = defaultdict(list)


def publish(incident_id: int, event_name: str) -> None:
    """Notify any open SSE listeners for this incident. Safe to call from sync worker threads."""
    for loop, queue in list(_subscribers.get(incident_id, [])):
        if not loop.is_closed():
            loop.call_soon_threadsafe(queue.put_nowait, event_name)


async def subscribe(incident_id: int) -> AsyncIterator[str]:
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[str] = asyncio.Queue()
    entry = (loop, queue)
    _subscribers[incident_id].append(entry)
    try:
        while True:
            try:
                yield await asyncio.wait_for(queue.get(), timeout=15.0)
            except TimeoutError:
                yield "heartbeat"
    finally:
        if entry in _subscribers.get(incident_id, []):
            _subscribers[incident_id].remove(entry)
