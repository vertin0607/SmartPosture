"""几何特征测试。不打开摄像头，也不加载姿态模型。"""

import math
import sys
from pathlib import Path
from types import SimpleNamespace

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.pose_features import LANDMARK_INDEX, PoseFeatureExtractor  # noqa: E402


def _point(x, y, visibility=1.0, presence=1.0):
    return SimpleNamespace(x=x, y=y, visibility=visibility, presence=presence)


def _landmarks(overrides, length=33):
    points = [_point(0.0, 0.0, visibility=0.0, presence=0.0) for _ in range(length)]
    for name, value in overrides.items():
        points[LANDMARK_INDEX[name]] = value
    return points


def test_normalized_point_converts_with_width_and_height_separately():
    """归一化坐标分别乘以宽度和高度，宽高变化后仍然正确。"""
    extractor = PoseFeatureExtractor()
    wide = extractor.extract(
        _landmarks({"nose": _point(0.5, 0.25)}),
        image_width=400,
        image_height=100,
    )
    tall = extractor.extract(
        _landmarks({"nose": _point(0.5, 0.25)}),
        image_width=100,
        image_height=400,
    )
    nose_wide = wide.landmarks["nose"]
    nose_tall = tall.landmarks["nose"]
    assert (nose_wide.pixel_x, nose_wide.pixel_y) == (200, 25)
    assert (nose_tall.pixel_x, nose_tall.pixel_y) == (50, 100)
    assert nose_wide.x == 0.5
    assert nose_wide.y == 0.25


def test_pixel_coordinates_are_clamped():
    """超出图像范围的坐标会被限制在边界内。"""
    extractor = PoseFeatureExtractor()
    features = extractor.extract(
        _landmarks({"nose": _point(1.5, -0.2)}),
        image_width=640,
        image_height=480,
    )
    nose = features.landmarks["nose"]
    assert (nose.pixel_x, nose.pixel_y) == (639, 0)


def test_shoulder_and_hip_midpoints():
    """左右肩、左右髋的中点使用各自坐标的平均值。"""
    extractor = PoseFeatureExtractor()
    features = extractor.extract(
        _landmarks(
            {
                "left_shoulder": _point(0.2, 0.4),
                "right_shoulder": _point(0.8, 0.6),
                "left_hip": _point(0.2, 0.8),
                "right_hip": _point(0.6, 1.0),
            }
        ),
        image_width=200,
        image_height=100,
    )
    shoulder = features.shoulder_midpoint
    hip = features.hip_midpoint
    assert shoulder.valid
    assert (shoulder.x, shoulder.y) == (0.5, 0.5)
    assert (shoulder.pixel_x, shoulder.pixel_y) == (100, 50)
    assert hip.valid
    assert (hip.x, hip.y) == (0.4, 0.9)
    assert (hip.pixel_x, hip.pixel_y) == (80, 90)


def test_horizontal_shoulder_angle_is_zero():
    """水平肩线角度为 0°，与左右肩谁在画面左侧无关。"""
    extractor = PoseFeatureExtractor()
    left_to_right = extractor.extract(
        _landmarks(
            {
                "left_shoulder": _point(0.2, 0.4),
                "right_shoulder": _point(0.8, 0.4),
            }
        ),
        image_width=500,
        image_height=400,
    )
    right_to_left = extractor.extract(
        _landmarks(
            {
                "left_shoulder": _point(0.8, 0.4),
                "right_shoulder": _point(0.2, 0.4),
            }
        ),
        image_width=500,
        image_height=400,
    )
    assert left_to_right.shoulder_angle.valid
    assert left_to_right.shoulder_angle.degrees == 0
    assert right_to_left.shoulder_angle.valid
    assert right_to_left.shoulder_angle.degrees == 0


def test_vertical_torso_angle_points_downward():
    """肩中点正下方的髋中点，躯干方向角为 90°。"""
    extractor = PoseFeatureExtractor()
    features = extractor.extract(
        _landmarks(
            {
                "left_shoulder": _point(0.4, 0.25),
                "right_shoulder": _point(0.6, 0.25),
                "left_hip": _point(0.4, 0.5),
                "right_hip": _point(0.6, 0.5),
            }
        ),
        image_width=200,
        image_height=400,
    )
    assert features.torso_angle.valid
    assert features.torso_angle.degrees == math.degrees(math.atan2(100, 0))
    assert features.torso_angle.degrees == 90


def test_missing_landmark_is_safe():
    """关键点列表过短时标记无效，不抛出异常。"""
    extractor = PoseFeatureExtractor()
    features = extractor.extract([_point(0.5, 0.5)], image_width=320, image_height=240)
    assert features.landmarks["left_shoulder"].valid is False
    assert features.landmarks["left_shoulder"].invalid_reason == "关键点缺失"
    assert features.shoulder_midpoint.valid is False
    assert features.shoulder_angle.valid is False
    assert features.shoulder_angle.degrees is None
    assert features.torso_angle.degrees is None


def test_low_visibility_is_excluded_from_geometry():
    """visibility 不足的关键点不参与中点和角度计算。"""
    extractor = PoseFeatureExtractor(min_confidence=0.5)
    features = extractor.extract(
        _landmarks(
            {
                "left_shoulder": _point(0.2, 0.4, visibility=0.49),
                "right_shoulder": _point(0.8, 0.4, visibility=1.0),
            }
        ),
        image_width=200,
        image_height=200,
    )
    left = features.landmarks["left_shoulder"]
    assert left.valid is False
    assert left.invalid_reason == "visibility 不足"
    assert left.pixel_x is None
    assert features.shoulder_midpoint.valid is False
    assert features.shoulder_angle.valid is False
    assert features.shoulder_angle.degrees is None


def test_low_presence_is_excluded_when_field_exists():
    """presence 存在且过低时，关键点无效。"""
    extractor = PoseFeatureExtractor()
    reliable, reason = extractor.evaluate_landmark(
        _point(0.2, 0.4, visibility=1.0, presence=0.2)
    )
    assert reliable is False
    assert reason == "presence 不足"


def test_coincident_points_do_not_produce_nan():
    """两点落在同一像素时返回无效角度，而不是 0、NaN 或无穷大。"""
    extractor = PoseFeatureExtractor()
    features = extractor.extract(
        _landmarks(
            {
                "left_shoulder": _point(0.5, 0.5),
                "right_shoulder": _point(0.5, 0.5),
                "left_hip": _point(0.5, 0.5),
                "right_hip": _point(0.5, 0.5),
            }
        ),
        image_width=200,
        image_height=200,
    )
    for angle in (features.shoulder_angle, features.torso_angle):
        assert angle.valid is False
        assert angle.degrees is None
        assert angle.invalid_reason == "两点重合"
        assert angle.degrees is None or math.isfinite(angle.degrees)
