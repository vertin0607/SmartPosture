"""主窗口和显示适配测试。不打开摄像头，也不播放声音。"""

import sys
import threading
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PySide6.QtGui import QImage, qBlue, qGreen, qRed  # noqa: E402

from config.settings import (  # noqa: E402
    HEAD_REMINDER_COOLDOWN_SECONDS,
    TORSO_REMINDER_COOLDOWN_SECONDS,
)
from core.posture_analyzer import PostureIndicator  # noqa: E402
from core.posture_state_machine import (  # noqa: E402
    STATUS_LABELS,
    TRACK_ABNORMAL,
    TRACK_NORMAL,
    TRACK_SUSPECTED,
    TRACK_UNKNOWN,
    ChannelState,
    PostureTracking,
)
from services.reminder_service import ReminderService  # noqa: E402
from services.sedentary_service import SEDENTARY_MESSAGE, SedentaryService  # noqa: E402
from ui.display_model import STATUS_COLORS, format_metric  # noqa: E402
from ui.frame_convert import bgr_to_qimage, fitted_size  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.monitor_session import SESSION_IDLE, SESSION_PAUSED, SESSION_RUNNING  # noqa: E402
from ui.preview_notices import (  # noqa: E402
    NOTICE_INSUFFICIENT_LANDMARKS,
    NOTICE_NO_PERSON,
    NOTICE_NOT_STARTED,
    NOTICE_PAUSED,
    NOTICE_WORKER_PENDING,
)


def _channel(name: str, status: str, elapsed: float = 0.0) -> ChannelState:
    return ChannelState(
        name=name,
        status=status,
        sustained=status == TRACK_ABNORMAL,
        started_at=None,
        elapsed_seconds=elapsed,
        remaining_seconds=None,
        last_valid_time=None,
        invalid_reason="",
    )


def _indicator(name: str, value, unit: str, valid: bool = True) -> PostureIndicator:
    return PostureIndicator(name, value, unit, "", valid, "" if valid else "指标无效", ())


def _tracking(head: str, torso: str, head_elapsed: float = 0.0, torso_elapsed: float = 0.0):
    return PostureTracking(
        _channel("head", head, head_elapsed),
        _channel("torso", torso, torso_elapsed),
    )


class _FakeWorker:
    def __init__(self):
        self.stopped = False
        self.waited = False

    def stop(self) -> None:
        self.stopped = True

    def wait(self) -> bool:
        self.waited = True
        return True


def test_main_window_can_be_created(qapp):
    """主窗口可以创建，并处于未启动状态。"""
    window = MainWindow()
    assert window.windowTitle() == "SmartPosture"
    assert window.session.phase == SESSION_IDLE
    assert window.page.session_status.text() == "未启动"
    assert window.page.video.notice_text() == NOTICE_NOT_STARTED
    window.close()


def test_main_components_exist(qapp):
    """顶栏、视频区、两张卡片、按钮和提醒开关都在。"""
    window = MainWindow()
    assert window.page.video.minimumWidth() >= 480
    assert window.page.video.minimumHeight() >= 270
    assert window.page.head_card.status_text() == "尚未监测"
    assert window.page.torso_card.status_text() == "尚未监测"
    assert window.page.start_button.text() == "开始监测"
    assert window.page.pause_button.text() == "暂停监测"
    assert window.page.stop_button.text() == "停止监测"
    assert window.page.head_reminder.text() == "头部提醒"
    assert window.page.torso_reminder.text() == "躯干提醒"
    subtitle = window.page.findChild(type(window.page.session_status), "subtitle")
    assert subtitle is not None
    assert subtitle.text() == "智能坐姿监测与健康提醒系统"
    window.close()


