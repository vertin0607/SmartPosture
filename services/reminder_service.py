"""头部和躯干的坐姿提醒。

只消费状态机给出的状态，不重新判断坐姿，也不累计异常时长。
疑似时发出轻度提醒，持续异常时按当前视角说明具体问题。
冷却记录的是上一次出声时间，和异常是否仍在持续是两件事。
轻度提醒和明确提醒分开计冷却，从疑似升级为持续异常时可以马上改口。
"""

import math
from dataclasses import dataclass

from config.settings import (
    HEAD_REMINDER_COOLDOWN_SECONDS,
    TORSO_REMINDER_COOLDOWN_SECONDS,
)
from core.posture_state_machine import (
    TRACK_ABNORMAL,
    TRACK_NORMAL,
    TRACK_SUSPECTED,
    PostureTracking,
)

HEAD_FORWARD = "HEAD_FORWARD"
TORSO_FORWARD = "TORSO_FORWARD"
LEVEL_MILD = "mild"
LEVEL_STRONG = "strong"

HEAD_REMINDER_MESSAGE = "头部已经持续前倾，像是低头驼背，请把头收回，让耳朵回到肩膀上方。"
TORSO_REMINDER_MESSAGE = "上身已经持续前倾，已经是驼背坐姿，请把腰背坐直。"

_MILD_MESSAGES = {
    ("head", "side"): "坐姿不太良好，头部有点前倾，可以把头坐正。",
    ("torso", "side"): "坐姿不太良好，上身有点前倾，可以把腰背坐直。",
    ("head", "front"): "坐姿不太良好，头部有点下沉，可以把头抬起来坐正。",
    ("torso", "front"): "坐姿不太良好，上身有点歪，可以把身体坐正。",
    ("head", "back"): "坐姿不太良好，头部有点下沉，可以把头抬起来坐正。",
    ("torso", "back"): "坐姿不太良好，上身有点歪，可以把身体坐正。",
    ("head", "top"): "坐姿不太良好，头有点往前探，可以把头收回坐正。",
    ("torso", "top"): "坐姿不太良好，上身有点偏离，可以把身体坐正。",
}
_STRONG_MESSAGES = {
    ("head", "side"): HEAD_REMINDER_MESSAGE,
    ("torso", "side"): TORSO_REMINDER_MESSAGE,
    ("head", "front"): "头部已经明显下沉，坐姿不标准，请把头抬起来坐正。",
    ("torso", "front"): "上身已经明显歪斜，坐姿不标准，请把身体坐正。",
    ("head", "back"): "头部已经明显下沉，坐姿不标准，请把头抬起来坐正。",
    ("torso", "back"): "上身已经明显歪斜，坐姿不标准，请把身体坐正。",
    ("head", "top"): "头已经明显往前探，坐姿不标准，请把头收回坐正。",
    ("torso", "top"): "上身已经明显偏离，坐姿不标准，请把身体坐正。",
}

_REASON_COOLDOWN = "仍处于冷却期"
_REASON_TIME_REVERSED = "时间戳倒退"
_REASON_TIME_INVALID = "时间戳无效"


def reminder_message(part: str, view: str, level: str) -> str:
    """按部位、视角和提醒轻重选出要说的话。"""
    table = _STRONG_MESSAGES if level == LEVEL_STRONG else _MILD_MESSAGES
    key = (part, view if view in ("side", "front", "back", "top") else "side")
    return table[key]


@dataclass(frozen=True)
class ReminderDecision:
    """一次是否出声的决定。allowed 为真时才应该播放。"""

    kind: str
    message: str
    timestamp: float
    allowed: bool
    reason: str
    level: str = LEVEL_STRONG


@dataclass(frozen=True)
class ReminderResult:
    """同一时间戳上头部和躯干各自的决定。"""

    head: ReminderDecision
    torso: ReminderDecision

    @property
    def triggered(self) -> tuple[ReminderDecision, ...]:
        return tuple(item for item in (self.head, self.torso) if item.allowed)


