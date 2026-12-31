"""历史数据库、记录规则和统计查询。使用临时文件，不打开摄像头。"""

import sqlite3
from types import SimpleNamespace

import pytest
from matplotlib.figure import Figure
from PySide6.QtCore import QThread
from PySide6.QtTest import QTest

from core.posture_analyzer import PostureIndicator
from core.posture_state_machine import TRACK_ABNORMAL, TRACK_NORMAL, TRACK_UNKNOWN, ChannelState, PostureTracking
from database.db_manager import Database
from database.models import (
    EVENT_ABNORMAL_STARTED,
    EVENT_RECOVERED,
    PART_HEAD,
    PART_TORSO,
    SESSION_COMPLETED,
    SESSION_INTERRUPTED,
    SESSION_RUNNING,
)
from database.repositories import (
    PostureEventRepository,
    SedentaryEventRepository,
    SessionRepository,
    StatisticsRepository,
)
from services.history_recorder import HistoryRecorder
from ui.history_charts import draw_duration_chart, draw_posture_chart
from ui.main_window import MainWindow
from ui.pages.stats_page import EMPTY_TEXT, ERROR_TEXT, StatsPage, format_duration


def _database(tmp_path) -> Database:
    return Database(tmp_path / "nested" / "smartposture.db")


def _recorder(database: Database, clock: dict, moment: str = "2026-11-05 08:00:00") -> HistoryRecorder:
    return HistoryRecorder(database, clock=lambda: clock["t"], now=lambda: moment)


def _channel(name: str, status: str) -> ChannelState:
    return ChannelState(name, status, status == TRACK_ABNORMAL, None, 0.0, None, None, "")


def _sample(head: str, torso: str, head_value=0.2, torso_value=16.0):
    return SimpleNamespace(
        tracking=PostureTracking(_channel("head", head), _channel("torso", torso)),
        head=PostureIndicator("head", head_value, "度", "", True, "", ()),
        torso=PostureIndicator("torso", torso_value, "度", "", True, "", ()),
    )


def _observe(recorder: HistoryRecorder, sample) -> None:
    recorder.observe_posture(sample.tracking, sample.head, sample.torso)


class _HoldWorker(QThread):
    """停在线程里，不打开摄像头。"""

    def __init__(self):
        super().__init__()
        self._stop_requested = False

    def stop(self) -> None:
        self._stop_requested = True

    def pause_monitoring(self) -> None:
        return None

    def resume_monitoring(self) -> None:
        return None

    def run(self) -> None:
        while not self._stop_requested:
            self.msleep(20)


class _ExplodingHistory:
    def begin_session(self) -> None:
        raise sqlite3.OperationalError("readonly")

    def pause_session(self) -> None:
        raise sqlite3.OperationalError("readonly")

    def resume_session(self) -> None:
        raise sqlite3.OperationalError("readonly")

    def finish_session(self, status: str = SESSION_COMPLETED) -> None:
        raise sqlite3.OperationalError("readonly")

    def flush(self) -> None:
        raise sqlite3.OperationalError("readonly")

    def observe_posture(self, *args) -> None:
        raise sqlite3.OperationalError("readonly")

    def record_sedentary(self, event) -> None:
        raise sqlite3.OperationalError("readonly")


def test_database_file_and_tables_are_created(tmp_path):
    path = tmp_path / "missing" / "smartposture.db"
    assert path.exists() is False
    database = Database(path)
    conn = database.connection()
    assert path.exists() is True
    names = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    }
    assert {"monitor_sessions", "posture_events", "sedentary_events"} <= names
    database.close()


def test_session_can_be_inserted_and_updated(tmp_path):
    database = _database(tmp_path)
    sessions = SessionRepository(database)
    session_id = sessions.insert_running("2026-11-05 08:00:00", "2026-11-05 08:00:00")
    sessions.update_duration(session_id, 12.5)
    sessions.close_session(session_id, "2026-11-05 08:10:00", 40, SESSION_COMPLETED)
    record = sessions.get(session_id)
    assert record is not None
    assert record.start_time == "2026-11-05 08:00:00"
    assert record.end_time == "2026-11-05 08:10:00"
    assert record.duration_seconds == pytest.approx(40)
    assert record.status == SESSION_COMPLETED
    database.close()


