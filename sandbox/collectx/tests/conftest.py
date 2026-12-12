import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    from collectx.seed import SCHEMA

    c.executescript(SCHEMA)
    c.executemany("INSERT INTO agents VALUES (?,?,?,?)", [(1, "Amit Kale", "Pune", "2025-01-01"),
                                                         (2, "Bhavna Pawar", "Pune", "2025-02-01")])
    yield c
    c.close()
