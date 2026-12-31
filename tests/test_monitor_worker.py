"""监测工作线程测试。使用注入的摄像头和检测器，不打开真实设备。"""

import queue
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import numpy as np  # noqa: E402
from PySide6.QtCore import QObject, QThread  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from core.pose_detector import PoseDetection  # noqa: E402
from core.posture_analyzer import PostureIndicator  # noqa: E402
from services.monitor_worker import MonitorWorker  # noqa: E402
from services.sedentary_service import SedentaryService  # noqa: E402
from services.reminder_service import HEAD_FORWARD, TORSO_FORWARD  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.monitor_session import SESSION_IDLE  # noqa: E402
from ui.preview_notices import NOTICE_NO_PERSON  # noqa: E402


class FakeCamera:
    def __init__(self, fail_open: bool = False):
        self.fail_open = fail_open
        self.opened = False
        self.released = False
        self._frames: queue.Queue = queue.Queue()
        self._camera_index = 0

    def open(self) -> bool:
        if self.fail_open:
            return False
        self.opened = True
        self.released = False
        return True

    def read(self):
        if self.released or not self.opened:
            return None
        try:
            return self._frames.get(timeout=0.02)
        except queue.Empty:
            return None

    def push(self, frame) -> None:
        self._frames.put(frame)

    def release(self) -> None:
        self.released = True
        self.opened = False


class FakeDetector:
    def __init__(self, detected: bool = False, fail_detect: bool = False):
        self.detected = detected
        self.fail_detect = fail_detect
        self.closed = False
        self.detect_threads: list[QThread] = []
        self.detect_count = 0

    def detect(self, frame):
        self.detect_count += 1
        self.detect_threads.append(QThread.currentThread())
        if self.fail_detect:
            raise RuntimeError("检测失败")
        return PoseDetection(detected=self.detected, landmarks=[])

    def draw(self, frame, detection):
        return frame

    def close(self) -> None:
        self.closed = True


class Sink(QObject):
    def __init__(self):
        super().__init__()
        self.samples = []
        self.threads = []
        self.reminders = []
        self.errors = []

    def add_sample(self, sample) -> None:
        self.samples.append(sample)
        self.threads.append(QThread.currentThread())

    def add_reminder(self, decision) -> None:
        self.reminders.append(decision)

    def add_error(self, text: str) -> None:
        self.errors.append(text)


def _frame():
    return np.zeros((24, 32, 3), dtype=np.uint8)


def _indicator(name: str, value: float, unit: str) -> PostureIndicator:
    return PostureIndicator(name, value, unit, "", True, "", ())


def _wait_until(predicate, timeout_ms: int = 2000) -> bool:
    elapsed = 0
    while elapsed < timeout_ms:
        QTest.qWait(20)
        elapsed += 20
        if predicate():
            return True
    return False


def _worker(camera: FakeCamera, detector: FakeDetector, clock=None) -> MonitorWorker:
    return MonitorWorker(
        camera_factory=lambda: camera,
        detector_factory=lambda: detector,
        clock=clock or (lambda: 0.0),
    )


def test_worker_module_does_not_touch_widgets():
    """工作线程模块不引用界面控件。"""
    source = Path(PROJECT_ROOT, "services", "monitor_worker.py").read_text(encoding="utf-8")
    assert "QWidget" not in source


def test_worker_starts_stops_and_releases_resources(qapp):
    """线程可以启动和停止，停止后关闭检测器并释放摄像头。"""
    camera = FakeCamera()
    detector = FakeDetector(detected=False)
    worker = _worker(camera, detector)
    sink = Sink()
    worker.posture_updated.connect(sink.add_sample)
    worker.start()
    camera.push(_frame())
    assert _wait_until(lambda: len(sink.samples) >= 1)
    assert sink.threads[0] is QThread.currentThread()
    assert detector.detect_threads[0] is not QThread.currentThread()
    worker.stop()
    assert worker.wait(3000) is True
    assert worker.isRunning() is False
    assert camera.released is True
    assert detector.closed is True
    assert sink.samples[0].caption == NOTICE_NO_PERSON
    assert sink.samples[0].tracking.head.status == "UNKNOWN"


