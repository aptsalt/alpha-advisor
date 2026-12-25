"""Append-only audit log. Every governed action writes one immutable JSONL line.

In regulated wealth management the audit trail is not a feature you bolt on — it's the
thing that makes an autonomous agent deployable at all. Each record answers: what step
ran, on whose behalf, what it decided, and on what evidence. Append-only + content hash
chaining makes after-the-fact tampering detectable.

A head anchor, `<audit path>.head`, holds the hash of the newest record, so records cut from
the end of the log are detected too. Limits: someone who can rewrite both files can forge the
log (keep the anchor, or a copy of it, somewhere the writer of the log cannot reach for real
assurance), and one process should write a given log.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import UTC, datetime
from typing import Any

from . import config

_last_hash = "GENESIS"
_initialized = False
_lock = threading.Lock()  # API requests run on a thread pool; the chain needs one writer


def _head_path(path: str) -> str:
    return path + ".head"


def _read_head(path: str) -> str | None:
    try:
        with open(_head_path(path), encoding="utf-8") as f:
            return f.read().strip() or None
    except FileNotFoundError:
        return None


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _resume_chain() -> None:
    """An append-only chained log must continue from where the file left off, not restart
    at GENESIS — otherwise a new process appending to an existing log breaks the chain at
    the join. On first write we adopt the last record's hash as our starting link."""
    global _last_hash, _initialized
    _initialized = True
    head = _read_head(config.AUDIT_PATH)
    if head:
        # Chain from the anchor, not the file, so an earlier truncation stays visible.
        _last_hash = head
        return
    if not os.path.exists(config.AUDIT_PATH):
        return
    last = None
    with open(config.AUDIT_PATH, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                last = line
    if last:
        try:
            _last_hash = json.loads(last)["hash"]
        except (json.JSONDecodeError, KeyError):
            pass


def reset() -> None:
    """Start a new log: remove the file and its anchor together, or verify() would fail."""
    global _last_hash, _initialized
    with _lock:
        for path in (config.AUDIT_PATH, _head_path(config.AUDIT_PATH)):
            if os.path.exists(path):
                os.remove(path)
        _last_hash, _initialized = "GENESIS", False


def log(event: str, payload: dict[str, Any], *, run_id: str = "") -> None:
    """Write one audit record, chaining each line's hash to the previous one."""
    global _last_hash
    with _lock:
        if not _initialized:
            _resume_chain()
        record = {
            "ts": _now(),
            "run_id": run_id,
            "event": event,
            "payload": payload,
            "prev_hash": _last_hash,
        }
        body = json.dumps(record, ensure_ascii=False, sort_keys=True)
        record["hash"] = hashlib.sha256((_last_hash + body).encode()).hexdigest()[:16]
        _last_hash = record["hash"]

        os.makedirs(os.path.dirname(config.AUDIT_PATH) or ".", exist_ok=True)
        with open(config.AUDIT_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        tmp = _head_path(config.AUDIT_PATH) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(_last_hash)
        os.replace(tmp, _head_path(config.AUDIT_PATH))


def verify(path: str | None = None) -> bool:
    """Re-walk the chain: no line altered or removed, and the last one matches the anchor."""
    path = path or config.AUDIT_PATH
    prev = "GENESIS"
    with _lock:
        return _verify(path, prev)


def _verify(path: str, prev: str) -> bool:
    head = _read_head(path)
    if not os.path.exists(path):
        return head is None
    with open(path, encoding="utf-8") as f:
        for line in f:
            # A line that is not a record is damage, so the answer is False, not an exception.
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                return False
            if not isinstance(rec, dict) or "hash" not in rec or "prev_hash" not in rec:
                return False
            stored = rec.pop("hash")
            if rec["prev_hash"] != prev:
                return False
            body = json.dumps(rec, ensure_ascii=False, sort_keys=True)
            if hashlib.sha256((prev + body).encode()).hexdigest()[:16] != stored:
                return False
            prev = stored
    return prev == (head or "GENESIS")
