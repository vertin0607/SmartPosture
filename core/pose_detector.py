"""MediaPipe 人体姿态检测。

只负责检测关键点并绘制骨架，不判断坐姿是否异常。
"""

import time
from dataclasses import dataclass, field

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python.core import base_options as base_options_module
from mediapipe.tasks.python.vision import pose_landmarker as pose_landmarker_module
from mediapipe.tasks.python.vision.core import (
    vision_task_running_mode as running_mode_module,
)

from config.settings import MIN_LANDMARK_CONFIDENCE, POSE_MODEL_PATH
_LANDMARK_COLOR = (0, 220, 0)
_CONNECTION_COLOR = (255, 180, 0)


@dataclass
class PoseDetection:
    """一帧姿态检测结果。无人时 detected 为 False，landmarks 为空。"""

    detected: bool
    landmarks: list = field(default_factory=list)


class PoseDetector:
    """使用 MediaPipe Pose Landmarker 检测单人姿态。"""

    def __init__(self, model_path=POSE_MODEL_PATH):
        model_file = model_path
        if not model_file.is_file():
            raise FileNotFoundError(f"未找到姿态模型文件：{model_file}")

        # 用 Python 读入模型字节。MediaPipe 原生接口无法打开含中文的 Windows 路径。
        self._model_buffer = model_file.read_bytes()
        options = pose_landmarker_module.PoseLandmarkerOptions(
            base_options=base_options_module.BaseOptions(
                model_asset_buffer=self._model_buffer
            ),
            running_mode=running_mode_module.VisionTaskRunningMode.VIDEO,
            num_poses=1,
            min_pose_detection_confidence=0.5,
            min_pose_presence_confidence=0.5,
            min_tracking_confidence=0.5,
        )
        self._landmarker = pose_landmarker_module.PoseLandmarker.create_from_options(
            options
        )
        self._clock_start = time.perf_counter()
        self._last_timestamp_ms = -1

    def detect(self, frame_bgr: np.ndarray) -> PoseDetection:
        """检测一帧 BGR 图像。没有人体时返回空结果，不抛出异常。"""
        if frame_bgr is None or frame_bgr.size == 0:
            return PoseDetection(detected=False)

        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        rgb = np.ascontiguousarray(rgb)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        result = self._landmarker.detect_for_video(mp_image, self._next_timestamp_ms())
        poses = result.pose_landmarks or []
        if not poses or not poses[0]:
            return PoseDetection(detected=False)
        return PoseDetection(detected=True, landmarks=list(poses[0]))

    def draw(self, frame_bgr: np.ndarray, detection: PoseDetection) -> np.ndarray:
        """在画面上绘制关键点和骨架。无人时原样返回。"""
        if frame_bgr is None or not detection.detected or not detection.landmarks:
            return frame_bgr

        height, width = frame_bgr.shape[:2]
        points: list[tuple[int, int] | None] = []
        for landmark in detection.landmarks:
            point = self._to_pixel(landmark, width, height)
            points.append(point)
            if point is None:
                continue
            cv2.circle(frame_bgr, point, 4, _LANDMARK_COLOR, -1)

        connections = pose_landmarker_module.PoseLandmarksConnections.POSE_LANDMARKS
        for connection in connections:
            if connection.start >= len(points) or connection.end >= len(points):
                continue
            start = points[connection.start]
            end = points[connection.end]
            if start is None or end is None:
                continue
            cv2.line(frame_bgr, start, end, _CONNECTION_COLOR, 2)
        return frame_bgr

    def close(self) -> None:
        """释放 MediaPipe 检测器。重复调用是安全的。"""
        if self._landmarker is None:
            return
        self._landmarker.close()
        self._landmarker = None

    def _next_timestamp_ms(self) -> int:
        """视频模式要求时间戳严格递增。"""
        elapsed = int((time.perf_counter() - self._clock_start) * 1000)
        if elapsed <= self._last_timestamp_ms:
            elapsed = self._last_timestamp_ms + 1
        self._last_timestamp_ms = elapsed
        return elapsed

    @staticmethod
    def _to_pixel(landmark, width: int, height: int) -> tuple[int, int] | None:
        if landmark.x is None or landmark.y is None:
            return None
        visibility = getattr(landmark, "visibility", None)
        if visibility is not None and visibility < MIN_LANDMARK_CONFIDENCE:
            return None
        x = min(max(int(landmark.x * width), 0), width - 1)
        y = min(max(int(landmark.y * height), 0), height - 1)
        return x, y