def test_camera_open_failure_reports_error_and_releases(qapp):
    """摄像头打不开时报告错误，并释放已创建的资源。"""
    camera = FakeCamera(fail_open=True)
    detector = FakeDetector()
    worker = _worker(camera, detector)
    sink = Sink()
    worker.error_occurred.connect(sink.add_error)
    notices = []
    window = MainWindow(worker_factory=lambda: worker, beep=lambda: False)
    window.session.notice_changed.connect(notices.append)
    window.page.start_button.click()
    assert _wait_until(lambda: len(sink.errors) >= 1)
    assert "无法打开摄像头" in sink.errors[0]
    assert _wait_until(lambda: window.session.phase == SESSION_IDLE)
    assert window.page.start_button.isEnabled() is True
    assert any("无法打开摄像头" in text for text in notices)
    assert camera.released is True
    assert detector.closed is False
    assert detector.detect_count == 0
    window.close()


def test_detector_failure_releases_camera(qapp):
    """模型初始化失败时关闭已经打开的摄像头。"""
    camera = FakeCamera()

    def fail_detector():
        raise FileNotFoundError("未找到姿态模型文件：missing.task")

    worker = MonitorWorker(camera_factory=lambda: camera, detector_factory=fail_detector)
    sink = Sink()
    worker.error_occurred.connect(sink.add_error)
    worker.start()
    assert _wait_until(lambda: len(sink.errors) >= 1)
    assert worker.wait(3000) is True
    assert "未找到姿态模型文件" in sink.errors[0]
    assert camera.released is True


def test_posture_reaches_status_cards_without_direct_widget_access(qapp):
    """姿态结果经信号到达状态卡片，无法判断不会显示成正常。"""
    camera = FakeCamera()
    detector = FakeDetector(detected=True)
    clock = {"t": 0.0}
    worker = _worker(camera, detector, clock=lambda: clock["t"])

    def indicators(detection, width, height):
        if not detection.detected:
            return None, None, NOTICE_NO_PERSON
        return (
            _indicator("head", 44.0, "度"),
            _indicator("torso", 0.0, "度"),
            "",
        )

    worker._indicators = indicators
    window = MainWindow(worker_factory=lambda: worker, beep=lambda: False)
    window.page.start_button.click()
    camera.push(_frame())
    assert _wait_until(lambda: window.page.head_card.status_text() == "疑似前倾")
    assert window.page.head_card.metric_text() == "44.00 度"
    assert window.page.head_card.elapsed_text() == "0.0 秒"
    assert window.page.torso_card.status_text() == "正常"
    assert window.page.video.has_frame() is True
    detector.detected = False
    clock["t"] = 2.0
    camera.push(_frame())
    assert _wait_until(lambda: window.page.head_card.status_text() == "无法判断")
    assert window.page.head_card.metric_text() == "—"
    assert window.page.head_card.status_text() != "正常"
    window.close()
    assert camera.released is True
    assert detector.closed is True


def test_reminder_switch_blocks_only_its_channel(qapp):
    """关闭头部开关时不播放头部提醒，躯干开关仍然有效。"""
    camera = FakeCamera()
    detector = FakeDetector(detected=True)
    clock = {"t": 0.0}
    values = {"head": 44.0, "torso": 20.0}
    worker = _worker(camera, detector, clock=lambda: clock["t"])
    worker._indicators = lambda detection, width, height: (
        _indicator("head", values["head"], "度"),
        _indicator("torso", values["torso"], "度"),
        "",
    )
    played = []

    def beep():
        played.append("beep")
        return True

    window = MainWindow(worker_factory=lambda: worker, beep=beep)
    sink = Sink()
    worker.reminder_triggered.connect(sink.add_reminder)
    window.page.head_reminder.setChecked(False)
    window.page.start_button.click()
    camera.push(_frame())
    assert _wait_until(lambda: window.page.head_card.status_text() == "疑似前倾")
    assert _wait_until(lambda: played == ["beep"])
    assert "坐姿不太良好" in window.page.reminder_label.text()
    clock["t"] = 5.0
    camera.push(_frame())
    assert _wait_until(lambda: len(sink.reminders) >= 4)
    kinds = {item.kind for item in sink.reminders}
    assert kinds == {HEAD_FORWARD, TORSO_FORWARD}
    assert _wait_until(lambda: played == ["beep", "beep"])
    assert window.page.head_card.status_text() == "持续前倾"
    assert window.page.torso_card.status_text() == "持续前倾"
    assert "驼背" in window.page.reminder_label.text()
    clock["t"] = 6.0
    before = len(played)
    camera.push(_frame())
    QTest.qWait(150)
    assert len(played) == before
    window.close()