class _ReminderChannel:
    """一个部位的冷却记录。轻度和明确提醒分开记。"""

    def __init__(self, kind: str, part: str, cooldown: float):
        if cooldown <= 0:
            raise ValueError(f"{kind} 的提醒冷却时间必须大于 0。")
        self.kind = kind
        self.part = part
        self.cooldown = cooldown
        self.last_mild_at: float | None = None
        self.last_strong_at: float | None = None

    def reset(self) -> None:
        self.last_mild_at = None
        self.last_strong_at = None

    def evaluate(self, status: str, timestamp: float, view: str) -> ReminderDecision:
        if status == TRACK_NORMAL:
            # 一次异常结束后，下一次提醒按首次处理。
            self.reset()
        if status == TRACK_SUSPECTED:
            return self._maybe_alert(timestamp, view, LEVEL_MILD, self.last_mild_at)
        if status == TRACK_ABNORMAL:
            return self._maybe_alert(timestamp, view, LEVEL_STRONG, self.last_strong_at)
        return self._decision(timestamp, False, f"当前状态不是需要提醒的坐姿：{status}", LEVEL_MILD, view)

    def _maybe_alert(self, timestamp: float, view: str, level: str, last_at: float | None) -> ReminderDecision:
        if last_at is None or timestamp - last_at >= self.cooldown:
            if level == LEVEL_MILD:
                self.last_mild_at = timestamp
            else:
                self.last_strong_at = timestamp
            return self._decision(timestamp, True, "", level, view)
        return self._decision(timestamp, False, _REASON_COOLDOWN, level, view)

    def _decision(self, timestamp: float, allowed: bool, reason: str, level: str, view: str) -> ReminderDecision:
        return ReminderDecision(
            self.kind,
            reminder_message(self.part, view, level),
            timestamp,
            allowed,
            reason,
            level,
        )


class ReminderService:
    """根据持续状态决定是否发出头部或躯干提醒。"""

    def __init__(
        self,
        head_cooldown: float = HEAD_REMINDER_COOLDOWN_SECONDS,
        torso_cooldown: float = TORSO_REMINDER_COOLDOWN_SECONDS,
    ):
        self._head = _ReminderChannel(HEAD_FORWARD, "head", head_cooldown)
        self._torso = _ReminderChannel(TORSO_FORWARD, "torso", torso_cooldown)
        self._last_timestamp: float | None = None

    def update(self, tracking: PostureTracking, timestamp: float, view: str = "side") -> ReminderResult:
        """用调用方给出的单调时间戳处理一帧。不会主动等待。"""
        problem = self._timestamp_problem(timestamp)
        if problem is not None:
            return ReminderResult(
                self._head._decision(timestamp, False, problem, LEVEL_MILD, view),
                self._torso._decision(timestamp, False, problem, LEVEL_MILD, view),
            )
        self._last_timestamp = timestamp
        return ReminderResult(
            self._head.evaluate(tracking.head.status, timestamp, view),
            self._torso.evaluate(tracking.torso.status, timestamp, view),
        )

    def reset(self) -> None:
        """结束一次预览时清掉冷却，避免影响下一次打开。"""
        self._last_timestamp = None
        self._head.reset()
        self._torso.reset()

    def _timestamp_problem(self, timestamp: float) -> str | None:
        if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)):
            return _REASON_TIME_INVALID
        if not math.isfinite(timestamp):
            return _REASON_TIME_INVALID
        if self._last_timestamp is not None and timestamp < self._last_timestamp:
            return _REASON_TIME_REVERSED
        return None


def play_system_beep() -> bool:
    """播放一声系统提示音。调用后立即返回，不按帧创建线程。"""
    try:
        import winsound

        winsound.MessageBeep(winsound.MB_ICONASTERISK)
    except (RuntimeError, ImportError, AttributeError):
        return False
    return True