def test_four_posture_statuses_are_shown_with_text_and_color(qapp):
    """四种状态同时显示中文和对应颜色，累计时间使用状态机给出的秒数。"""
    window = MainWindow()
    cases = (
        (TRACK_NORMAL, 0.0, "—"),
        (TRACK_SUSPECTED, 2.5, "2.5 秒"),
        (TRACK_ABNORMAL, 5.0, "5.0 秒"),
        (TRACK_UNKNOWN, 9.0, "—"),
    )
    for status, elapsed, elapsed_text in cases:
        window.session.present(
            _tracking(status, status, elapsed, elapsed),
            _indicator("head", 44.0, "度"),
            _indicator("torso", 16.5, "度"),
        )
        for card in (window.page.head_card, window.page.torso_card):
            assert card.status_text() == STATUS_LABELS[status]
            assert card.status_code() == status
            assert card.status_color() == STATUS_COLORS[status]
            assert card.elapsed_text() == elapsed_text
        assert window.page.head_card.metric_text() == "44.00 度"
        assert window.page.torso_card.metric_text() == "16.50 度"
    window.close()


def test_invalid_indicator_is_not_shown_as_number(qapp):
    """无效指标和空值都显示占位符。"""
    invalid = _indicator("head", 9.87, "度", valid=False)
    missing = _indicator("torso", None, "度", valid=True)
    assert format_metric(invalid) == "—"
    assert format_metric(missing) == "—"
    assert format_metric(None) == "—"
    window = MainWindow()
    window.session.present(_tracking(TRACK_UNKNOWN, TRACK_UNKNOWN), invalid, missing)
    assert "9.87" not in window.page.head_card.metric_text()
    assert window.page.head_card.metric_text() == "—"
    assert window.page.torso_card.metric_text() == "—"
    window.close()


def test_start_pause_stop_change_session_state(qapp):
    """未接入工作线程时，开始、暂停、停止只改变界面状态，不打开摄像头。"""
    window = MainWindow(worker_factory=None)
    opened = []
    original = cv2.VideoCapture

    def _reject_camera(*args, **kwargs):
        opened.append(args)
        raise AssertionError("界面不应打开摄像头。")

    cv2.VideoCapture = _reject_camera
    threads_before = {item.name for item in threading.enumerate()}
    try:
        assert window.page.pause_button.isEnabled() is False
        assert window.page.stop_button.isEnabled() is False
        window.page.start_button.click()
        assert window.session.phase == SESSION_RUNNING
        assert window.page.session_status.text() == "监测中"
        assert window.page.start_button.isEnabled() is False
        assert window.page.pause_button.isEnabled() is True
        assert window.page.video.notice_text() == NOTICE_WORKER_PENDING

        window.page.pause_button.click()
        assert window.session.phase == SESSION_PAUSED
        assert window.page.session_status.text() == "已暂停"
        assert window.page.start_button.isEnabled() is True
        assert window.page.pause_button.isEnabled() is False
        assert window.page.stop_button.isEnabled() is True
        assert window.page.video.notice_text() == NOTICE_PAUSED

        window.page.start_button.click()
        assert window.session.phase == SESSION_RUNNING
        window.page.stop_button.click()
        assert window.session.phase == SESSION_IDLE
        assert window.page.session_status.text() == "未启动"
        assert window.page.video.notice_text() == NOTICE_NOT_STARTED
        assert window.page.head_card.status_text() == "尚未监测"
    finally:
        cv2.VideoCapture = original
    assert opened == []
    assert {item.name for item in threading.enumerate()} == threads_before
    assert window.session.worker is None
    window.close()


def test_preview_notices_can_be_shown(qapp):
    """未检测到人体和关键点不足时显示指定说明。"""
    window = MainWindow()
    window.session.present_notice(NOTICE_NO_PERSON)
    assert window.page.video.notice_text() == NOTICE_NO_PERSON
    window.session.present_notice(NOTICE_INSUFFICIENT_LANDMARKS)
    assert window.page.video.notice_text() == NOTICE_INSUFFICIENT_LANDMARKS
    image = QImage(40, 20, QImage.Format.Format_RGB888)
    image.fill(0x3366CC)
    window.session.present_frame(image)
    assert window.page.video.has_frame() is True
    window.close()


def test_close_releases_attached_worker(qapp):
    """关闭窗口时执行停止和等待。当前没有真实工作线程。"""
    window = MainWindow()
    worker = _FakeWorker()
    window.session.attach_worker(worker)
    window.page.start_button.click()
    window.close()
    assert worker.stopped is True
    assert worker.waited is True
    assert window.session.worker is None
    assert window.session.shut_down is True
    assert window.session.phase == SESSION_IDLE
    window.close()
    assert worker.stopped is True