def test_pause_does_not_count_elapsed_time(qapp):
    """暂停期间时间跳跃不会被计入异常持续时间，也不播放提醒。"""
    camera = FakeCamera()
    detector = FakeDetector(detected=True)
    clock = {"t": 0.0}
    worker = _worker(camera, detector, clock=lambda: clock["t"])
    worker._indicators = lambda detection, width, height: (
        _indicator("head", 44.0, "度"),
        _indicator("torso", 0.0, "度"),
        "",
    )
    played = []
    window = MainWindow(worker_factory=lambda: worker, beep=lambda: played.append("beep") or True)
    window.page.start_button.click()
    camera.push(_frame())
    assert _wait_until(lambda: window.page.head_card.elapsed_text() == "0.0 秒")
    assert _wait_until(lambda: played == ["beep"])
    clock["t"] = 4.0
    camera.push(_frame())
    assert _wait_until(lambda: window.page.head_card.elapsed_text() == "4.0 秒")
    window.page.pause_button.click()
    assert window.session.phase == "paused"
    assert window.page.head_card.status_text() == "尚未监测"
    QTest.qWait(80)
    clock["t"] = 40.0
    camera.push(_frame())
    camera.push(_frame())
    QTest.qWait(200)
    assert played == ["beep"]
    assert window.page.head_card.status_text() == "尚未监测"
    window.page.start_button.click()
    assert window.session.phase == "running"
    QTest.qWait(80)
    camera.push(_frame())
    assert _wait_until(lambda: window.page.head_card.status_text() == "疑似前倾")
    assert window.page.head_card.elapsed_text() == "0.0 秒"
    assert _wait_until(lambda: played == ["beep", "beep"])
    assert "坐姿不太良好" in window.page.reminder_label.text()
    clock["t"] = 45.0
    camera.push(_frame())
    assert _wait_until(lambda: window.page.head_card.status_text() == "持续前倾")
    assert window.page.head_card.elapsed_text() == "5.0 秒"
    assert _wait_until(lambda: played == ["beep", "beep", "beep"])
    assert "驼背" in window.page.reminder_label.text()
    window.close()


def test_long_bad_posture_starts_continuous_alarm_until_recovered(qapp):
    """不标准坐姿持续到警报时间后开始连续提醒，恢复正常后停止。"""
    camera = FakeCamera()
    detector = FakeDetector(detected=True)
    clock = {"t": 0.0}
    values = {"head": 44.0}
    worker = _worker(camera, detector, clock=lambda: clock["t"])
    worker._indicators = lambda detection, width, height: (
        _indicator("head", values["head"], "度"),
        _indicator("torso", 0.0, "度"),
        "",
    )
    played = []
    window = MainWindow(worker_factory=lambda: worker, beep=lambda: played.append("beep") or True)
    window.page.start_button.click()
    camera.push(_frame())
    assert _wait_until(lambda: window.page.head_card.status_text() == "疑似前倾")
    clock["t"] = 15.0
    camera.push(_frame())
    assert _wait_until(lambda: window.page.head_card.status_text() == "持续前倾")
    assert _wait_until(lambda: window.session._alarm_timer.isActive())
    before = len(played)
    assert before >= 3
    values["head"] = 60.0
    clock["t"] = 16.0
    camera.push(_frame())
    assert _wait_until(lambda: window.page.head_card.status_text() == "正常")
    assert window.session._alarm_timer.isActive() is False
    window.close()


