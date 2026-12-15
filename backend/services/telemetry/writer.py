"""Append-only event log: data/logs/events/YYYY-MM-DD.jsonl (docs/TELEMETRY_PLAN.md §3.3). Unix only (fcntl)."""
from __future__ import annotations

import fcntl
import json
import os
import threading
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


class SeenIds:
    """Bounded LRU of recent event_ids. Per process: the log reader dedupes again, so restarts and
    multiple workers can't double-count."""

    def __init__(self, maxlen: int = 10_000) -> None:
        self.maxlen = maxlen
        self._ids: OrderedDict[str, None] = OrderedDict()

    def __contains__(self, event_id: object) -> bool:
        if event_id in self._ids:
            self._ids.move_to_end(event_id)  # type: ignore[arg-type]
            return True
        return False

    def add(self, event_id: str) -> None:
        self._ids[event_id] = None
        self._ids.move_to_end(event_id)
        while len(self._ids) > self.maxlen:
            self._ids.popitem(last=False)


_lock = threading.Lock()   # check-write-mark is one step per process; flock covers other processes


def append_events(root: Path, events: Iterable[dict[str, Any]], seen: SeenIds) -> int:
    """Append JSON-ready events to today's JSONL, skipping event_ids already seen (in `seen` or earlier in
    this batch). Returns the count written. Raises OSError on write failure; ids are only marked seen after
    a successful write, so a client retry is not swallowed."""
    with _lock:
        fresh: list[dict[str, Any]] = []
        batch_ids: set[str] = set()
        for e in events:
            eid = str(e["event_id"])
            if eid in seen or eid in batch_ids:
                continue
            batch_ids.add(eid)
            fresh.append(e)
        if not fresh:
            return 0

        now = datetime.now(timezone.utc)
        path = root / "events" / f"{now:%Y-%m-%d}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        data = "".join(json.dumps({**e, "received_at": now.isoformat()}, default=str) + "\n"
                       for e in fresh).encode("utf-8")
        with path.open("ab", buffering=0) as f:  # unbuffered: nothing left to flush after a truncate
            fcntl.flock(f, fcntl.LOCK_EX)        # whole batch is contiguous even with several uvicorn workers
            try:
                end = os.fstat(f.fileno()).st_size
                try:
                    view = memoryview(data)
                    while view:
                        view = view[f.write(view) or 0:]
                except OSError:
                    os.ftruncate(f.fileno(), end)   # e.g. disk full: drop the partial line, the client retries
                    raise
            finally:
                fcntl.flock(f, fcntl.LOCK_UN)
        for eid in batch_ids:
            seen.add(eid)
        return len(fresh)