def test_posture_and_sedentary_events_belong_to_the_session(tmp_path):
    database = _database(tmp_path)
    session_id = SessionRepository(database).insert_running("2026-11-05 08:00:00", "2026-11-05 08:00:00")
    posture_id = PostureEventRepository(database).insert(
        session_id, PART_HEAD, EVENT_ABNORMAL_STARTED, "2026-11-05 08:01:00", 0.21
    )
    sedentary_id = SedentaryEventRepository(database).insert(session_id, "2026-11-05 08:02:00", 2700)
    posture = PostureEventRepository(database).list_for_session(session_id)
    sedentary = SedentaryEventRepository(database).list_for_session(session_id)
    assert posture[0].id == posture_id
    assert posture[0].session_id == session_id
    assert posture[0].value == pytest.approx(0.21)
    assert sedentary[0].id == sedentary_id
    assert sedentary[0].session_id == session_id
    assert sedentary[0].accumulated_seconds == pytest.approx(2700)
    database.close()


def test_foreign_key_rejects_unknown_session(tmp_path):
    database = _database(tmp_path)
    with pytest.raises(sqlite3.IntegrityError):
        PostureEventRepository(database).insert(999, PART_HEAD, EVENT_ABNORMAL_STARTED, "2026-11-05 08:00:00", None)
    database.rollback()
    with pytest.raises(sqlite3.IntegrityError):
        SedentaryEventRepository(database).insert(999, "2026-11-05 08:00:00", 1)
    database.close()


def test_parameterized_query_keeps_special_text(tmp_path):
    database = _database(tmp_path)
    tricky = "2026-11-05 08:00:00'; DROP TABLE monitor_sessions;--"
    session_id = SessionRepository(database).insert_running(tricky, tricky)
    record = SessionRepository(database).get(session_id)
    assert record is not None
    assert record.start_time == tricky
    tables = database.connection().execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'monitor_sessions'"
    ).fetchone()
    assert tables is not None
    database.close()


def test_connection_can_be_closed(tmp_path):
    database = _database(tmp_path)
    conn = database.connection()
    database.close()
    with pytest.raises(sqlite3.ProgrammingError):
        conn.execute("SELECT 1")


def test_reopening_keeps_existing_rows(tmp_path):
    path = tmp_path / "keep.db"
    first = Database(path)
    session_id = SessionRepository(first).insert_running("2026-11-01 09:00:00", "2026-11-01 09:00:00")
    first.close()
    second = Database(path)
    second.connection()
    record = SessionRepository(second).get(session_id)
    assert record is not None
    assert record.start_time == "2026-11-01 09:00:00"
    second.close()


def test_write_failure_does_not_escape_or_stop_the_worker(tmp_path, qapp):
    database = _database(tmp_path)
    clock = {"t": 0.0}
    recorder = _recorder(database, clock)

    def _boom(*args, **kwargs):
        raise sqlite3.OperationalError("readonly")

    recorder._sessions.insert_running = _boom
    recorder.begin_session()
    assert recorder.session_id is None

    worker = _HoldWorker()
    window = MainWindow(worker_factory=lambda: worker, history=_ExplodingHistory(), beep=lambda: False)
    window.page.start_button.click()
    assert window.session.phase == "running"
    assert worker.isRunning() is True
    window.session._on_posture(_sample(TRACK_ABNORMAL, TRACK_NORMAL))
    window.page.pause_button.click()
    window.page.stop_button.click()
    assert worker.isRunning() is False
    window.close()


