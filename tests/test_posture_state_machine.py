"""持续状态机测试。全部使用手动时间戳，不调用 sleep。"""

import math
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import (  # noqa: E402
    HEAD_ABNORMAL_DURATION_SECONDS,
    HEAD_FORWARD_ANGLE_THRESHOLD,
    HEAD_FORWARD_RECOVERY_ANGLE,
    POSTURE_UNKNOWN_GRACE_SECONDS,
)
from core.posture_analyzer import PostureIndicator  # noqa: E402
from core.posture_state_machine import (  # noqa: E402
    TRACK_ABNORMAL,
    TRACK_NORMAL,
    TRACK_SUSPECTED,
    TRACK_UNKNOWN,
    PostureStateMachine,
)


def _head(value, state="疑似前倾", valid=True, reason=""):
    return PostureIndicator("head", value, "度", state, valid, reason, ())


def _torso(value, state="正常范围", valid=True, reason=""):
    return PostureIndicator("torso", value, "度", state, valid, reason, ())


def _unknown(name):
    unit = "度"
    return PostureIndicator(name, None, unit, "无法判断", False, "方向无法可靠判断", ())


def _machine():
    return PostureStateMachine()


def test_initial_state_is_normal():
    """初始状态为 NORMAL。"""
    tracking = _machine().snapshot()
    assert tracking.head.status == TRACK_NORMAL
    assert tracking.torso.status == TRACK_NORMAL
    assert tracking.head.sustained is False
    assert tracking.head.elapsed_seconds == 0


def test_single_forward_frame_is_suspected_not_abnormal():
    """单帧异常只进入 SUSPECTED。"""
    tracking = _machine().update(_head(44.0), _torso(0.0), 0.0)
    assert tracking.head.status == TRACK_SUSPECTED
    assert tracking.head.status != TRACK_ABNORMAL
    assert tracking.head.elapsed_seconds == 0
    assert tracking.head.started_at == 0.0


def test_duration_below_threshold_stays_suspected():
    """未达到持续时间时保持 SUSPECTED。"""
    machine = _machine()
    machine.update(_head(44.0), _torso(0.0), 0.0)
    tracking = machine.update(_head(44.0), _torso(0.0), HEAD_ABNORMAL_DURATION_SECONDS - 0.1)
    assert tracking.head.status == TRACK_SUSPECTED
    assert tracking.head.sustained is False
    assert math.isclose(tracking.head.remaining_seconds, 0.1)


def test_reaching_duration_enters_abnormal():
    """达到阈值后进入 ABNORMAL。"""
    machine = _machine()
    machine.update(_head(44.0), _torso(0.0), 0.0)
    tracking = machine.update(_head(44.0), _torso(0.0), HEAD_ABNORMAL_DURATION_SECONDS)
    assert tracking.head.status == TRACK_ABNORMAL
    assert tracking.head.sustained is True
    assert tracking.head.elapsed_seconds == HEAD_ABNORMAL_DURATION_SECONDS
    assert tracking.head.remaining_seconds == 0


def test_normal_frame_exits_abnormal():
    """恢复到恢复阈值以下后退出 ABNORMAL，并清除累计。"""
    machine = _machine()
    machine.update(_head(44.0), _torso(0.0), 0.0)
    machine.update(_head(44.0), _torso(0.0), HEAD_ABNORMAL_DURATION_SECONDS)
    tracking = machine.update(_head(HEAD_FORWARD_RECOVERY_ANGLE), _torso(0.0), 8.0)
    assert tracking.head.status == TRACK_NORMAL
    assert tracking.head.sustained is False
    assert tracking.head.elapsed_seconds == 0
    assert tracking.head.started_at is None


def test_head_and_torso_timers_are_independent():
    """头部计时不会带动躯干，躯干计时也不会带动头部。"""
    machine = _machine()
    machine.update(_head(44.0), _torso(0.0), 0.0)
    tracking = machine.update(_head(60.0), _torso(30.0), HEAD_ABNORMAL_DURATION_SECONDS)
    assert tracking.head.status == TRACK_NORMAL
    assert tracking.torso.status == TRACK_SUSPECTED
    assert tracking.torso.elapsed_seconds == 0
    tracking = machine.update(_head(60.0), _torso(30.0), HEAD_ABNORMAL_DURATION_SECONDS + 5.0)
    assert tracking.head.status == TRACK_NORMAL
    assert tracking.torso.status == TRACK_ABNORMAL


def test_unknown_is_not_treated_as_normal():
    """还没有有效判断时，无法判断不会被记成 NORMAL。"""
    tracking = _machine().update(_unknown("head"), _torso(0.0), 0.0)
    assert tracking.head.status == TRACK_UNKNOWN
    assert tracking.head.status != TRACK_NORMAL
    assert tracking.head.invalid_reason == "方向无法可靠判断"
    assert tracking.torso.status == TRACK_NORMAL


def test_brief_unknown_does_not_flicker_away_from_normal():
    """已经正常时，短暂无法判断先保持正常，确认持续丢失后才改口。"""
    machine = _machine()
    machine.update(_head(60.0), _torso(0.0), 0.0)
    held = machine.update(_unknown("head"), _torso(0.0), 0.2)
    assert held.head.status == TRACK_NORMAL
    back = machine.update(_head(60.0), _torso(0.0), 0.4)
    assert back.head.status == TRACK_NORMAL
    machine.update(_unknown("head"), _torso(0.0), 0.6)
    still = machine.update(_unknown("head"), _torso(0.0), 0.4 + POSTURE_UNKNOWN_GRACE_SECONDS)
    assert still.head.status == TRACK_NORMAL
    cleared = machine.update(_unknown("head"), _torso(0.0), 0.4 + POSTURE_UNKNOWN_GRACE_SECONDS + 0.1)
    assert cleared.head.status == TRACK_UNKNOWN
    assert cleared.head.status != TRACK_NORMAL


