"""Starts agent runs in the background so API requests return immediately.

Runs execute in a small thread pool. Each run commits after every step, so a
crash or restart resumes from persisted state rather than losing work. A case
runs at most one agent run at a time (``Case.agent_busy``); triggers that arrive
while it is busy are queued and replayed when it finishes.
"""
from __future__ import annotations

import logging
import threading
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from typing import Any

log = logging.getLogger("credresolve.dispatch")

_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="agent")
_pending: dict[int, deque[tuple[str, dict[str, Any]]]] = defaultdict(deque)
_running: set[int] = set()
_lock = threading.Lock()


def dispatch(case_id: int, trigger: str, **payload: Any) -> None:
    with _lock:
        if case_id in _running:
            _pending[case_id].append((trigger, payload))
            return
        _running.add(case_id)
    _pool.submit(_run_loop, case_id, trigger, payload)


def _run_loop(case_id: int, trigger: str, payload: dict[str, Any]) -> None:
    from .orchestrator import run_case  # late import: avoids cycles

    while True:
        try:
            run_case(case_id, trigger, **payload)
        except Exception:  # never let a run kill the worker
            log.exception("agent run failed for case %s", case_id)
        with _lock:
            if _pending[case_id]:
                trigger, payload = _pending[case_id].popleft()
                continue
            _running.discard(case_id)
            return


def run_sync(case_id: int, trigger: str, **payload: Any) -> None:
    """Used by tests and the eval harness: run in the caller's thread."""
    from .orchestrator import run_case

    run_case(case_id, trigger, **payload)
