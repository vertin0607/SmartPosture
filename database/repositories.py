"""监测历史的参数化读写。不接触界面。"""

import sqlite3

from database.db_manager import Database
from database.models import (
    EVENT_ABNORMAL_STARTED,
    PART_HEAD,
    PART_TORSO,
    DailyDuration,
    DailyPostureCounts,
    HistorySummary,
    PostureEventRecord,
    SedentaryEventRecord,
    SessionRecord,
    empty_summary,
)


class SessionRepository:
    """监测会话的新增和收尾。"""

    def __init__(self, database: Database):
        self._database = database

    def insert_running(self, start_time: str, created_at: str) -> int:
        conn = self._database.connection()
        cursor = conn.execute(
            """
            INSERT INTO monitor_sessions
                (start_time, end_time, duration_seconds, status, created_at)
            VALUES (?, NULL, 0, 'running', ?)
            """,
            (start_time, created_at),
        )
        conn.commit()
        return int(cursor.lastrowid)

    def update_duration(self, session_id: int, duration_seconds: float) -> None:
        conn = self._database.connection()
        conn.execute(
            """
            UPDATE monitor_sessions
            SET duration_seconds = ?
            WHERE id = ? AND status = 'running'
            """,
            (float(duration_seconds), session_id),
        )
        conn.commit()

    def close_session(
        self,
        session_id: int,
        end_time: str | None,
        duration_seconds: float,
        status: str,
    ) -> None:
        conn = self._database.connection()
        conn.execute(
            """
            UPDATE monitor_sessions
            SET end_time = ?, duration_seconds = ?, status = ?
            WHERE id = ?
            """,
            (end_time, float(duration_seconds), status, session_id),
        )
        conn.commit()

    def get(self, session_id: int) -> SessionRecord | None:
        row = self._database.connection().execute(
            """
            SELECT id, start_time, end_time, duration_seconds, status, created_at
            FROM monitor_sessions
            WHERE id = ?
            """,
            (session_id,),
        ).fetchone()
        if row is None:
            return None
        return _session_from_row(row)


class PostureEventRepository:
    """只在状态变化时写入一条坐姿事件。"""

    def __init__(self, database: Database):
        self._database = database

    def insert(
        self,
        session_id: int,
        body_part: str,
        event_type: str,
        event_time: str,
        value: float | None,
    ) -> int:
        conn = self._database.connection()
        cursor = conn.execute(
            """
            INSERT INTO posture_events
                (session_id, body_part, event_type, event_time, value)
            VALUES (?, ?, ?, ?, ?)
            """,
            (session_id, body_part, event_type, event_time, value),
        )
        conn.commit()
        return int(cursor.lastrowid)

    def list_for_session(self, session_id: int) -> list[PostureEventRecord]:
        rows = self._database.connection().execute(
            """
            SELECT id, session_id, body_part, event_type, event_time, value
            FROM posture_events
            WHERE session_id = ?
            ORDER BY id
            """,
            (session_id,),
        ).fetchall()
        return [
            PostureEventRecord(
                int(row["id"]),
                int(row["session_id"]),
                row["body_part"],
                row["event_type"],
                row["event_time"],
                None if row["value"] is None else float(row["value"]),
            )
            for row in rows
        ]


class SedentaryEventRepository:
    """一条新的久坐提醒对应一行，不删除历史。"""

    def __init__(self, database: Database):
        self._database = database

    def insert(self, session_id: int, event_time: str, accumulated_seconds: float) -> int:
        conn = self._database.connection()
        cursor = conn.execute(
            """
            INSERT INTO sedentary_events
                (session_id, event_time, accumulated_seconds)
            VALUES (?, ?, ?)
            """,
            (session_id, event_time, float(accumulated_seconds)),
        )
        conn.commit()
        return int(cursor.lastrowid)

    def list_for_session(self, session_id: int) -> list[SedentaryEventRecord]:
        rows = self._database.connection().execute(
            """
            SELECT id, session_id, event_time, accumulated_seconds
            FROM sedentary_events
            WHERE session_id = ?
            ORDER BY id
            """,
            (session_id,),
        ).fetchall()
        return [
            SedentaryEventRecord(
                int(row["id"]),
                int(row["session_id"]),
                row["event_time"],
                float(row["accumulated_seconds"]),
            )
            for row in rows
        ]


class StatisticsRepository:
    """汇总查询。只读取数据库里已经存在的行。"""

    def __init__(self, database: Database):
        self._database = database

    def summary(self) -> HistorySummary:
        try:
            conn = self._database.connection()
            session_count = int(conn.execute("SELECT COUNT(*) FROM monitor_sessions").fetchone()[0])
            duration = conn.execute(
                "SELECT COALESCE(SUM(duration_seconds), 0) FROM monitor_sessions"
            ).fetchone()[0]
            head_count = _count_events(conn, PART_HEAD)
            torso_count = _count_events(conn, PART_TORSO)
            sedentary_count = int(conn.execute("SELECT COUNT(*) FROM sedentary_events").fetchone()[0])
            recent_rows = conn.execute(
                """
                SELECT id, start_time, end_time, duration_seconds, status, created_at
                FROM monitor_sessions
                ORDER BY id DESC
                LIMIT 10
                """
            ).fetchall()
            duration_rows = conn.execute(
                """
                SELECT substr(start_time, 1, 10) AS day,
                       COALESCE(SUM(duration_seconds), 0) AS total_seconds
                FROM monitor_sessions
                GROUP BY day
                ORDER BY day
                """
            ).fetchall()
            posture_rows = conn.execute(
                """
                SELECT substr(s.start_time, 1, 10) AS day,
                       COALESCE(SUM(
                           CASE
                               WHEN e.body_part = ? AND e.event_type = ? THEN 1
                               ELSE 0
                           END
                       ), 0) AS head_count,
                       COALESCE(SUM(
                           CASE
                               WHEN e.body_part = ? AND e.event_type = ? THEN 1
                               ELSE 0
                           END
                       ), 0) AS torso_count
                FROM monitor_sessions AS s
                LEFT JOIN posture_events AS e ON e.session_id = s.id
                GROUP BY day
                ORDER BY day
                """,
                (PART_HEAD, EVENT_ABNORMAL_STARTED, PART_TORSO, EVENT_ABNORMAL_STARTED),
            ).fetchall()
        except sqlite3.Error as exc:
            return empty_summary(f"统计数据读取失败：{exc}")
        return HistorySummary(
            session_count=session_count,
            duration_seconds=float(duration),
            head_abnormal_count=head_count,
            torso_abnormal_count=torso_count,
            sedentary_count=sedentary_count,
            recent=tuple(_session_from_row(row) for row in recent_rows),
            daily_durations=tuple(
                DailyDuration(row["day"], float(row["total_seconds"])) for row in duration_rows
            ),
            daily_posture=tuple(
                DailyPostureCounts(row["day"], int(row["head_count"]), int(row["torso_count"]))
                for row in posture_rows
            ),
        )


def _count_events(conn: sqlite3.Connection, body_part: str) -> int:
    row = conn.execute(
        """
        SELECT COUNT(*)
        FROM posture_events
        WHERE body_part = ? AND event_type = ?
        """,
        (body_part, EVENT_ABNORMAL_STARTED),
    ).fetchone()
    return int(row[0])


def _session_from_row(row: sqlite3.Row) -> SessionRecord:
    end_time = row["end_time"]
    return SessionRecord(
        int(row["id"]),
        row["start_time"],
        None if end_time is None else str(end_time),
        float(row["duration_seconds"]),
        row["status"],
        row["created_at"],
    )
