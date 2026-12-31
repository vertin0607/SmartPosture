"""颈部活动界面测试。不打开摄像头，也不要求文字版动作步骤。"""

import cv2

from PySide6.QtWidgets import QApplication

from config.settings import NECK_EXERCISE_VIDEO
from ui.main_window import MainWindow
from ui.monitor_session import SESSION_RUNNING
from ui.widgets.neck_exercise_panel import SAFETY_TEXT, NeckExercisePanel


def test_panel_shows_video_controls_without_text_steps(qapp):
    panel = NeckExercisePanel()
    assert panel.status_label.text() == "未开始"
    assert panel.safety_label.text() == SAFETY_TEXT
    assert panel.completion_label.isHidden() is True
    assert panel.start_button.isEnabled() is True
    assert panel.pause_button.isEnabled() is False
    assert panel.resume_button.isEnabled() is False
    assert panel.stop_button.isEnabled() is False
    assert not hasattr(panel, "instruction_label")
    assert not hasattr(panel, "skip_button")
    panel.deleteLater()
    qapp.processEvents()


def test_buttons_follow_video_playback_state(qapp):
    panel = NeckExercisePanel()
    panel.mark_playing()
    assert panel.status_label.text() == "进行中"
    assert panel.pause_button.isEnabled() is True
    assert panel.start_button.isEnabled() is False

    panel.mark_paused()
    assert panel.status_label.text() == "已暂停"
    assert panel.resume_button.isEnabled() is True
    assert panel.pause_button.isEnabled() is False

    panel.mark_playing()
    panel.mark_completed()
    assert panel.status_label.text() == "已完成"
    assert panel.completion_label.isHidden() is False
    assert panel.start_button.isEnabled() is True
    assert panel.stop_button.isEnabled() is False

    panel.mark_idle()
    assert panel.status_label.text() == "未开始"
    assert panel.completion_label.isHidden() is True
    panel.deleteLater()
    qapp.processEvents()


def test_neck_video_plays_in_monitor_box_without_opening_camera(qapp):
    """颈部活动视频出现在监测框，不打开摄像头，也不改监测状态。"""
    opened = []
    original = cv2.VideoCapture

    def _reject_camera(*args, **kwargs):
        opened.append(args)
        raise AssertionError("颈部活动不应打开摄像头。")

    cv2.VideoCapture = _reject_camera
    window = MainWindow(worker_factory=None)
    try:
        assert NECK_EXERCISE_VIDEO.is_file()
        panel = window.page.neck_panel
        assert panel.status_label.text() == "未开始"
        panel.start_button.click()
        assert panel.status_label.text() == "进行中"
        assert window.page.video.guide_active() is True
        assert window.session.phase != SESSION_RUNNING

        panel.pause_button.click()
        assert panel.status_label.text() == "已暂停"
        panel.resume_button.click()
        assert panel.status_label.text() == "进行中"
        panel.stop_button.click()
        assert panel.status_label.text() == "未开始"
        assert window.page.video.guide_active() is False

        window.page.start_button.click()
        assert window.session.phase == SESSION_RUNNING
        panel.start_button.click()
        assert panel.status_label.text() == "进行中"
        assert window.page.video.guide_active() is True
        assert window.session.phase == SESSION_RUNNING
        panel.stop_button.click()
        assert window.session.phase == SESSION_RUNNING
    finally:
        cv2.VideoCapture = original
        window.close()
        QApplication.processEvents()
    assert opened == []
