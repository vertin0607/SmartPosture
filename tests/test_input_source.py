"""画面来源测试。使用临时视频和图片，不打开真实摄像头。"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from services.input_source import SOURCE_FILE, InputSource  # noqa: E402
from services.monitor_worker import OpenCvCapture  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.monitor_session import SESSION_IDLE  # noqa: E402


def _write_video(path: Path, frames: int = 6, fps: float = 10.0) -> None:
    writer = cv2.VideoWriter(
        str(path),
        cv2.VideoWriter_fourcc(*"mp4v"),
        fps,
        (64, 48),
    )
    assert writer.isOpened()
    for index in range(frames):
        frame = np.full((48, 64, 3), index * 20, dtype=np.uint8)
        writer.write(frame)
    writer.release()


def _wait_until(predicate, timeout_ms: int = 8000) -> bool:
    elapsed = 0
    while elapsed < timeout_ms:
        QTest.qWait(30)
        elapsed += 30
        if predicate():
            return True
    return False


def test_video_file_can_be_opened_and_reaches_the_end(tmp_path):
    path = tmp_path / "clip.mp4"
    _write_video(path)
    capture = OpenCvCapture(source=InputSource(SOURCE_FILE, path=str(path)))
    try:
        assert capture.open() is True
        assert capture.live is False
        seen = 0
        while True:
            frame = capture.read()
            if frame is None:
                break
            seen += 1
            assert frame.shape[0] == 48
        assert seen == 6
        assert capture.ended is True
    finally:
        capture.release()


def test_chinese_video_path_can_be_opened(tmp_path):
    original = tmp_path / "clip.mp4"
    _write_video(original, frames=2)
    chinese = tmp_path / "侧面视频.mp4"
    chinese.write_bytes(original.read_bytes())
    capture = OpenCvCapture(source=InputSource(SOURCE_FILE, path=str(chinese)))
    try:
        assert capture.open() is True
        assert capture.read() is not None
    finally:
        capture.release()


def test_image_file_repeats_the_same_frame(tmp_path):
    path = tmp_path / "still.png"
    frame = np.full((32, 40, 3), 80, dtype=np.uint8)
    cv2.imencode(".png", frame)[1].tofile(path)
    capture = OpenCvCapture(source=InputSource(SOURCE_FILE, path=str(path)))
    try:
        assert capture.open() is True
        first = capture.read()
        second = capture.read()
        assert first is not None and second is not None
        assert first.shape == (32, 40, 3)
        assert capture.ended is False
    finally:
        capture.release()


def test_missing_file_does_not_start_monitoring(qapp):
    window = MainWindow()
    try:
        window.page.source_box.setCurrentIndex(2)
        window.page.start_button.click()
        assert window.session.phase == SESSION_IDLE
        assert window.page.video.notice_text() == "请先选择视频或图片文件。"
        assert window.session.worker is None
    finally:
        window.close()


def test_video_playback_finishes_the_session(qapp, tmp_path):
    path = tmp_path / "clip.mp4"
    _write_video(path, frames=4, fps=20.0)
    window = MainWindow(beep=lambda: False)
    try:
        window.page.source_box.setCurrentIndex(2)
        window.page.file_path.setText(str(path))
        window.page.start_button.click()
        assert _wait_until(lambda: window.session.phase == SESSION_IDLE)
        assert window.page.video.notice_text() == "视频已播放结束。"
    finally:
        window.close()
