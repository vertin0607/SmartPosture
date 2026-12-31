"""摄像头监测工作线程。

推理、状态机和提醒服务都在这个线程里运行。结果只通过 Qt 信号送出，
不直接修改界面控件。
"""

import logging
import time
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

from config.settings import DEFAULT_CAMERA_INDEX, PREVIEW_FRAME_INTERVAL_SECONDS
from services.input_source import (
    IMAGE_SUFFIXES,
    SOURCE_COMPUTER,
    SOURCE_FILE,
    SOURCE_STREAM,
    InputSource,
    computer_camera,
)
from core.pose_detector import PoseDetection, PoseDetector
from core.pose_features import PoseFeatureExtractor
from core.posture_analyzer import PostureAnalyzer, PostureIndicator
from core.posture_state_machine import PostureStateMachine, PostureTracking
from services.reminder_service import ReminderDecision, ReminderService
from services.sedentary_service import SedentaryService
from ui.frame_convert import bgr_to_qimage
from ui.preview_notices import NOTICE_INSUFFICIENT_LANDMARKS, NOTICE_NO_PERSON
from utils.logger import setup_logger

_READ_FAILURE_LIMIT = 15


def _read_image(path: Path) -> np.ndarray | None:
    """按字节读取图片，避免路径里的中文让 OpenCV 打不开文件。"""
    try:
        data = np.fromfile(path, dtype=np.uint8)
    except OSError:
        return None
    if data.size == 0:
        return None
    frame = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if frame is None or frame.size == 0:
        return None
    return frame


class MonitorSample:
    """一帧已经算好的姿态结果。界面只负责显示。"""

    def __init__(
        self,
        tracking: PostureTracking,
        head: PostureIndicator | None,
        torso: PostureIndicator | None,
        caption: str,
    ):
        self.tracking = tracking
        self.head = head
        self.torso = torso
        self.caption = caption


class OpenCvCapture:
    """打开电脑摄像头、其他摄像头、视频文件、图片或网络影像。不额外设置分辨率。"""

    def __init__(
        self,
        camera_index: int = DEFAULT_CAMERA_INDEX,
        logger: logging.Logger | None = None,
        source: InputSource | None = None,
    ):
        self.source = source or InputSource(SOURCE_COMPUTER, camera_index=camera_index)
        self._camera_index = self.source.camera_index
        self._logger = logger or setup_logger()
        self._capture: cv2.VideoCapture | None = None
        self._still: np.ndarray | None = None
        self.ended = False
        self.live = self.source.live
        self.fps = 0.0

    def open(self) -> bool:
        self.ended = False
        if self.source.kind == SOURCE_FILE:
            return self._open_file()
        if self.source.kind == SOURCE_STREAM:
            return self._open_stream()
        if self._capture is not None and self._capture.isOpened():
            return True
        attempts = (("DirectShow", cv2.CAP_DSHOW), ("默认后端", cv2.CAP_ANY))
        for backend_name, backend in attempts:
            capture = cv2.VideoCapture(self._camera_index, backend)
            if capture.isOpened():
                self._capture = capture
                self.fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
                self._logger.info(
                    "已打开摄像头，编号 %s，后端 %s。",
                    self._camera_index,
                    backend_name,
                )
                return True
            capture.release()
            self._logger.warning(
                "使用 %s 打开摄像头失败，编号 %s。",
                backend_name,
                self._camera_index,
            )
        return False

    def read(self) -> np.ndarray | None:
        if self._still is not None:
            return self._still.copy()
        if self._capture is None or not self._capture.isOpened():
            return None
        ok, frame = self._capture.read()
        if not ok or frame is None or frame.size == 0:
            if self.source.kind == SOURCE_FILE:
                self.ended = True
            return None
        return frame

    def release(self) -> None:
        self._still = None
        if self._capture is not None:
            self._capture.release()
            self._capture = None
            self._logger.info("画面来源已释放。")

    def _open_file(self) -> bool:
        path = Path(self.source.path)
        if path.suffix.lower() in IMAGE_SUFFIXES:
            frame = _read_image(path)
            if frame is None:
                self._logger.warning("无法读取图片：%s", path)
                return False
            self._still = frame
            self.fps = 10.0
            self._logger.info("已打开图片：%s", path.name)
            return True
        capture = cv2.VideoCapture(str(path))
        if not capture.isOpened():
            capture.release()
            self._logger.warning("无法打开视频：%s", path)
            return False
        self._capture = capture
        fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
        self.fps = fps if fps > 1 else 25.0
        self._logger.info("已打开视频：%s，帧率 %.2f。", path.name, self.fps)
        return True

    def _open_stream(self) -> bool:
        url = self.source.url.strip()
        for backend_name, backend in (("FFmpeg", cv2.CAP_FFMPEG), ("默认后端", cv2.CAP_ANY)):
            capture = cv2.VideoCapture(url, backend)
            if capture.isOpened():
                self._capture = capture
                self.fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
                self._logger.info("已打开网络影像，后端 %s。", backend_name)
                return True
            capture.release()
            self._logger.warning("使用 %s 打开网络影像失败。", backend_name)
        return False


