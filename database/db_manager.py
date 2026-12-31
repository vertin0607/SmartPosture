"""SQLite 连接和表结构。查询放在 repositories 里。"""

import sqlite3
import threading
from pathlib import Path

from database.models import SESSION_INTERRUPTED, SESSION_RUNNING

_SCHEMA = """
CREATE TABLE IF NOT EXISTS monitor_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    start_time TEXT NOT NULL,
    end_time TEXT,
    duration_seconds REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS posture_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    body_part TEXT NOT NULL,
    event_type TEXT NOT NULL,
    event_time TEXT NOT NULL,
    value REAL,
    FOREIGN KEY (session_id) REFERENCES monitor_sessions(id)
);

CREATE TABLE IF NOT EXISTS sedentary_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    event_time TEXT NOT NULL,
    accumulated_seconds REAL NOT NULL,
    FOREIGN KEY (session_id) REFERENCES monitor_sessions(id)
);

CREATE INDEX IF NOT EXISTS idx_sessions_start_time
    ON monitor_sessions(start_time);
CREATE INDEX IF NOT EXISTS idx_sessions_status
    ON monitor_sessions(status);
CREATE INDEX IF NOT EXISTS idx_posture_session
    ON posture_events(session_id);
CREATE INDEX IF NOT EXISTS idx_posture_part_type
    ON posture_events(body_part, event_type);
CREATE INDEX IF NOT EXISTS idx_sedentary_session
    ON sedentary_events(session_id);
CREATE INDEX IF NOT EXISTS idx_posture_time
    ON posture_events(event_time);
"""


class Database:
    """每个线程使用自己的连接。连接在用完后可以关闭。"""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self._local = threading.local()
        self._schema_lock = threading.Lock()

    def connection(self) -> sqlite3.Connection:
        """返回当前线程的连接，并保证表已经存在。"""
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            return conn
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        self._ensure_schema(conn)
        self._local.conn = conn
        return conn

    def close(self) -> None:
        """关闭当前线程的连接。"""
        conn = getattr(self._local, "conn", None)
        if conn is None:
            return
        conn.close()
        self._local.conn = None

    def rollback(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.rollback()

    def recover_abandoned_sessions(self) -> int:
        """把上次异常退出后仍标记为进行中的会话改成异常结束。

        不改已保存的监测时长，也不用日历时间重算时长。
        """
        conn = self.connection()
        cursor = conn.execute(
            """
            UPDATE monitor_sessions
            SET status = ?
            WHERE status = ?
            """,
            (SESSION_INTERRUPTED, SESSION_RUNNING),
        )
        conn.commit()
        return int(cursor.rowcount)

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        with self._schema_lock:
            conn.executescript(_SCHEMA)
            conn.commit()
