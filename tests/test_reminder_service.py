"""提醒冷却测试。使用手动时间戳，不打开摄像头，也不播放声音。"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import (  # noqa: E402
    HEAD_ABNORMAL_DURATION_SECONDS,
    HEAD_REMINDER_COOLDOWN_SECONDS,
    POSTURE_UNKNOWN_GRACE_SECONDS,
)
from core.posture_analyzer import PostureIndicator  # noqa: E402
from core.posture_state_machine import (  # noqa: E402
    TRACK_ABNORMAL,
    TRACK_NORMAL,
    TRACK_SUSPECTED,
    TRACK_UNKNOWN,
    ChannelState,
    PostureStateMachine,
    PostureTracking,
)
from services.reminder_service import (  # noqa: E402
    HEAD_FORWARD,
    HEAD_REMINDER_MESSAGE,
    TORSO_FORWARD,
    TORSO_REMINDER_MESSAGE,
    ReminderService,
)


def _channel(name: str, status: str) -> ChannelState:
    return ChannelState(
        name=name,
        status=status,
        sustained=status == TRACK_ABNORMAL,
        started_at=None,
        elapsed_seconds=0.0,
        remaining_seconds=None,
        last_valid_time=None,
        invalid_reason="",
    )


def _tracking(head_status: str, torso_status: str = TRACK_NORMAL) -> PostureTracking:
    return PostureTracking(_channel("head", head_status), _channel("torso", torso_status))


def _service() -> ReminderService:
    return ReminderService()


def test_initial_normal_does_not_remind():
    """初始正常状态不触发提醒。"""
    result = _service().update(_tracking(TRACK_NORMAL), 0.0)
    assert result.head.allowed is False
    assert result.torso.allowed is False
    assert result.triggered == ()


def test_suspected_gives_a_mild_reminder():
    """疑似时立刻给出轻度提醒，并按部位说明怎么坐正。"""
    result = _service().update(_tracking(TRACK_SUSPECTED, TRACK_SUSPECTED), 0.0)
    assert result.head.allowed is True
    assert result.torso.allowed is True
    assert result.head.level == "mild"
    assert "坐姿不太良好" in result.head.message
    assert "坐正" in result.head.message
    assert "坐直" in result.torso.message
    assert "驼背" not in result.head.message
    assert "驼背" not in result.torso.message


def test_first_abnormal_reminds_immediately():
    """首次进入持续前倾立即提醒。"""
    result = _service().update(_tracking(TRACK_ABNORMAL), 3.5)
    assert result.head.allowed is True
    assert result.head.kind == HEAD_FORWARD
    assert result.head.message == HEAD_REMINDER_MESSAGE
    assert result.head.level == "strong"
    assert "驼背" in result.head.message
    assert result.head.timestamp == 3.5
    assert result.head.reason == ""
    assert result.torso.allowed is False


def test_cooldown_suppresses_repeat_while_still_abnormal():
    """冷却期内持续异常不重复提醒，但状态本身仍是异常。"""
    service = _service()
    service.update(_tracking(TRACK_ABNORMAL), 0.0)
    result = service.update(_tracking(TRACK_ABNORMAL), 10.0)
    assert result.head.allowed is False
    assert result.head.reason == "仍处于冷却期"
    assert result.head.timestamp == 10.0


def test_reminder_is_allowed_again_after_cooldown():
    """冷却结束后如果仍是持续前倾，可以再次提醒。"""
    service = _service()
    service.update(_tracking(TRACK_ABNORMAL), 0.0)
    early = service.update(_tracking(TRACK_ABNORMAL), HEAD_REMINDER_COOLDOWN_SECONDS - 0.1)
    assert early.head.allowed is False
    again = service.update(_tracking(TRACK_ABNORMAL), HEAD_REMINDER_COOLDOWN_SECONDS)
    assert again.head.allowed is True
    assert again.head.timestamp == HEAD_REMINDER_COOLDOWN_SECONDS


def test_head_and_torso_cooldowns_are_independent():
    """头部冷却不会挡住躯干的首次提醒。"""
    service = _service()
    first = service.update(_tracking(TRACK_ABNORMAL, TRACK_NORMAL), 0.0)
    assert first.head.allowed is True
    assert first.torso.allowed is False
    second = service.update(_tracking(TRACK_ABNORMAL, TRACK_ABNORMAL), 30.0)
    assert second.head.allowed is False
    assert second.torso.allowed is True
    assert second.torso.kind == TORSO_FORWARD
    assert second.torso.message == TORSO_REMINDER_MESSAGE
    assert "驼背" in second.torso.message


def test_normal_recovery_allows_a_new_first_reminder():
    """恢复正常后，下一次持续前倾不再沿用上一次的冷却。"""
    service = _service()
    service.update(_tracking(TRACK_ABNORMAL), 0.0)
    service.update(_tracking(TRACK_NORMAL), 10.0)
    result = service.update(_tracking(TRACK_ABNORMAL), 11.0)
    assert result.head.allowed is True
    assert result.head.timestamp == 11.0


def test_unknown_does_not_remind_or_clear_cooldown():
    """无法判断不触发提醒，也不会像正常状态那样清掉冷却。"""
    service = _service()
    service.update(_tracking(TRACK_ABNORMAL), 0.0)
    unknown = service.update(_tracking(TRACK_UNKNOWN), 10.0)
    assert unknown.head.allowed is False
    assert "UNKNOWN" in unknown.head.reason
    again = service.update(_tracking(TRACK_ABNORMAL), 20.0)
    assert again.head.allowed is False
    assert again.head.reason == "仍处于冷却期"


def test_unknown_then_new_abnormal_follows_state_machine_rules():
    """UNKNOWN 清掉持续计时后，未经满持续时间不能提醒；再次持续前倾仍受冷却约束。"""
    machine = PostureStateMachine()
    service = ReminderService()
    forward = PostureIndicator("head", 0.3, "度", "疑似前倾", True, "", ())
    calm = PostureIndicator("torso", 0.0, "度", "正常范围", True, "", ())
    unknown = PostureIndicator("head", None, "度", "无法判断", False, "方向无法可靠判断", ())

    def step(head, torso, timestamp):
        tracking = machine.update(head, torso, timestamp)
        return tracking, service.update(tracking, timestamp)

    _, first = step(forward, calm, 0.0)
    tracking, started = step(forward, calm, HEAD_ABNORMAL_DURATION_SECONDS)
    assert tracking.head.status == TRACK_ABNORMAL
    assert started.head.allowed is True

    tracking, during_grace = step(unknown, calm, HEAD_ABNORMAL_DURATION_SECONDS + 0.2)
    assert tracking.head.status == TRACK_ABNORMAL
    assert during_grace.head.allowed is False

    cleared_at = HEAD_ABNORMAL_DURATION_SECONDS + POSTURE_UNKNOWN_GRACE_SECONDS + 0.1
    tracking, cleared = step(unknown, calm, cleared_at)
    assert tracking.head.status == TRACK_UNKNOWN
    assert cleared.head.allowed is False

    tracking, rebuilding = step(forward, calm, cleared_at)
    assert tracking.head.status == TRACK_SUSPECTED
    assert rebuilding.head.allowed is False

    tracking, renewed = step(forward, calm, cleared_at + HEAD_ABNORMAL_DURATION_SECONDS)
    assert tracking.head.status == TRACK_ABNORMAL
    assert renewed.head.allowed is False
    assert renewed.head.reason == "仍处于冷却期"


def test_uneven_timestamps_use_elapsed_time_for_cooldown():
    """冷却按时间戳差值计算，不按帧数计算。"""
    service = _service()
    assert service.update(_tracking(TRACK_ABNORMAL), 0.0).head.allowed is True
    assert service.update(_tracking(TRACK_ABNORMAL), 0.2).head.allowed is False
    assert service.update(_tracking(TRACK_ABNORMAL), 59.9).head.allowed is False
    allowed = service.update(_tracking(TRACK_ABNORMAL), 60.0)
    assert allowed.head.allowed is True
    assert allowed.head.timestamp == 60.0


def test_reversed_or_invalid_timestamp_does_not_repeat_reminder():
    """时间戳倒退或无效时不重复提醒，也不推进冷却。"""
    service = _service()
    assert service.update(_tracking(TRACK_ABNORMAL), 10.0).head.allowed is True
    reversed_time = service.update(_tracking(TRACK_ABNORMAL), 9.0)
    assert reversed_time.head.allowed is False
    assert reversed_time.head.reason == "时间戳倒退"
    invalid = service.update(_tracking(TRACK_ABNORMAL), float("nan"))
    assert invalid.head.allowed is False
    assert invalid.torso.allowed is False
    assert invalid.head.reason == "时间戳无效"
    still_cooling = service.update(_tracking(TRACK_ABNORMAL), 15.0)
    assert still_cooling.head.allowed is False
    assert still_cooling.head.reason == "仍处于冷却期"


def test_triggered_event_carries_kind_message_and_time():
    """允许触发的事件带有类型、内容和触发时间。"""
    result = _service().update(_tracking(TRACK_NORMAL, TRACK_ABNORMAL), 8.0)
    event = result.triggered[0]
    assert event.kind == TORSO_FORWARD
    assert event.message == TORSO_REMINDER_MESSAGE
    assert event.timestamp == 8.0
    assert event.allowed is True


def test_mild_reminder_does_not_block_the_later_strong_reminder():
    """疑似时的轻度提醒不会挡住随后持续异常的明确提醒。"""
    service = _service()
    mild = service.update(_tracking(TRACK_SUSPECTED), 0.0)
    assert mild.head.allowed is True
    assert mild.head.level == "mild"
    strong = service.update(_tracking(TRACK_ABNORMAL), 5.0)
    assert strong.head.allowed is True
    assert strong.head.level == "strong"
    assert "驼背" in strong.head.message


def test_front_view_reminder_follows_the_visible_problem():
    """正面看不到侧面驼背角时，提醒改说下沉和歪斜。"""
    mild = _service().update(_tracking(TRACK_SUSPECTED, TRACK_SUSPECTED), 0.0, "front")
    assert "下沉" in mild.head.message
    assert "歪" in mild.torso.message
    strong = _service().update(_tracking(TRACK_ABNORMAL, TRACK_ABNORMAL), 0.0, "front")
    assert "坐姿不标准" in strong.head.message
    assert "歪斜" in strong.torso.message
    assert "驼背" not in strong.torso.message
