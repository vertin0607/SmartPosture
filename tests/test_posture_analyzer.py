"""单帧坐姿判断测试。坐标按图像方向手工构造，不使用摄像头或模型。"""

import sys
from pathlib import Path
from types import SimpleNamespace

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import (  # noqa: E402
    HEAD_FORWARD_ANGLE_THRESHOLD,
    TORSO_FORWARD_DEGREES_THRESHOLD,
)
from core.pose_features import (  # noqa: E402
    LANDMARK_INDEX,
    AngleResult,
    LandmarkPoint,
    PoseFeatureExtractor,
    PoseFeatures,
    SegmentMidpoint,
)
from core.posture_analyzer import (  # noqa: E402
    STATE_NORMAL,
    STATE_SUSPECTED,
    STATE_UNKNOWN,
    PostureAnalyzer,
)


def _raw(x, y, visibility=1.0, presence=1.0):
    return SimpleNamespace(x=x, y=y, visibility=visibility, presence=presence)


def _pose(overrides, width, height, length=33):
    points = [_raw(0.0, 0.0, visibility=0.0, presence=0.0) for _ in range(length)]
    for name, value in overrides.items():
        points[LANDMARK_INDEX[name]] = value
    return PoseFeatureExtractor().extract(points, width, height)


def _point(name, pixel_x, pixel_y, visibility=1.0, presence=1.0, valid=True, reason=""):
    if not valid:
        return LandmarkPoint(name, None, None, None, None, visibility, presence, False, reason or "关键点缺失")
    return LandmarkPoint(
        name=name,
        x=None,
        y=None,
        pixel_x=pixel_x,
        pixel_y=pixel_y,
        visibility=visibility,
        presence=presence,
        valid=True,
        invalid_reason="",
    )


def _mid(name, pixel_x, pixel_y, valid=True, reason=""):
    if not valid:
        return SegmentMidpoint(name, None, None, None, None, False, reason or "关键点无效")
    return SegmentMidpoint(name, None, None, pixel_x, pixel_y, True, "")


def _features(
    landmarks,
    shoulder_mid,
    hip_mid,
    torso_degrees=90.0,
    torso_valid=True,
    torso_reason="",
):
    torso = (
        AngleResult("torso", torso_degrees, True, "")
        if torso_valid
        else AngleResult("torso", None, False, torso_reason or "躯干方向无效")
    )
    return PoseFeatures(
        landmarks=landmarks,
        shoulder_midpoint=shoulder_mid,
        hip_midpoint=hip_mid,
        shoulder_angle=AngleResult("shoulder", 0.0, True, ""),
        torso_angle=torso,
    )


def _upright_body():
    landmarks = {
        "nose": _point("nose", 160, 40),
        "left_ear": _point("left_ear", 100, 50),
        "right_ear": _point("right_ear", 0, 0, valid=False),
        "left_shoulder": _point("left_shoulder", 100, 120),
        "right_shoulder": _point("right_shoulder", 100, 120, visibility=0.2, valid=False, reason="visibility 不足"),
        "left_hip": _point("left_hip", 100, 220),
        "right_hip": _point("right_hip", 100, 220, visibility=0.2, valid=False, reason="visibility 不足"),
    }
    return _features(landmarks, _mid("shoulder", 100, 120), _mid("hip", 100, 220))


def test_head_metric_is_computed_for_reliable_same_side_points():
    """同侧耳朵和肩膀有效时，可以算出头部指标。"""
    assessment = PostureAnalyzer(facing_mode="image_right").analyze(_upright_body())
    head = assessment.head
    assert head.valid
    assert head.unit == "度"
    assert head.value == 90
    assert head.state == STATE_NORMAL
    used = {item.name: item for item in head.landmarks}
    assert used["left_ear"].visibility == 1.0
    assert used["left_shoulder"].valid


def test_missing_ear_or_shoulder_invalidates_head():
    """耳朵或肩膀缺失时，头部判断无效。"""
    analyzer = PostureAnalyzer(facing_mode="image_right")
    missing_ear = _upright_body()
    landmarks = dict(missing_ear.landmarks)
    landmarks["left_ear"] = _point("left_ear", None, None, valid=False)
    missing_ear = _features(
        landmarks,
        missing_ear.shoulder_midpoint,
        missing_ear.hip_midpoint,
    )
    ear_result = analyzer.analyze(missing_ear).head
    assert ear_result.valid is False
    assert ear_result.state == STATE_UNKNOWN
    assert ear_result.value is None
    assert "同侧" in ear_result.invalid_reason

    missing_shoulder = _upright_body()
    landmarks = dict(missing_shoulder.landmarks)
    landmarks["left_shoulder"] = _point("left_shoulder", None, None, valid=False)
    landmarks["right_shoulder"] = _point("right_shoulder", None, None, valid=False)
    missing_shoulder = _features(
        landmarks,
        _mid("shoulder", None, None, valid=False),
        missing_shoulder.hip_midpoint,
        torso_valid=False,
        torso_reason="left_shoulder: 关键点缺失",
    )
    shoulder_result = analyzer.analyze(missing_shoulder).head
    assert shoulder_result.state == STATE_UNKNOWN
    assert shoulder_result.value is None


