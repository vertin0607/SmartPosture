"""正面、背面、俯视和自动视角的单帧判断。坐标手工构造，不使用摄像头。"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.posture_analyzer import STATE_NORMAL, STATE_SUSPECTED, STATE_UNKNOWN, PostureAnalyzer  # noqa: E402
from core.pose_features import AngleResult, LandmarkPoint, PoseFeatures, SegmentMidpoint  # noqa: E402
from core.posture_state_machine import TRACK_SUSPECTED, PostureStateMachine  # noqa: E402


def _point(name, pixel_x, pixel_y, valid=True):
    if not valid:
        return LandmarkPoint(name, None, None, None, None, 0.1, 0.1, False, "visibility 不足")
    return LandmarkPoint(name, None, None, pixel_x, pixel_y, 1.0, 1.0, True, "")


def _features(landmarks, shoulder, hip):
    return PoseFeatures(
        landmarks=landmarks,
        shoulder_midpoint=SegmentMidpoint("shoulder", None, None, shoulder[0], shoulder[1], True, ""),
        hip_midpoint=SegmentMidpoint("hip", None, None, hip[0], hip[1], True, ""),
        shoulder_angle=AngleResult("shoulder", 0.0, True, ""),
        torso_angle=AngleResult("torso", 90.0, True, ""),
    )


def _front_body(ear_y):
    landmarks = {
        "nose": _point("nose", 120, ear_y + 8),
        "left_ear": _point("left_ear", 90, ear_y),
        "right_ear": _point("right_ear", 150, ear_y),
        "left_shoulder": _point("left_shoulder", 70, 160),
        "right_shoulder": _point("right_shoulder", 170, 160),
        "left_hip": _point("left_hip", 80, 280),
        "right_hip": _point("right_hip", 160, 280),
    }
    return _features(landmarks, (120, 160), (120, 280))


def test_front_view_flags_a_dropped_head():
    analyzer = PostureAnalyzer(view="front")
    upright = analyzer.analyze(_front_body(70)).head
    dropped = analyzer.analyze(_front_body(140)).head
    assert upright.state == STATE_NORMAL
    assert upright.value > 32
    assert dropped.state == STATE_SUSPECTED
    assert dropped.value < 28
    assert dropped.lower_is_worse is True


def test_back_view_without_ears_does_not_guess_the_head():
    features = _front_body(70)
    landmarks = dict(features.landmarks)
    landmarks["left_ear"] = _point("left_ear", 0, 0, valid=False)
    landmarks["right_ear"] = _point("right_ear", 0, 0, valid=False)
    landmarks["nose"] = _point("nose", 0, 0, valid=False)
    features = _features(landmarks, (120, 160), (120, 280))
    head = PostureAnalyzer(view="back").analyze(features).head
    assert head.state == STATE_UNKNOWN
    assert "耳朵" in head.invalid_reason


def test_front_view_flags_sideways_trunk_tilt():
    features = _front_body(70)
    tilted = _features(features.landmarks, (160, 160), (120, 280))
    torso = PostureAnalyzer(view="front").analyze(tilted).torso
    assert torso.state == STATE_SUSPECTED
    assert torso.value > 15


def test_top_view_flags_nose_far_ahead_of_shoulders():
    landmarks = {
        "nose": _point("nose", 120, 100),
        "left_ear": _point("left_ear", 100, 70),
        "right_ear": _point("right_ear", 140, 70),
        "left_shoulder": _point("left_shoulder", 70, 120),
        "right_shoulder": _point("right_shoulder", 170, 120),
        "left_hip": _point("left_hip", 80, 180),
        "right_hip": _point("right_hip", 160, 180),
    }
    analyzer = PostureAnalyzer(view="top")
    normal = analyzer.analyze(_features(landmarks, (120, 120), (120, 180))).head
    landmarks["nose"] = _point("nose", 120, 40)
    forward = analyzer.analyze(_features(landmarks, (120, 120), (120, 180))).head
    assert normal.state == STATE_NORMAL
    assert forward.state == STATE_SUSPECTED
    assert forward.value > 0.42


def test_auto_view_treats_a_wide_frontal_pose_as_front():
    assessment = PostureAnalyzer(view="auto").analyze(_front_body(140))
    assert assessment.facing_reason == "按正面视角判断"
    assert assessment.head.state == STATE_SUSPECTED


def test_custom_head_threshold_drives_the_state_machine():
    analyzer = PostureAnalyzer(view="front")
    assessment = analyzer.analyze(_front_body(140))
    tracking = PostureStateMachine().update(assessment.head, assessment.torso, 0.0)
    assert tracking.head.status == TRACK_SUSPECTED