class MonitorWorker(QThread):
    """读取摄像头并完成一帧姿态判断。"""

    frame_ready = Signal(QImage)
    posture_updated = Signal(object)
    notice_updated = Signal(str)
    error_occurred = Signal(str)
    reminder_triggered = Signal(object)
    sedentary_updated = Signal(object)
    sedentary_triggered = Signal(object)

    def __init__(
        self,
        camera_factory=None,
        detector_factory=None,
        clock=None,
        logger: logging.Logger | None = None,
        sedentary_service: SedentaryService | None = None,
        source: InputSource | None = None,
        view: str = "side",
    ):
        super().__init__()
        self.setObjectName("MonitorWorker")
        self._source = source or computer_camera()
        self._camera_factory = camera_factory or (lambda: OpenCvCapture(source=self._source))
        self.ended_normally = False
        self._detector_factory = detector_factory or PoseDetector
        self._clock = clock or time.monotonic
        self._logger = logger or setup_logger()
        self._stop_requested = False
        self._pause_requested = False
        self._activity_requested = False
        self._sedentary = sedentary_service or SedentaryService()
        self._last_sedentary_key = None
        self._camera: OpenCvCapture | None = None
        self._detector: PoseDetector | None = None
        self._features = PoseFeatureExtractor()
        self._posture = PostureAnalyzer(view=view)
        self._states = PostureStateMachine()
        self._reminders = ReminderService()
        self._last_frame_emit: float | None = None
        self._last_caption: str | None = None
        self._active_view = "side"

    def stop(self) -> None:
        """请求线程退出。重复调用是安全的。"""
        self._stop_requested = True
        self._pause_requested = False

    def pause_monitoring(self) -> None:
        """暂停采集结果。线程继续活着，但不再累计异常时间。"""
        self._pause_requested = True

    def resume_monitoring(self) -> None:
        self._pause_requested = False

    def acknowledge_activity(self) -> None:
        """界面线程只置位。真正清零在工作线程里执行。"""
        self._activity_requested = True

    def wait(self, msecs: int = 8000) -> bool:  # type: ignore[override]
        return super().wait(msecs)

    def run(self) -> None:
        self._logger.info("监测线程已启动。")
        try:
            self._run()
        except Exception:
            self._logger.exception("监测线程异常退出。")
            self.error_occurred.emit("监测意外停止。")
        finally:
            self._release()
            self._logger.info("监测线程已结束。")

    def _run(self) -> None:
        camera = self._camera_factory()
        self._camera = camera
        if not camera.open():
            self.error_occurred.emit(_open_error(camera))
            return
        try:
            self._detector = self._detector_factory()
        except FileNotFoundError as exc:
            self.error_occurred.emit(str(exc))
            return
        except Exception:
            self._logger.exception("姿态检测器初始化失败。")
            self.error_occurred.emit("姿态检测器初始化失败。")
            return

        self._states.reset()
        self._reminders.reset()
        self._publish_sedentary(self._sedentary.start())
        missed = 0
        paused_latched = False
        while not self._stop_requested:
            if self._pause_requested:
                if not paused_latched:
                    self._states.reset()
                    self._reminders.reset()
                    self._last_caption = None
                    self._publish_sedentary(self._sedentary.pause())
                    paused_latched = True
                self._apply_activity_request()
                if getattr(camera, "live", True):
                    camera.read()
                self.msleep(30)
                continue
            if paused_latched:
                self._states.reset()
                self._reminders.reset()
                self._publish_sedentary(self._sedentary.resume())
                paused_latched = False
            self._apply_activity_request()

            frame = camera.read()
            if frame is None:
                if getattr(camera, "ended", False):
                    self.ended_normally = True
                    self._publish_sedentary(self._sedentary.stop())
                    self._logger.info("视频已播放结束。")
                    break
                missed += 1
                if missed >= _READ_FAILURE_LIMIT:
                    self._publish_sedentary(self._sedentary.stop())
                    self.error_occurred.emit("读取画面失败，监测已停止。")
                    break
                self.msleep(30)
                continue
            missed = 0
            if self._stop_requested or self._pause_requested:
                continue
            try:
                self._process_frame(frame)
            except Exception:
                self._logger.exception("处理画面失败。")
            self._pace_file(camera)

    def _process_frame(self, frame: np.ndarray) -> None:
        try:
            detection = self._detector.detect(frame)
        except Exception:
            self._logger.exception("单帧姿态检测失败。")
            detection = PoseDetection(detected=False)
        if self._stop_requested or self._pause_requested:
            self._states.reset()
            self._reminders.reset()
            return
        try:
            self._detector.draw(frame, detection)
        except Exception:
            self._logger.exception("绘制骨架失败。")

        height, width = frame.shape[:2]
        head, torso, caption = self._indicators(detection, width, height)
        timestamp = self._clock()
        if head is None and torso is None:
            tracking = self._states.update(None, None, timestamp)
        else:
            tracking = self._states.update(head, torso, timestamp)
        if self._stop_requested or self._pause_requested:
            self._states.reset()
            self._reminders.reset()
            return
        result = self._reminders.update(tracking, timestamp, self._active_view)
        self._apply_activity_request()
        sedentary = self._sedentary.update(bool(detection.detected), timestamp)
        self._publish_sedentary(sedentary)
        sample = MonitorSample(tracking, head, torso, caption)
        self.posture_updated.emit(sample)
        shown_caption = caption if self._caption_confirmed(tracking, caption) else ""
        if shown_caption != self._last_caption:
            self._last_caption = shown_caption
            self.notice_updated.emit(shown_caption)
        for decision in result.triggered:
            self.reminder_triggered.emit(decision)
        self._emit_frame(frame)

    def _caption_confirmed(self, tracking: PostureTracking, caption: str) -> bool:
        """短暂丢帧时先保持原状态，确认无法判断后再显示说明。"""
        if not caption:
            return False
        return tracking.head.status == "UNKNOWN" or tracking.torso.status == "UNKNOWN"

    def _indicators(
        self,
        detection: PoseDetection,
        width: int,
        height: int,
    ) -> tuple[PostureIndicator | None, PostureIndicator | None, str]:
        if not detection.detected:
            return None, None, NOTICE_NO_PERSON
        features = self._features.extract(detection.landmarks, width, height)
        assessment = self._posture.analyze(features)
        self._active_view = assessment.view
        caption = ""
        if not assessment.head.valid and not assessment.torso.valid:
            caption = NOTICE_INSUFFICIENT_LANDMARKS
        return assessment.head, assessment.torso, caption

    def _apply_activity_request(self) -> None:
        if not self._activity_requested:
            return
        self._activity_requested = False
        self._publish_sedentary(self._sedentary.acknowledge_activity())

    def _publish_sedentary(self, snapshot) -> None:
        if snapshot.event is not None:
            self.sedentary_triggered.emit(snapshot.event)
        key = (int(snapshot.elapsed_seconds), snapshot.status_text, snapshot.alerted, snapshot.reason)
        if key == self._last_sedentary_key:
            return
        self._last_sedentary_key = key
        self.sedentary_updated.emit(snapshot)

    def _emit_frame(self, frame: np.ndarray) -> None:
        now = time.monotonic()
        if (
            self._last_frame_emit is not None
            and now - self._last_frame_emit < PREVIEW_FRAME_INTERVAL_SECONDS
        ):
            return
        try:
            image = bgr_to_qimage(frame)
        except Exception:
            self._logger.exception("画面转换失败。")
            return
        self._last_frame_emit = now
        self.frame_ready.emit(image)

    def _release(self) -> None:
        try:
            self._states.reset()
            self._reminders.reset()
            self._sedentary.stop()
        except Exception:
            self._logger.exception("重置监测状态失败。")
        if self._detector is not None:
            try:
                self._detector.close()
            except Exception:
                self._logger.exception("关闭姿态检测器失败。")
            self._detector = None
        if self._camera is not None:
            try:
                self._camera.release()
            except Exception:
                self._logger.exception("释放摄像头失败。")
            self._camera = None


    def _pace_file(self, camera) -> None:
        """文件和图片按帧率等待，避免视频被尽快读完，持续时间也对不上画面。"""
        if getattr(camera, "live", True):
            return
        fps = float(getattr(camera, "fps", 0.0) or 0.0)
        if fps <= 1:
            fps = 25.0
        self.msleep(max(1, int(1000 / fps)))


def _open_error(camera) -> str:
    source = getattr(camera, "source", None)
    if isinstance(source, InputSource) and source.kind == SOURCE_FILE:
        return "无法打开所选的视频或图片。请确认文件还在，并且格式可以读取。"
    if isinstance(source, InputSource) and source.kind == SOURCE_STREAM:
        return "无法打开网络摄像头影像。请确认地址正确，并且当前网络可以访问。"
    index = getattr(camera, "_camera_index", DEFAULT_CAMERA_INDEX)
    return f"无法打开摄像头（编号 {index}）。请确认摄像头已连接、系统已授权，并且没有被其他程序占用。"


def create_monitor_worker(source: InputSource | None = None, view: str = "side") -> MonitorWorker:
    """创建一个使用指定画面来源、视角和 MediaPipe 的工作线程。"""
    return MonitorWorker(source=source or computer_camera(), view=view)