def test_stop_resets_state_and_read_failure_restores_ui(qapp):
    """停止后重新开始会从头累计；连续读帧失败时界面回到可再次开始的状态。"""
    camera = FakeCamera()
    detectors = []
    clock = {"t": 0.0}

    def factory():
        detector = FakeDetector(detected=True)
        detectors.append(detector)
        worker = _worker(camera, detector, clock=lambda: clock["t"])
        worker._indicators = lambda detection, width, height: (
            _indicator("head", 44.0, "度"),
            _indicator("torso", 0.0, "度"),
            "",
        )
        return worker

    window = MainWindow(worker_factory=factory, beep=lambda: True)
    try:
        window.page.start_button.click()
        camera.push(_frame())
        assert _wait_until(lambda: window.page.head_card.status_text() == "疑似前倾")
        clock["t"] = 5.0
        camera.push(_frame())
        assert _wait_until(lambda: window.page.head_card.status_text() == "持续前倾")
        window.page.stop_button.click()
        QTest.qWait(50)
        assert window.session.phase == SESSION_IDLE
        assert window.page.head_card.status_text() == "尚未监测"
        assert detectors[0].closed is True
        assert camera.released is True
        clock["t"] = 100.0
        window.page.start_button.click()
        camera.push(_frame())
        assert _wait_until(lambda: window.page.head_card.status_text() == "疑似前倾")
        assert window.page.head_card.elapsed_text() == "0.0 秒"
        window.page.stop_button.click()
        window.page.start_button.click()
        window.page.pause_button.click()
        window.page.start_button.click()
        window.page.stop_button.click()
        QTest.qWait(50)
        assert window.session.phase == SESSION_IDLE
        assert camera.released is True

        def empty_read():
            return None

        camera.read = empty_read  # type: ignore[method-assign]
        window.page.start_button.click()
        assert _wait_until(
            lambda: "读取画面失败" in window.page.video.notice_text(),
            timeout_ms=3000,
        )
        assert _wait_until(lambda: window.session.phase == SESSION_IDLE)
        assert window.page.start_button.isEnabled() is True
    finally:
        window.close()
        QTest.qWait(50)


def test_worker_counts_sedentary_time_only_while_person_is_present(qapp):
    """工作线程按是否检测到人体累计久坐，关键点是否有效不参与这个判断。"""
    camera = FakeCamera()
    detector = FakeDetector(detected=True)
    clock = {"t": 0.0}
    service = SedentaryService(interval_seconds=1000)
    worker = MonitorWorker(
        camera_factory=lambda: camera,
        detector_factory=lambda: detector,
        clock=lambda: clock["t"],
        sedentary_service=service,
    )
    snapshots = []
    worker.sedentary_updated.connect(snapshots.append)
    worker.start()
    camera.push(_frame())
    assert _wait_until(lambda: any(item.person_present for item in snapshots))
    clock["t"] = 8
    camera.push(_frame())
    assert _wait_until(lambda: snapshots[-1].elapsed_seconds == 8)
    detector.detected = False
    clock["t"] = 30
    camera.push(_frame())
    assert _wait_until(lambda: snapshots[-1].person_present is False)
    assert snapshots[-1].elapsed_seconds == 8
    assert snapshots[-1].status_text == "等待检测到人体"
    worker.stop()
    assert worker.wait(3000) is True
    assert service.snapshot().elapsed_seconds == 0


def test_single_frame_detection_error_does_not_stop_worker(qapp):
    """单帧检测抛错时线程继续运行，并按无法判断处理。"""
    camera = FakeCamera()
    detector = FakeDetector(fail_detect=True)
    worker = _worker(camera, detector)
    sink = Sink()
    worker.posture_updated.connect(sink.add_sample)
    worker.start()
    camera.push(_frame())
    assert _wait_until(lambda: len(sink.samples) >= 1)
    assert worker.isRunning() is True
    assert sink.samples[-1].tracking.head.status == "UNKNOWN"
    worker.stop()
    assert worker.wait(3000) is True
    assert detector.closed is True
