"""In-process pub/sub that feeds the per-case Server-Sent Events stream.

The UI subscribes to ``/api/cases/{id}/stream`` and receives agent steps, replies
and stage changes live. Single-process by design (one API replica); swapping in
Postgres LISTEN/NOTIFY or Redis is a drop-in change behind ``publish``/``subscribe``.
"""
from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from typing import Any

_subscribers: dict[str, set[asyncio.Queue]] = defaultdict(set)
_loop: asyncio.AbstractEventLoop | None = None


def bind_loop(loop: asyncio.AbstractEventLoop) -> None:
    global _loop
    _loop = loop


def channel_for_case(case_id: int) -> str:
    return f"case:{case_id}"


def channel_for_user(user_id: int) -> str:
    return f"user:{user_id}"


def publish(channel: str, event: str, data: dict[str, Any]) -> None:
    """Thread-safe: agent runs execute in worker threads."""
    payload = {"event": event, "data": json.loads(json.dumps(data, default=str))}
    queues = list(_subscribers.get(channel, ()))
    if not queues:
        return
    for q in queues:
        if _loop and _loop.is_running():
            _loop.call_soon_threadsafe(_safe_put, q, payload)
        else:  # pragma: no cover - tests without a loop
            _safe_put(q, payload)


def _safe_put(q: asyncio.Queue, payload: dict[str, Any]) -> None:
    try:
        q.put_nowait(payload)
    except asyncio.QueueFull:  # slow consumer: drop oldest
        try:
            q.get_nowait()
            q.put_nowait(payload)
        except Exception:
            pass


def subscribe(channel: str) -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=500)
    _subscribers[channel].add(q)
    return q


def unsubscribe(channel: str, q: asyncio.Queue) -> None:
    _subscribers[channel].discard(q)