def test_reminder_switches_gate_playback_without_overriding_cooldown(qapp):
    """开关能挡住播放，但不能把冷却期中的提醒改成允许。"""
    window = MainWindow()
    assert window.page.head_cooldown.text() == f"冷却时间：{int(HEAD_REMINDER_COOLDOWN_SECONDS)} 秒"
    assert window.page.torso_cooldown.text() == f"冷却时间：{int(TORSO_REMINDER_COOLDOWN_SECONDS)} 秒"
    service = ReminderService()
    first = service.update(_tracking(TRACK_ABNORMAL, TRACK_ABNORMAL), 0.0)
    assert window.session.would_play(first.head) is True
    assert window.session.would_play(first.torso) is True

    window.page.head_reminder.setChecked(False)
    window.page.torso_reminder.setChecked(False)
    assert window.session.preferences.head_enabled is False
    assert window.session.preferences.torso_enabled is False
    assert window.session.would_play(first.head) is False
    assert window.session.would_play(first.torso) is False

    window.page.head_reminder.setChecked(True)
    blocked = service.update(_tracking(TRACK_ABNORMAL, TRACK_NORMAL), 10.0)
    assert blocked.head.allowed is False
    assert window.session.would_play(blocked.head) is False
    window.close()


def test_sedentary_panel_shows_service_values_and_switch_blocks_sound(qapp):
    """久坐区域显示服务给出的时间。关闭开关时不播放久坐提示音。"""
    played = []

    def beep():
        played.append("beep")
        return True

    window = MainWindow(worker_factory=None, beep=beep)
    service = SedentaryService(interval_seconds=100)
    service.start()
    service.update(True, 0)
    snapshot = service.update(True, 65)
    window.session.sedentary_changed.connect(window.page.apply_sedentary)
    window.page.apply_sedentary(snapshot)
    assert window.page.sedentary_panel.elapsed_label.text() == "00:01:05"
    assert window.page.sedentary_panel.remaining_label.text() == "00:00:35"
    assert window.page.sedentary_panel.interval_label.text() == "00:01:40"
    assert window.page.sedentary_panel.status_label.text() == "正在累计"
    assert window.page.activity_button.text() == "我已活动，重新计时"
    assert window.page.sedentary_reminder.isChecked() is True

    triggered = SedentaryService(interval_seconds=10)
    triggered.start()
    triggered.update(True, 0)
    event = triggered.update(True, 10).event
    window.session._phase = "running"
    window.page.sedentary_reminder.setChecked(False)
    window.session._on_sedentary_alert(event)
    assert played == []
    window.page.sedentary_reminder.setChecked(True)
    window.session._on_sedentary_alert(event)
    assert played == ["beep"]
    window.page.apply_sedentary(triggered.snapshot())
    assert window.page.sedentary_panel.alert_label.text() == SEDENTARY_MESSAGE
    window.close()


def test_bgr_frame_converts_to_rgb_and_keeps_aspect_ratio():
    """BGR 像素不能按 RGB 显示，缩放时保持宽高比。"""
    frame = np.zeros((2, 3, 3), dtype=np.uint8)
    frame[0, 0] = (10, 20, 30)
    image = bgr_to_qimage(frame)
    color = image.pixel(0, 0)
    assert (qRed(color), qGreen(color), qBlue(color)) == (30, 20, 10)
    assert fitted_size(100, 50, 200, 200) == (200, 100)
    assert fitted_size(100, 50, 40, 40) == (40, 20)


def test_window_respects_minimum_size(qapp):
    """窗口可以缩小到设定的最小尺寸，视频区域仍保留最小尺寸。"""
    window = MainWindow()
    window.show()
    qapp.processEvents()
    window.resize(1200, 800)
    qapp.processEvents()
    assert window.page.video.width() >= 480
    assert window.page.video.height() >= 270
    window.resize(880, 600)
    qapp.processEvents()
    assert window.width() >= 880
    assert window.height() >= 600
    window.close()
