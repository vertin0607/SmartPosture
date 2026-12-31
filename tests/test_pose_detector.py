"""姿态检测器测试。不打开真实摄像头。"""

import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.pose_detector import PoseDetection, PoseDetector  # noqa: E402


def test_pose_detector_can_be_initialized():
    """PoseDetector 可以正常初始化。"""
    detector = PoseDetector()
    try:
        assert detector is not None
    finally:
        detector.close()


def test_blank_image_detection_does_not_crash():
    """模拟图像中没有人体时，检测不会崩溃。"""
    detector = PoseDetector()
    try:
        frame = np.zeros((240, 320, 3), dtype=np.uint8)
        first = detector.detect(frame)
        second = detector.detect(frame)
        annotated = detector.draw(frame, first)
        assert isinstance(first.detected, bool)
        assert isinstance(first.landmarks, list)
        assert isinstance(second.detected, bool)
        assert annotated.shape == frame.shape
    finally:
        detector.close()


def test_empty_detection_can_be_drawn():
    """检测结果为空时能够正常处理。"""
    detector = PoseDetector()
    try:
        frame = np.zeros((120, 160, 3), dtype=np.uint8)
        empty = PoseDetection(detected=False, landmarks=[])
        annotated = detector.draw(frame, empty)
        assert empty.detected is False
        assert empty.landmarks == []
        assert annotated.shape == frame.shape
        assert np.array_equal(annotated, frame)
    finally:
        detector.close()


def test_close_can_be_called_repeatedly():
    """资源关闭方法能够正常调用。"""
    detector = PoseDetector()
    detector.close()
    detector.close()


def test_draw_landmarks_does_not_crash():
    """有关键点时绘制骨架不会崩溃。"""
    detector = PoseDetector()
    try:
        frame = np.zeros((200, 200, 3), dtype=np.uint8)
        landmarks = [
            SimpleNamespace(x=0.5, y=0.5, visibility=1.0) for _ in range(33)
        ]
        detection = PoseDetection(detected=True, landmarks=landmarks)
        annotated = detector.draw(frame, detection)
        assert annotated[100, 100, 1] > 0
    finally:
        detector.close()
