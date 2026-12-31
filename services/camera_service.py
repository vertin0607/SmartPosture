"""摄像头读取与姿态预览。

使用 OpenCV 窗口做检测验证，不创建正式桌面界面。
"""

import logging
import os
import time
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from config.settings import DEFAULT_CAMERA_INDEX, PROJECT_NAME
from core.pose_detector import PoseDetector
from core.pose_features import PoseFeatureExtractor, PoseFeatures
from core.posture_analyzer import PostureAnalyzer
from core.posture_state_machine import (
    STATUS_LABELS,
    TRACK_ABNORMAL,
    TRACK_NORMAL,
    TRACK_SUSPECTED,
    PostureStateMachine,
    PostureTracking,
)
from services.reminder_service import ReminderService, play_system_beep
from utils.logger import setup_logger

_WINDOW_NAME = PROJECT_NAME
_TEXT_DETECTED = "已检测到人体"
_TEXT_MISSING = "未检测到人体"
_TEXT_FEATURES_INVALID = "关键点不足"
_ESC_KEY = 27
_SHOULDER_MIDPOINT_COLOR = (255, 180, 0)
_HIP_MIDPOINT_COLOR = (0, 140, 255)


class CameraService:
    """打开摄像头，把每帧交给姿态检测器，并显示结果。"""

    def __init__(
        self,
        logger: logging.Logger | None = None,
        camera_index: int = DEFAULT_CAMERA_INDEX,
        detector: PoseDetector | None = None,
    ):
        self._logger = logger or setup_logger()
        self._camera_index = camera_index
        self._detector = detector
        self._owns_detector = detector is None
        self._capture: cv2.VideoCapture | None = None
        self._font = self._load_font()
        self._window_seen = False
        self._last_detected: bool | None = None
        self._last_posture_label: str | None = None
        self._features = PoseFeatureExtractor()
        self._posture = PostureAnalyzer()
        self._states = PostureStateMachine()
        self._reminders = ReminderService()

    def run(self) -> bool:
        """启动预览。摄像头或模型不可用时记录错误并返回 False。"""
        if not self._ensure_detector():
            self.close()
            return False
        if not self.open():
            self._logger.error(
                "无法打开摄像头（编号 %s）。请确认摄像头已连接、系统已授权，并且没有被其他程序占用。",
                self._camera_index,
            )
            self.close()
            return False

        self._logger.info("姿态检测预览已启动，按 ESC 或关闭窗口退出。")
        try:
            self._preview_loop()
        finally:
            self.close()
        self._logger.info("摄像头已释放，姿态检测预览结束。")
        return True

    def open(self) -> bool:
        """按配置中的摄像头编号打开设备。"""
        if self._capture is not None and self._capture.isOpened():
            return True

        attempts = (("DirectShow", cv2.CAP_DSHOW), ("默认后端", cv2.CAP_ANY))
        for backend_name, backend in attempts:
            capture = cv2.VideoCapture(self._camera_index, backend)
            if capture.isOpened():
                self._capture = capture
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
        """读取一帧。读取失败时返回 None。"""
        if self._capture is None or not self._capture.isOpened():
            return None
        ok, frame = self._capture.read()
        if not ok or frame is None or frame.size == 0:
            return None
        return frame

    def annotate(self, frame_bgr: np.ndarray) -> np.ndarray:
        """检测当前帧，绘制骨架、中点、角度和状态文字。"""
        detection = self._detector.detect(frame_bgr)
        self._detector.draw(frame_bgr, detection)
        now = time.monotonic()
        features = None
        assessment = None
        if detection.detected:
            height, width = frame_bgr.shape[:2]
            features = self._features.extract(detection.landmarks, width, height)
            assessment = self._posture.analyze(features)
            self._draw_midpoints(frame_bgr, features)
            tracking = self._states.update(assessment.head, assessment.torso, now)
        else:
            tracking = self._states.update(None, None, now)
        self._draw_status(
            frame_bgr,
            self._status_lines(detection.detected, features, tracking),
        )
        self._log_detection_change(detection.detected)
        self._log_posture(tracking)
        self._emit_reminders(self._reminders.update(tracking, now))
        return frame_bgr

    def close(self) -> None:
        """释放摄像头、检测器和 OpenCV 窗口。重复调用是安全的。"""
        self._states.reset()
        self._reminders.reset()
        self._last_posture_label = None
        if self._capture is not None:
            self._capture.release()
            self._capture = None
        if self._owns_detector and self._detector is not None:
            self._detector.close()
            self._detector = None
        self._window_seen = False
        cv2.destroyAllWindows()

    def _ensure_detector(self) -> bool:
        if self._detector is not None:
            return True
        try:
            self._detector = PoseDetector()
        except FileNotFoundError as exc:
            self._logger.error("%s", exc)
            return False
        except Exception:
            self._logger.exception("姿态检测器初始化失败。")
            return False
        return True

    def _preview_loop(self) -> None:
        while True:
            frame = self.read()
            if frame is None:
                self._logger.error("读取摄像头画面失败，检测已停止。")
                break

            self.annotate(frame)
            cv2.imshow(_WINDOW_NAME, frame)
            key = cv2.waitKey(1) & 0xFF
            if key == _ESC_KEY:
                self._logger.info("收到 ESC，准备退出。")
                break
            if self._window_closed():
                self._logger.info("检测窗口已关闭。")
                break

    def _window_closed(self) -> bool:
        try:
            visible = cv2.getWindowProperty(_WINDOW_NAME, cv2.WND_PROP_VISIBLE)
        except cv2.error:
            return self._window_seen
        if visible >= 1:
            self._window_seen = True
            return False
        return self._window_seen

    def _log_detection_change(self, detected: bool) -> None:
        if detected == self._last_detected:
            return
        self._last_detected = detected
        if detected:
            self._logger.info("已检测到人体。")
        else:
            self._logger.info("未检测到人体。")

    def _status_lines(
        self,
        detected: bool,
        features: PoseFeatures | None,
        tracking: PostureTracking | None = None,
    ) -> list[tuple[str, tuple[int, int, int]]]:
        if not detected:
            return [(_TEXT_MISSING, (220, 50, 50))]
        lines = [(_TEXT_DETECTED, (40, 180, 70))]
        if features is None:
            return lines
        shoulder = features.shoulder_angle
        torso = features.torso_angle
        if not shoulder.valid and not torso.valid:
            text = _TEXT_FEATURES_INVALID
        else:
            shoulder_text = (
                f"肩 {shoulder.degrees:.0f}°" if shoulder.valid else "肩无效"
            )
            torso_text = f"躯干 {torso.degrees:.0f}°" if torso.valid else "躯干无效"
            text = f"{shoulder_text}  {torso_text}"
        lines.append((text, (235, 235, 235)))
        if tracking is not None:
            lines.append(
                (
                    f"{self._channel_text('头部', tracking.head)}  "
                    f"{self._channel_text('躯干', tracking.torso)}",
                    self._tracking_color(tracking),
                )
            )
        return lines

    @staticmethod
    def _channel_text(label: str, channel) -> str:
        text = f"{label} {STATUS_LABELS[channel.status]}"
        if channel.status in (TRACK_SUSPECTED, TRACK_ABNORMAL):
            text += f" {channel.elapsed_seconds:.1f}秒"
        return text

    @staticmethod
    def _tracking_color(tracking: PostureTracking) -> tuple[int, int, int]:
        statuses = (tracking.head.status, tracking.torso.status)
        if TRACK_ABNORMAL in statuses:
            return (255, 120, 60)
        if TRACK_SUSPECTED in statuses:
            return (255, 186, 64)
        if TRACK_NORMAL in statuses:
            return (170, 220, 170)
        return (200, 200, 200)

    def _emit_reminders(self, result) -> None:
        for event in result.triggered:
            self._logger.info("提醒：%s", event.message)
            if not play_system_beep():
                self._logger.warning("系统提示音没有播放成功。")

    def _log_posture(self, tracking: PostureTracking | None) -> None:
        if tracking is None:
            return
        label = (
            f"{self._channel_text('头部', tracking.head)}"
            f"；{self._channel_text('躯干', tracking.torso)}"
        )
        if label == self._last_posture_label:
            return
        self._last_posture_label = label
        self._logger.info("坐姿状态：%s", label)

    def _draw_midpoints(self, frame_bgr: np.ndarray, features: PoseFeatures) -> None:
        self._draw_midpoint(frame_bgr, features.shoulder_midpoint, _SHOULDER_MIDPOINT_COLOR)
        self._draw_midpoint(frame_bgr, features.hip_midpoint, _HIP_MIDPOINT_COLOR)

    @staticmethod
    def _draw_midpoint(frame_bgr: np.ndarray, midpoint, color: tuple[int, int, int]) -> None:
        if not midpoint.valid or midpoint.pixel_x is None or midpoint.pixel_y is None:
            return
        center = (midpoint.pixel_x, midpoint.pixel_y)
        cv2.circle(frame_bgr, center, 7, color, -1)
        cv2.circle(frame_bgr, center, 8, (20, 20, 20), 1)

    def _draw_status(
        self,
        frame_bgr: np.ndarray,
        lines: list[tuple[str, tuple[int, int, int]]],
    ) -> None:
        if not lines:
            return
        if self._font is None:
            y = 36
            for text, color in lines:
                bgr = (color[2], color[1], color[0])
                cv2.putText(
                    frame_bgr,
                    text,
                    (16, y),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.7,
                    bgr,
                    2,
                    cv2.LINE_AA,
                )
                y += 32
            return

        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        image = Image.fromarray(rgb)
        draw = ImageDraw.Draw(image)
        sizes = []
        for text, _color in lines:
            left, top, right, bottom = draw.textbbox((0, 0), text, font=self._font)
            sizes.append((right - left, bottom - top))
        block_width = max(width for width, _height in sizes)
        block_height = sum(height for _width, height in sizes) + 6 * (len(lines) - 1)
        origin_x = 16
        origin_y = 16
        draw.rectangle(
            (
                origin_x - 8,
                origin_y - 6,
                origin_x + block_width + 10,
                origin_y + block_height + 8,
            ),
            fill=(24, 24, 24),
        )
        y = origin_y
        for (text, color), (_width, height) in zip(lines, sizes):
            draw.text((origin_x, y), text, font=self._font, fill=color)
            y += height + 6
        frame_bgr[:, :] = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)

    def _load_font(self) -> ImageFont.ImageFont | None:
        windows_dir = Path(os.environ.get("WINDIR", r"C:\Windows"))
        candidates = (
            windows_dir / "Fonts" / "msyh.ttc",
            windows_dir / "Fonts" / "msyhbd.ttc",
            windows_dir / "Fonts" / "simhei.ttf",
        )
        for font_path in candidates:
            if not font_path.is_file():
                continue
            try:
                return ImageFont.truetype(str(font_path), 28)
            except OSError:
                continue
        self._logger.warning("未找到中文字体，状态文字可能无法正常显示。")
        return None