def test_head_angle_below_threshold_is_suspected_forward():
    """肩到耳的夹角小于 50° 时分类为疑似前倾，明显更大时为正常范围。"""
    analyzer = PostureAnalyzer(facing_mode="image_right")
    upright = _upright_body()
    landmarks = dict(upright.landmarks)
    landmarks["left_ear"] = _point("left_ear", 110, 40)
    normal = analyzer.analyze(
        _features(landmarks, _mid("shoulder", 100, 120), _mid("hip", 100, 220))
    ).head
    assert normal.value > HEAD_FORWARD_ANGLE_THRESHOLD
    assert normal.state == STATE_NORMAL

    landmarks["left_ear"] = _point("left_ear", 160, 70)
    head = analyzer.analyze(
        _features(landmarks, _mid("shoulder", 100, 120), _mid("hip", 100, 220))
    ).head
    assert head.value < HEAD_FORWARD_ANGLE_THRESHOLD
    assert head.state == STATE_SUSPECTED


def test_upright_torso_deviation_is_near_zero():
    """躯干竖直向下时，相对竖直方向的偏离角接近 0°。"""
    features = _pose(
        {
            "left_shoulder": _raw(0.4, 0.3),
            "right_shoulder": _raw(0.6, 0.3),
            "left_hip": _raw(0.4, 0.7),
            "right_hip": _raw(0.6, 0.7),
        },
        width=200,
        height=400,
    )
    torso = PostureAnalyzer(facing_mode="image_right").analyze(features).torso
    assert features.torso_angle.degrees == 90
    assert torso.valid
    assert abs(torso.value) < 1e-6
    assert torso.state == STATE_NORMAL


def test_torso_direction_follows_facing_direction():
    """躯干偏离的正负号按人脸朝向解释，而不是固定把某一侧当成前倾。"""
    analyzer_right = PostureAnalyzer(facing_mode="image_right")
    analyzer_left = PostureAnalyzer(facing_mode="image_left")
    base = _upright_body()

    def with_angle(degrees):
        return _features(base.landmarks, base.shoulder_midpoint, base.hip_midpoint, torso_degrees=degrees)

    toward_image_left = analyzer_right.analyze(with_angle(120)).torso
    toward_image_right = analyzer_right.analyze(with_angle(60)).torso
    assert toward_image_left.value == 30
    assert toward_image_right.value == -30
    assert toward_image_left.state == STATE_SUSPECTED
    assert toward_image_right.state == STATE_NORMAL

    same_geometry_facing_left = analyzer_left.analyze(with_angle(60)).torso
    assert same_geometry_facing_left.value == 30
    assert same_geometry_facing_left.state == (
        STATE_SUSPECTED if 30 > TORSO_FORWARD_DEGREES_THRESHOLD else STATE_NORMAL
    )


def test_missing_torso_points_invalidate_torso_only_by_its_own_reason():
    """躯干关键点缺失时躯干判断无效，原因不照搬到头部。"""
    base = _upright_body()
    features = _features(
        base.landmarks,
        _mid("shoulder", None, None, valid=False, reason="关键点无效"),
        _mid("hip", None, None, valid=False, reason="left_hip: 关键点缺失"),
        torso_valid=False,
        torso_reason="left_hip: 关键点缺失",
    )
    assessment = PostureAnalyzer(facing_mode="image_right").analyze(features)
    assert assessment.torso.valid is False
    assert assessment.torso.state == STATE_UNKNOWN
    assert assessment.torso.value is None
    assert "hip" in assessment.torso.invalid_reason
    assert assessment.head.invalid_reason != assessment.torso.invalid_reason


def test_invalid_head_does_not_invalidate_torso():
    """头部关键点无效时，躯干仍然按自身结果判断。"""
    base = _upright_body()
    landmarks = dict(base.landmarks)
    landmarks["left_ear"] = _point("left_ear", None, None, valid=False)
    landmarks["right_ear"] = _point("right_ear", None, None, valid=False)
    features = _features(landmarks, base.shoulder_midpoint, base.hip_midpoint, torso_degrees=90)
    assessment = PostureAnalyzer(facing_mode="image_right").analyze(features)
    assert assessment.head.state == STATE_UNKNOWN
    assert assessment.torso.valid
    assert assessment.torso.state == STATE_NORMAL
    assert assessment.torso.value == 0


def test_invalid_torso_angle_does_not_invalidate_head():
    """躯干角度无效时，头部仍可利用肩髋尺度完成判断。"""
    base = _upright_body()
    features = _features(
        base.landmarks,
        base.shoulder_midpoint,
        base.hip_midpoint,
        torso_valid=False,
        torso_reason="角度无效",
    )
    assessment = PostureAnalyzer(facing_mode="image_right").analyze(features)
    assert assessment.torso.state == STATE_UNKNOWN
    assert assessment.torso.invalid_reason == "角度无效"
    assert assessment.head.valid
    assert assessment.head.state == STATE_NORMAL