def test_monitoring_session_excludes_pause_and_keeps_old_rows(tmp_path, qapp):
    database = _database(tmp_path)
    clock = {"t": 100.0}
    recorder = _recorder(database, clock)
    window = MainWindow(worker_factory=_HoldWorker, history=recorder, beep=lambda: False)
    window.page.start_button.click()
    first_id = recorder.session_id
    clock["t"] = 110
    window.page.pause_button.click()
    clock["t"] = 180
    window.page.start_button.click()
    clock["t"] = 184
    window.page.stop_button.click()

    window.page.start_button.click()
    second_id = recorder.session_id
    clock["t"] = 190
    window.page.stop_button.click()
    window.close()

    first = SessionRepository(database).get(first_id)
    second = SessionRepository(database).get(second_id)
    assert first.duration_seconds == pytest.approx(14)
    assert first.status == SESSION_COMPLETED
    assert first.end_time == "2026-11-05 08:00:00"
    assert second.id != first.id
    assert second.duration_seconds == pytest.approx(6)
    assert StatisticsRepository(database).summary().session_count == 2


def test_posture_transitions_are_recorded_once(tmp_path):
    database = _database(tmp_path)
    clock = {"t": 0.0}
    recorder = _recorder(database, clock)
    recorder.begin_session()
    session_id = recorder.session_id
    _observe(recorder, _sample(TRACK_UNKNOWN, TRACK_UNKNOWN))
    _observe(recorder, _sample("SUSPECTED", "SUSPECTED"))
    assert PostureEventRepository(database).list_for_session(session_id) == []

    _observe(recorder, _sample(TRACK_ABNORMAL, TRACK_NORMAL))
    _observe(recorder, _sample(TRACK_ABNORMAL, TRACK_NORMAL))
    _observe(recorder, _sample(TRACK_NORMAL, TRACK_ABNORMAL, torso_value=18))
    _observe(recorder, _sample(TRACK_NORMAL, TRACK_ABNORMAL, torso_value=18))
    _observe(recorder, _sample(TRACK_NORMAL, TRACK_NORMAL))
    events = PostureEventRepository(database).list_for_session(session_id)
    assert [(item.body_part, item.event_type) for item in events] == [
        (PART_HEAD, EVENT_ABNORMAL_STARTED),
        (PART_HEAD, EVENT_RECOVERED),
        (PART_TORSO, EVENT_ABNORMAL_STARTED),
        (PART_TORSO, EVENT_RECOVERED),
    ]
    assert events[0].value == pytest.approx(0.2)
    assert events[2].value == pytest.approx(18)


def test_unknown_after_abnormal_does_not_count_as_recovery(tmp_path):
    database = _database(tmp_path)
    recorder = _recorder(database, {"t": 1.0})
    recorder.begin_session()
    _observe(recorder, _sample(TRACK_ABNORMAL, TRACK_NORMAL))
    _observe(recorder, _sample(TRACK_UNKNOWN, TRACK_NORMAL))
    events = PostureEventRepository(database).list_for_session(recorder.session_id)
    assert [item.event_type for item in events] == [EVENT_ABNORMAL_STARTED]


def test_pause_does_not_turn_a_reset_into_recovery(tmp_path, qapp):
    database = _database(tmp_path)
    recorder = _recorder(database, {"t": 0.0})
    window = MainWindow(worker_factory=_HoldWorker, history=recorder, database=database, beep=lambda: False)
    window.page.start_button.click()
    window.session._on_posture(_sample(TRACK_ABNORMAL, TRACK_NORMAL))
    window.page.pause_button.click()
    events = PostureEventRepository(database).list_for_session(recorder.session_id)
    assert [item.event_type for item in events] == [EVENT_ABNORMAL_STARTED]
    window.close()


def test_sedentary_event_is_stored_once_and_kept(tmp_path):
    database = _database(tmp_path)
    recorder = _recorder(database, {"t": 0.0})
    recorder.begin_session()
    recorder.record_sedentary(SimpleNamespace(elapsed_seconds=2700))
    assert len(SedentaryEventRepository(database).list_for_session(recorder.session_id)) == 1
    recorder.finish_session(SESSION_COMPLETED)
    assert len(SedentaryEventRepository(database).list_for_session(1)) == 1


