"""主流程整合测试。使用临时数据库和模拟摄像头，不打开真实设备。"""

import sqlite3

import pytest
from PySide6.QtCore import QThread
from PySide6.QtWidgets import QApplication, QScrollArea

from database.db_manager import Database
from database.models import SESSION_COMPLETED, SESSION_INTERRUPTED
from database.repositories import SessionRepository
from services.history_recorder import HistoryRecorder
from tests.test_database import _ExplodingHistory, _HoldWorker, _sample
from tests.test_monitor_worker import FakeCamera, FakeDetector, _wait_until, _worker
from ui.main_window import MainWindow


class _Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def _window(tmp_path, worker_factory, clock=None, name="integration.db"):
    database = Database(tmp_path / name)
    history = HistoryRecorder(database, clock=clock or _Clock())
    window = MainWindow(
        worker_factory=worker_factory,
        history=history,
        database=database,
        beep=lambda: False,
    )
    return window, database


def test_window_opens_switches_pages_and_closes(qapp):
    window = MainWindow(worker_factory=None)
    assert window.windowTitle() == "SmartPosture"
    assert window.history_notice.isHidden()
    window.show_stats()
    assert window.stack.currentWidget() is window.stats_page
    window.show_monitor()
    assert window.stack.currentWidget() is window.page
    assert window.stats_page.findChild(QScrollArea, "statsScroll") is not None
    window.close()
    assert window.session.shut_down is True
    assert window.session.worker is None


def test_monitoring_session_is_written_with_pause_excluded(qapp, tmp_path):
    clock = _Clock()
    window, database = _window(tmp_path, _HoldWorker, clock)
    page = window.page
    try:
        page.start_button.click()
        clock.now = 110.0
        page.pause_button.click()
        clock.now = 180.0
        page.start_button.click()
        clock.now = 186.0
        page.stop_button.click()
    finally:
        window.close()
    record = SessionRepository(database).get(1)
    assert record is not None
    assert record.status == SESSION_COMPLETED
    assert record.duration_seconds == pytest.approx(16.0)
    assert window.session.phase == "idle"
    assert window.session.worker is None
    window.close()


def test_posture_and_sedentary_events_reach_the_stats_page(qapp, tmp_path):
    window, database = _window(tmp_path, _HoldWorker)
    window.page.start_button.click()
    window.session._on_posture(_sample("ABNORMAL", "ABNORMAL"))
    window.session._on_posture(_sample("ABNORMAL", "ABNORMAL"))
    window.session._on_posture(_sample("NORMAL", "NORMAL"))
    window.session._on_sedentary_alert(type("Event", (), {"elapsed_seconds": 2700.0})())
    window.page.stop_button.click()

    window.show_stats()
    loader = window.stats_page._loader
    assert loader is not None
    assert loader.wait(3000)
    QApplication.processEvents()
    page = window.stats_page
    assert page.session_count.text() == "1"
    assert page.head_count.text() == "1"
    assert page.torso_count.text() == "1"
    assert page.sedentary_count.text() == "1"
    assert page.table.rowCount() == 1
    assert page.canvas.isHidden() is False
    window.close()


def test_page_switch_and_neck_exercise_do_not_stop_monitoring(qapp, tmp_path):
    window, database = _window(tmp_path, _HoldWorker)
    window.page.start_button.click()
    sedentary_status = window.page.sedentary_panel.status_label.text()
    sedentary_elapsed = window.page.sedentary_panel.elapsed_label.text()
    head_status = window.page.head_card.status_text()
    window.show_stats()
    window.page.neck_panel.start_button.click()
    window.page.neck_panel.pause_button.click()
    window.page.neck_panel.resume_button.click()
    window.show_monitor()
    assert window.session.phase == "running"
    assert window.session.worker is not None
    assert window.page.sedentary_panel.status_label.text() == sedentary_status
    assert window.page.sedentary_panel.elapsed_label.text() == sedentary_elapsed
    assert window.page.head_card.status_text() == head_status
    assert window.page.neck_panel.status_label.text() == "进行中"
    assert window.page.video.guide_active() is True
    window.page.neck_panel.stop_button.click()
    assert window.session.phase == "running"
    window.page.stop_button.click()
    record = SessionRepository(database).get(1)
    assert record.status == SESSION_COMPLETED
    window.close()


def test_camera_open_failure_returns_to_idle_and_marks_session_interrupted(qapp, tmp_path):
    window, database = _window(
        tmp_path,
        lambda: _worker(FakeCamera(fail_open=True), FakeDetector()),
    )
    window.page.start_button.click()
    assert _wait_until(lambda: window.session.phase == "idle")
    assert window.session.worker is None
    assert window.page.start_button.isEnabled()
    record = SessionRepository(database).get(1)
    assert record.status == SESSION_INTERRUPTED
    window.close()


def test_closing_while_running_or_paused_stops_the_worker(qapp, tmp_path):
    window, database = _window(tmp_path, _HoldWorker, name="running.db")
    window.page.start_button.click()
    worker = window.session.worker
    window.close()
    assert worker.wait(3000)
    assert window.session.worker is None
    assert SessionRepository(database).get(1).status == SESSION_COMPLETED

    window, database = _window(tmp_path, _HoldWorker, name="paused.db")
    window.page.start_button.click()
    window.page.pause_button.click()
    worker = window.session.worker
    window.close()
    assert worker.wait(3000)
    assert SessionRepository(database).get(1).status == SESSION_COMPLETED


def test_repeated_start_and_stop_do_not_leave_a_worker(qapp, tmp_path):
    window, database = _window(tmp_path, _HoldWorker)
    for _ in range(3):
        window.page.start_button.click()
        window.page.stop_button.click()
        assert window.session.phase == "idle"
        assert window.session.worker is None
    records = [
        SessionRepository(database).get(index)
        for index in range(1, 4)
    ]
    assert [item.status for item in records] == [SESSION_COMPLETED] * 3
    window.close()


def test_database_open_failure_shows_a_notice_and_keeps_monitoring(qapp, monkeypatch):
    monkeypatch.setattr("ui.main_window._open_history", lambda logger: (None, None))
    window = MainWindow(worker_factory=None)
    assert window.history_notice.isHidden() is False
    assert "历史数据库不可用" in window.history_notice.text()
    window.page.start_button.click()
    assert window.session.phase == "running"
    window.page.stop_button.click()
    window.close()


def test_history_write_failure_does_not_stop_detection(qapp):
    window = MainWindow(
        worker_factory=_HoldWorker,
        history=_ExplodingHistory(),
        beep=lambda: False,
    )
    window.page.start_button.click()
    window.session._on_posture(_sample("ABNORMAL", "ABNORMAL"))
    assert window.session.phase == "running"
    assert window.page.head_card.status_text() == "持续前倾"
    window.page.stop_button.click()
    assert window.session.worker is None
    window.close()


def test_stats_query_uses_a_background_thread(qapp, tmp_path):
    window, _database = _window(tmp_path, None)
    window.show_stats()
    loader = window.stats_page._loader
    assert isinstance(loader, QThread)
    assert loader is not QThread.currentThread()
    assert loader.wait(3000)
    QApplication.processEvents()
    connection = sqlite3.connect(tmp_path / "integration.db")
    try:
        count = connection.execute("SELECT COUNT(*) FROM monitor_sessions").fetchone()[0]
    finally:
        connection.close()
    assert count == 0
    window.close()
