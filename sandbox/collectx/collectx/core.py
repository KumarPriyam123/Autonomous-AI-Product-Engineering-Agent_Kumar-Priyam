"""Shared helpers: paths, DB connection, config loading, structured logging."""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DB_PATH = Path(os.environ.get("COLLECTX_DB", ROOT / "data" / "collectx.db"))
LOG_PATH = Path(os.environ.get("COLLECTX_LOG", ROOT / "logs" / "collectx.log"))
IST = ZoneInfo("Asia/Kolkata")


def connect(path: Path | str | None = None, readonly: bool = False) -> sqlite3.Connection:
    p = Path(path or DB_PATH)
    if readonly:
        conn = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, check_same_thread=False)
    else:
        conn = sqlite3.connect(p, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def load_config(name: str) -> dict:
    return yaml.safe_load((CONFIG_DIR / name).read_text()) or {}


def log_event(module: str, event: str, level: str = "INFO", **fields) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    rec = {"ts": datetime.now(timezone.utc).isoformat(), "level": level, "module": module, "event": event, **fields}
    with LOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec) + "\n")