def test_torso_angle_wraps_across_180_degrees():
    """躯干角从 179° 跨到 -179° 时，偏离量只差约 2°，不会跳变一圈。"""
    analyzer = PostureAnalyzer(facing_mode="image_right")
    base = _upright_body()
    near_positive = analyzer.analyze(
        _features(base.landmarks, base.shoulder_midpoint, base.hip_midpoint, torso_degrees=179)
    ).torso.value
    near_negative = analyzer.analyze(
        _features(base.landmarks, base.shoulder_midpoint, base.hip_midpoint, torso_degrees=-179)
    ).torso.value
    assert near_positive == 89
    assert near_negative == 91
    assert abs(near_positive - near_negative) == 2


def test_normalized_head_ratio_is_stable_when_resolution_scales():
    """同比例放大分辨率时，头部归一化指标保持不变。"""
    overrides = {
        "nose": _raw(0.55, 0.10),
        "left_ear": _raw(0.40, 0.15),
        "left_shoulder": _raw(0.25, 0.30),
        "right_shoulder": _raw(0.75, 0.30),
        "left_hip": _raw(0.25, 0.80),
        "right_hip": _raw(0.75, 0.80),
    }
    analyzer = PostureAnalyzer(facing_mode="image_right")
    small = analyzer.analyze(_pose(overrides, 320, 240)).head.value
    large = analyzer.analyze(_pose(overrides, 640, 480)).head.value
    assert small == large
    assert small is not None


def test_frontal_view_does_not_force_a_forward_label():
    """鼻子和耳朵几乎没有水平分离时，不把结果强行分成前倾或正常。"""
    landmarks = {
        "nose": _point("nose", 102, 40),
        "left_ear": _point("left_ear", 100, 50),
        "right_ear": _point("right_ear", 0, 0, valid=False),
        "left_shoulder": _point("left_shoulder", 100, 120),
        "right_shoulder": _point("right_shoulder", 140, 120),
        "left_hip": _point("left_hip", 100, 320),
        "right_hip": _point("right_hip", 140, 320),
    }
    features = _features(landmarks, _mid("shoulder", 120, 120), _mid("hip", 120, 320))
    assessment = PostureAnalyzer(facing_mode="auto").analyze(features)
    assert assessment.facing_sign is None
    assert assessment.facing_reason == "方向无法可靠判断"
    assert assessment.head.state == STATE_UNKNOWN
    assert assessment.torso.state == STATE_UNKNOWN
    assert assessment.head.invalid_reason == "方向无法可靠判断"
    assert assessment.torso.invalid_reason == "方向无法可靠判断"


def test_side_view_keeps_facing_when_the_head_looks_down():
    """侧面低头时水平间隔会变小，但仍应判断朝向，不能直接当成正面。"""
    landmarks = {
        "nose": _point("nose", 150, 80),
        "left_ear": _point("left_ear", 130, 50),
        "right_ear": _point("right_ear", 0, 0, valid=False),
        "left_shoulder": _point("left_shoulder", 100, 120),
        "right_shoulder": _point("right_shoulder", 0, 0, valid=False),
        "left_hip": _point("left_hip", 100, 320),
        "right_hip": _point("right_hip", 0, 0, valid=False),
    }
    features = _features(landmarks, _mid("shoulder", 100, 120), _mid("hip", 100, 320))
    assessment = PostureAnalyzer(facing_mode="auto").analyze(features)
    assert assessment.facing_sign == 1
    assert assessment.head.state != STATE_UNKNOWN
    assert assessment.torso.state != STATE_UNKNOWN


def test_more_visible_side_is_selected():
    """两侧都有效时，使用可信度更高的一侧，而不是固定用左耳。"""
    landmarks = {
        "nose": _point("nose", 180, 40),
        "left_ear": _point("left_ear", 100, 50, visibility=0.55, presence=0.55),
        "right_ear": _point("right_ear", 130, 50, visibility=0.95, presence=0.95),
        "left_shoulder": _point("left_shoulder", 100, 120, visibility=0.55, presence=0.55),
        "right_shoulder": _point("right_shoulder", 100, 120, visibility=0.95, presence=0.95),
        "left_hip": _point("left_hip", 100, 220),
        "right_hip": _point("right_hip", 100, 220),
    }
    features = _features(landmarks, _mid("shoulder", 100, 120), _mid("hip", 100, 220))
    head = PostureAnalyzer(facing_mode="image_right").analyze(features).head
    assert head.value > HEAD_FORWARD_ANGLE_THRESHOLD
    assert head.state == STATE_NORMAL
    assert any(item.name == "right_ear" and item.valid for item in head.landmarks)