def test_brief_unknown_keeps_suspected_time_frozen():
    """短暂丢失关键点时保持疑似状态，丢失间隙不计入时长。"""
    machine = _machine()
    machine.update(_head(44.0), _torso(0.0), 0.0)
    machine.update(_head(44.0), _torso(0.0), 2.0)
    held = machine.update(_unknown("head"), _torso(0.0), 2.0 + POSTURE_UNKNOWN_GRACE_SECONDS)
    assert held.head.status == TRACK_SUSPECTED
    assert held.head.elapsed_seconds == 2.0
    resumed = machine.update(_head(44.0), _torso(0.0), 4.0)
    assert resumed.head.status == TRACK_SUSPECTED
    assert resumed.head.elapsed_seconds == 2.0
    finished = machine.update(_head(44.0), _torso(0.0), 7.0)
    assert finished.head.elapsed_seconds == 5.0
    assert finished.head.status == TRACK_ABNORMAL


def test_long_unknown_clears_accumulated_time():
    """无法判断超过容忍时间后进入 UNKNOWN，并清除累计。"""
    machine = _machine()
    machine.update(_head(44.0), _torso(0.0), 0.0)
    machine.update(_head(44.0), _torso(0.0), HEAD_ABNORMAL_DURATION_SECONDS)
    machine.update(_unknown("head"), _torso(0.0), 5.2)
    cleared = machine.update(
        _unknown("head"),
        _torso(0.0),
        5.2 + POSTURE_UNKNOWN_GRACE_SECONDS + 0.1,
    )
    assert cleared.head.status == TRACK_UNKNOWN
    assert cleared.head.status != TRACK_NORMAL
    assert cleared.head.sustained is False
    assert cleared.head.elapsed_seconds == 0
    assert cleared.head.started_at is None
    restarted = machine.update(_head(44.0), _torso(0.0), 20.0)
    assert restarted.head.status == TRACK_SUSPECTED
    assert restarted.head.elapsed_seconds == 0


def test_uneven_timestamps_measure_real_elapsed_time():
    """时间戳间隔不均匀时，按差值累计，而不是按帧数累计。"""
    machine = _machine()
    machine.update(_head(44.0), _torso(0.0), 0.0)
    early = machine.update(_head(44.0), _torso(0.0), 0.2)
    assert early.head.status == TRACK_SUSPECTED
    assert early.head.elapsed_seconds == 0.2
    later = machine.update(_head(44.0), _torso(0.0), 4.0)
    assert later.head.elapsed_seconds == 4.0
    assert later.head.status == TRACK_SUSPECTED
    done = machine.update(_head(44.0), _torso(0.0), 5.0)
    assert done.head.elapsed_seconds == 5.0
    assert done.head.status == TRACK_ABNORMAL


def test_frame_rate_does_not_replace_the_clock():
    """帧率高低都不改变按时间戳计算的结果。"""
    fast = _machine()
    fast.update(_head(44.0), _torso(0.0), 0.0)
    for index in range(1, 90):
        tracking = fast.update(_head(44.0), _torso(0.0), index / 30)
    assert tracking.head.elapsed_seconds < HEAD_ABNORMAL_DURATION_SECONDS
    assert tracking.head.status == TRACK_SUSPECTED

    slow = _machine()
    slow.update(_head(44.0), _torso(0.0), 10.0)
    jumped = slow.update(_head(44.0), _torso(0.0), 10.0 + HEAD_ABNORMAL_DURATION_SECONDS)
    assert jumped.head.status == TRACK_ABNORMAL
    assert jumped.head.elapsed_seconds == HEAD_ABNORMAL_DURATION_SECONDS


def test_values_near_threshold_do_not_flicker():
    """指标在进入阈值附近波动时，不清除已经开始的累计。"""
    machine = _machine()
    above = HEAD_FORWARD_ANGLE_THRESHOLD - 0.01
    between = (HEAD_FORWARD_ANGLE_THRESHOLD + HEAD_FORWARD_RECOVERY_ANGLE) / 2
    machine.update(_head(above), _torso(0.0), 0.0)
    held = machine.update(_head(between), _torso(0.0), 1.0)
    assert between >= HEAD_FORWARD_ANGLE_THRESHOLD
    assert held.head.status == TRACK_SUSPECTED
    assert held.head.elapsed_seconds == 1.0
    still = machine.update(_head(above), _torso(0.0), 2.0)
    assert still.head.status == TRACK_SUSPECTED
    assert still.head.elapsed_seconds == 2.0

    idle = _machine()
    staying = idle.update(_head(between), _torso(0.0), 0.0)
    assert staying.head.status == TRACK_NORMAL


def test_reset_starts_timing_over():
    """重置后重新从 SUSPECTED 和 0 秒开始。"""
    machine = _machine()
    machine.update(_head(44.0), _torso(0.0), 0.0)
    machine.update(_head(44.0), _torso(0.0), HEAD_ABNORMAL_DURATION_SECONDS)
    machine.reset()
    tracking = machine.update(_head(44.0), _torso(30.0), 100.0)
    assert tracking.head.status == TRACK_SUSPECTED
    assert tracking.head.elapsed_seconds == 0
    assert tracking.head.started_at == 100.0
    assert tracking.torso.status == TRACK_SUSPECTED
    assert tracking.torso.elapsed_seconds == 0
