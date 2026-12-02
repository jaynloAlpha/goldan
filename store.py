"""本地存储：SQLite 保存慢变量（AISC / 央行购金）和每次快照。"""
from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots(
  ts INTEGER PRIMARY KEY,
  spot REAL, dxy REAL, cny REAL, tnx REAL, real_yield REAL,
  score REAL, zone TEXT, anchor_ratio REAL, cost_ratio REAL, rate_z REAL,
  add_price REAL, trim_price REAL
);
CREATE TABLE IF NOT EXISTS slow_inputs(
  metric TEXT NOT NULL,
  as_of TEXT NOT NULL,
  value REAL NOT NULL,
  source TEXT,
  note TEXT,
  updated_at INTEGER,
  PRIMARY KEY(metric, as_of)
);
CREATE TABLE IF NOT EXISTS alert_state(
  key TEXT PRIMARY KEY,
  ts INTEGER,
  value TEXT
);
"""


class Store:
    def __init__(self, path: str | Path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def _conn(self):
        c = sqlite3.connect(self.path, timeout=8)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()

    # ---------------------------------------------------------- snapshots
    def save_snapshot(self, s: dict) -> None:
        cols = ["ts", "spot", "dxy", "cny", "tnx", "real_yield", "score", "zone",
                "anchor_ratio", "cost_ratio", "rate_z", "add_price", "trim_price"]
        with self._conn() as c:
            c.execute(
                f"INSERT OR REPLACE INTO snapshots({','.join(cols)}) "
                f"VALUES({','.join('?' * len(cols))})",
                [s.get(k) for k in cols],
            )

    def series(self, column: str, limit: int = 260) -> list[float]:
        allowed = {"spot", "dxy", "cny", "tnx", "real_yield", "score",
                   "anchor_ratio", "cost_ratio", "rate_z"}
        if column not in allowed:
            raise ValueError(column)
        with self._conn() as c:
            rows = c.execute(
                f"SELECT {column} FROM snapshots WHERE {column} IS NOT NULL "
                f"ORDER BY ts DESC LIMIT ?", (limit,)
            ).fetchall()
        return [r[0] for r in reversed(rows)]

    def first_snapshot(self) -> dict | None:
        with self._conn() as c:
            r = c.execute(
                "SELECT ts, spot, score FROM snapshots ORDER BY ts ASC LIMIT 1"
            ).fetchone()
        return dict(r) if r else None

    # ---------------------------------------------------------- alerts
    def get_alert(self, key: str) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT key, ts, value FROM alert_state WHERE key=?", (key,)).fetchone()
        return dict(r) if r else None

    def set_alert(self, key: str, value: str, ts: int) -> None:
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO alert_state(key, ts, value) VALUES(?,?,?)",
                      (key, ts, value))

    # ---------------------------------------------------------- slow inputs
    def set_slow(self, metric: str, as_of: str, value: float,
                 source: str = "", note: str = "") -> None:
        with self._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO slow_inputs(metric, as_of, value, source, note, updated_at)"
                " VALUES(?,?,?,?,?,?)",
                (metric, as_of, float(value), source, note, int(time.time())),
            )

    def latest_slow(self, metric: str) -> dict | None:
        with self._conn() as c:
            r = c.execute(
                "SELECT metric, as_of, value, source, updated_at FROM slow_inputs "
                "WHERE metric=? ORDER BY as_of DESC LIMIT 1", (metric,)
            ).fetchone()
        return dict(r) if r else None

    def slow_series(self, metric: str, limit: int = 24) -> list[tuple[str, float]]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT as_of, value FROM slow_inputs WHERE metric=? "
                "ORDER BY as_of DESC LIMIT ?", (metric, limit)
            ).fetchall()
        return [(r["as_of"], r["value"]) for r in reversed(rows)]