def test_interrupted_session_is_not_marked_completed(tmp_path):
    database = _database(tmp_path)
    clock = {"t": 5.0}
    recorder = _recorder(database, clock)
    recorder.begin_session()
    session_id = recorder.session_id
    clock["t"] = 9
    recorder.finish_session(SESSION_INTERRUPTED)
    record = SessionRepository(database).get(session_id)
    assert record.status == SESSION_INTERRUPTED
    assert record.end_time is None
    assert record.duration_seconds == pytest.approx(4)

    abandoned = Database(tmp_path / "abandoned.db")
    running = _recorder(abandoned, {"t": 0.0})
    running.begin_session()
    running_id = running.session_id
    SessionRepository(abandoned).update_duration(running_id, 7)
    abandoned.close()
    reopened = Database(tmp_path / "abandoned.db")
    HistoryRecorder(reopened, clock=lambda: 0.0, now=lambda: "2026-11-06 00:00:00")
    recovered = SessionRepository(reopened).get(running_id)
    assert recovered.status == SESSION_INTERRUPTED
    assert recovered.duration_seconds == pytest.approx(7)
    assert recovered.end_time is None


def test_summary_is_empty_without_rows(tmp_path):
    summary = StatisticsRepository(_database(tmp_path)).summary()
    assert summary.session_count == 0
    assert summary.duration_seconds == 0
    assert summary.head_abnormal_count == 0
    assert summary.torso_abnormal_count == 0
    assert summary.sedentary_count == 0
    assert summary.recent == ()
    assert summary.daily_durations == ()
    assert summary.daily_posture == ()
    assert summary.error == ""


def test_summary_matches_saved_rows_and_recent_order(tmp_path):
    database = _database(tmp_path)
    sessions = SessionRepository(database)
    posture = PostureEventRepository(database)
    sedentary = SedentaryEventRepository(database)
    ids = []
    for index in range(12):
        day = "2026-11-03" if index < 6 else "2026-11-04"
        session_id = sessions.insert_running(f"{day} 09:{index:02d}:00", f"{day} 09:{index:02d}:00")
        sessions.close_session(session_id, f"{day} 10:{index:02d}:00", 10 + index, SESSION_COMPLETED)
        ids.append(session_id)
    posture.insert(ids[0], PART_HEAD, EVENT_ABNORMAL_STARTED, "2026-11-03 09:10:00", 0.2)
    posture.insert(ids[0], PART_HEAD, EVENT_RECOVERED, "2026-11-03 09:11:00", 0.1)
    posture.insert(ids[7], PART_TORSO, EVENT_ABNORMAL_STARTED, "2026-11-04 09:10:00", 20)
    sedentary.insert(ids[1], "2026-11-03 09:20:00", 100)
    sedentary.insert(ids[8], "2026-11-04 09:20:00", 200)

    summary = StatisticsRepository(database).summary()
    assert summary.session_count == 12
    assert summary.duration_seconds == pytest.approx(sum(range(10, 22)))
    assert summary.head_abnormal_count == 1
    assert summary.torso_abnormal_count == 1
    assert summary.sedentary_count == 2
    assert [item.id for item in summary.recent] == list(reversed(ids[-10:]))
    assert [item.day for item in summary.daily_durations] == ["2026-11-03", "2026-11-04"]
    assert summary.daily_durations[0].duration_seconds == pytest.approx(sum(range(10, 16)))
    assert [(item.day, item.head_count, item.torso_count) for item in summary.daily_posture] == [
        ("2026-11-03", 1, 0),
        ("2026-11-04", 0, 1),
    ]


def test_charts_use_existing_days_only():
    database_summary = StatisticsRepository
    assert database_summary is not None
    from database.models import DailyDuration, DailyPostureCounts, HistorySummary

    summary = HistorySummary(
        1,
        90,
        1,
        2,
        0,
        (),
        (DailyDuration("2026-11-05", 90),),
        (DailyPostureCounts("2026-11-05", 1, 2),),
    )
    figure = Figure()
    duration_axis = figure.add_subplot(211)
    posture_axis = figure.add_subplot(212)
    draw_duration_chart(duration_axis, summary)
    draw_posture_chart(posture_axis, summary)
    assert duration_axis.get_title() == "每日监测时长"
    assert duration_axis.get_ylabel() == "监测时长（秒）"
    assert duration_axis.get_xlabel() == "日期"
    assert [patch.get_height() for patch in duration_axis.patches] == [90]
    assert posture_axis.get_title() == "每日异常事件"
    assert posture_axis.get_ylabel() == "异常次数（次）"
    assert sorted(patch.get_height() for patch in posture_axis.patches) == [1, 2]

    empty = HistorySummary(0, 0, 0, 0, 0, (), (), ())
    empty_axis = figure.add_subplot(111)
    draw_duration_chart(empty_axis, empty)
    assert list(empty_axis.patches) == []


def test_stats_page_shows_empty_state_and_saved_values(tmp_path, qapp):
    database = _database(tmp_path)
    page = StatsPage(database)
    assert page.empty_label.isHidden() is False
    assert page.empty_label.text() == EMPTY_TEXT
    assert page.canvas.isHidden() is True

    sessions = SessionRepository(database)
    session_id = sessions.insert_running("2026-11-05 08:00:00", "2026-11-05 08:00:00")
    sessions.close_session(session_id, "2026-11-05 08:01:05", 65, SESSION_COMPLETED)
    PostureEventRepository(database).insert(
        session_id, PART_HEAD, EVENT_ABNORMAL_STARTED, "2026-11-05 08:00:30", 0.2
    )
    SedentaryEventRepository(database).insert(session_id, "2026-11-05 08:00:40", 30)
    page.reload()
    assert _wait_until(lambda: page.session_count.text() == "1")
    assert page.duration_total.text() == "00:01:05"
    assert page.head_count.text() == "1"
    assert page.torso_count.text() == "0"
    assert page.sedentary_count.text() == "1"
    assert page.table.rowCount() == 1
    assert page.table.item(0, 0).text() == "2026-11-05 08:00:00"
    assert page.table.item(0, 2).text() == "00:01:05"
    assert page.table.item(0, 3).text() == "已完成"
    assert page.canvas.isHidden() is False
    assert page.empty_label.isHidden() is True
    page.shutdown()


def test_stats_page_reports_query_failure(tmp_path, qapp):
    database = _database(tmp_path)
    database.connection()
    database.close()
    database.path.unlink()
    database.path.mkdir()
    page = StatsPage(database)
    page.reload()
    assert _wait_until(lambda: page.error_label.isHidden() is False)
    assert ERROR_TEXT in page.error_label.text() or "统计数据读取失败" in page.error_label.text()
    page.shutdown()


def test_stats_page_can_be_opened_without_disturbing_monitor(tmp_path, qapp):
    database = _database(tmp_path)
    clock = {"t": 0.0}
    recorder = _recorder(database, clock)
    window = MainWindow(worker_factory=_HoldWorker, history=recorder, database=database, beep=lambda: False)
    window.show()
    window.page.start_button.click()
    clock["t"] = 3
    window.show_stats()
    assert _wait_until(lambda: window.stats_page.session_count.text() == "1")
    assert window.stack.currentWidget() is window.stats_page
    window.show_monitor()
    assert window.stack.currentWidget() is window.page
    assert window.session.phase == "running"
    assert window.page.start_button.isEnabled() is False
    window.close()


def test_duration_format_never_goes_negative():
    assert format_duration(65) == "00:01:05"
    assert format_duration(-4) == "00:00:00"
    assert format_duration(float("nan")) == "00:00:00"


def _wait_until(predicate, timeout_ms: int = 2000) -> bool:
    elapsed = 0
    while elapsed < timeout_ms:
        QTest.qWait(20)
        elapsed += 20
        if predicate():
            return True
    return False
