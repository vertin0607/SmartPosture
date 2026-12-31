"""头部和躯干各自的持续异常状态机。

不重新做单帧几何判断。调用方传入 P04 的指标值和单调时间戳。
单帧疑似前倾只进入 SUSPECTED，持续时间达到配置后才进入 ABNORMAL。

无法判断的处理：
- 还没有任何有效判断时，无法判断直接成为 UNKNOWN，不会记成 NORMAL。
- 已经有正常、疑似或持续前倾时，短暂无法判断先保持原状态，避免画面来回闪。
- 正在 SUSPECTED 或 ABNORMAL 时，这段空隙冻结已累计秒数，不计入异常时长。
- 无法判断超过 POSTURE_UNKNOWN_GRACE_SECONDS 后进入 UNKNOWN，并清除本次累计。

恢复：
- 躯干进入累计使用原阈值，大于该值才开始或继续计时。回到正常时指标要小于或等于恢复阈值。
- 头部角度越小表示越前倾。小于进入阈值才开始或继续计时，回到恢复角度及以上才清除累计。
- 指标落在两条阈值之间时，已有累计继续，尚未开始的累计不会启动。
"""

from dataclasses import dataclass

from config.settings import (
    HEAD_ABNORMAL_DURATION_SECONDS,
    HEAD_FORWARD_ANGLE_THRESHOLD,
    HEAD_FORWARD_RECOVERY_ANGLE,
    POSTURE_UNKNOWN_GRACE_SECONDS,
    TORSO_ABNORMAL_DURATION_SECONDS,
    TORSO_FORWARD_DEGREES_THRESHOLD,
    TORSO_FORWARD_RECOVERY_DEGREES,
)
from core.posture_analyzer import PostureIndicator

TRACK_NORMAL = "NORMAL"
TRACK_SUSPECTED = "SUSPECTED"
TRACK_ABNORMAL = "ABNORMAL"
TRACK_UNKNOWN = "UNKNOWN"

STATUS_LABELS = {
    TRACK_NORMAL: "正常",
    TRACK_SUSPECTED: "疑似前倾",
    TRACK_ABNORMAL: "持续前倾",
    TRACK_UNKNOWN: "无法判断",
}


@dataclass(frozen=True)
class ChannelState:
    """一个部位的持续状态。"""

    name: str
    status: str
    sustained: bool
    started_at: float | None
    elapsed_seconds: float
    remaining_seconds: float | None
    last_valid_time: float | None
    invalid_reason: str


@dataclass(frozen=True)
class PostureTracking:
    """头部和躯干各自的状态机结果。"""

    head: ChannelState
    torso: ChannelState


class _Channel:
    """单个部位的计时器。头部和躯干不共用这里的字段。"""

    def __init__(
        self,
        name: str,
        duration: float,
        grace: float,
        enter: float,
        recover: float,
        lower_is_worse: bool = False,
    ):
        if lower_is_worse:
            if recover <= enter:
                raise ValueError(f"{name} 的恢复阈值必须高于进入阈值。")
        elif recover >= enter:
            raise ValueError(f"{name} 的恢复阈值必须低于进入阈值。")
        if duration <= 0 or grace < 0:
            raise ValueError(f"{name} 的持续时间配置无效。")
        self.name = name
        self.duration = duration
        self.grace = grace
        self.enter = enter
        self.recover = recover
        self.lower_is_worse = lower_is_worse
        self.reset()

    def reset(self) -> None:
        self.status = TRACK_NORMAL
        self.episode_origin: float | None = None
        self.clock_anchor: float | None = None
        self.banked = 0.0
        self.unknown_since: float | None = None
        self.last_valid_time: float | None = None
        self.invalid_reason = ""
        self.last_timestamp: float | None = None

    def update(self, indicator: PostureIndicator | None, now: float) -> ChannelState:
        if self.last_timestamp is not None and now < self.last_timestamp:
            return self.snapshot(self.last_timestamp)
        self.last_timestamp = now
        kind = self._kind(indicator)
        if kind == "unknown":
            reason = "未检测到人体"
            if indicator is not None and indicator.invalid_reason:
                reason = indicator.invalid_reason
            self._on_unknown(now, reason)
        elif kind == "normal":
            self._on_normal(now)
        elif kind == "hold" and self.episode_origin is None:
            self._on_normal(now)
        else:
            self._continue_episode(now)
        return self.snapshot(now)

    def snapshot(self, now: float | None = None) -> ChannelState:
        elapsed = self._elapsed(now)
        timing = self.status in (TRACK_SUSPECTED, TRACK_ABNORMAL)
        remaining = None
        if timing:
            remaining = max(0.0, self.duration - elapsed)
        return ChannelState(
            name=self.name,
            status=self.status,
            sustained=self.status == TRACK_ABNORMAL,
            started_at=self.episode_origin,
            elapsed_seconds=elapsed if timing else 0.0,
            remaining_seconds=remaining,
            last_valid_time=self.last_valid_time,
            invalid_reason=self.invalid_reason if self.status == TRACK_UNKNOWN else "",
        )

    def _kind(self, indicator: PostureIndicator | None) -> str:
        if indicator is None or not indicator.valid or indicator.value is None:
            return "unknown"
        enter = self.enter if indicator.enter_threshold is None else indicator.enter_threshold
        recover = self.recover if indicator.recover_threshold is None else indicator.recover_threshold
        lower_is_worse = self.lower_is_worse if indicator.enter_threshold is None else indicator.lower_is_worse
        if lower_is_worse:
            if indicator.value < enter:
                return "forward"
            if indicator.value >= recover:
                return "normal"
            return "hold"
        if indicator.value > enter:
            return "forward"
        if indicator.value <= recover:
            return "normal"
        return "hold"

    def _on_normal(self, now: float) -> None:
        self.episode_origin = None
        self.clock_anchor = None
        self.banked = 0.0
        self.unknown_since = None
        self.last_valid_time = now
        self.invalid_reason = ""
        self.status = TRACK_NORMAL

    def _continue_episode(self, now: float) -> None:
        self.unknown_since = None
        self.last_valid_time = now
        self.invalid_reason = ""
        if self.episode_origin is None:
            self.episode_origin = now
        if self.clock_anchor is None:
            self.clock_anchor = now
        elapsed = self._elapsed(now)
        if elapsed >= self.duration:
            self.status = TRACK_ABNORMAL
        else:
            self.status = TRACK_SUSPECTED

    def _on_unknown(self, now: float, reason: str) -> None:
        self.invalid_reason = reason
        if self.last_valid_time is None or self.status == TRACK_UNKNOWN:
            self._clear_episode()
            self.status = TRACK_UNKNOWN
            return
        if self.unknown_since is None:
            if self.status in (TRACK_SUSPECTED, TRACK_ABNORMAL):
                self._freeze()
            self.unknown_since = self.last_valid_time
        if now - self.unknown_since > self.grace:
            self._clear_episode()
            self.status = TRACK_UNKNOWN

    def _freeze(self) -> None:
        if self.clock_anchor is None:
            return
        end = self.last_valid_time if self.last_valid_time is not None else self.clock_anchor
        self.banked += max(0.0, end - self.clock_anchor)
        self.clock_anchor = None

    def _clear_episode(self) -> None:
        self.episode_origin = None
        self.clock_anchor = None
        self.banked = 0.0
        self.unknown_since = None

    def _elapsed(self, now: float | None) -> float:
        if self.clock_anchor is None or now is None:
            return self.banked
        return self.banked + max(0.0, now - self.clock_anchor)


class PostureStateMachine:
    """同时维护头部和躯干两台独立状态机。"""

    def __init__(
        self,
        head_duration: float = HEAD_ABNORMAL_DURATION_SECONDS,
        torso_duration: float = TORSO_ABNORMAL_DURATION_SECONDS,
        unknown_grace: float = POSTURE_UNKNOWN_GRACE_SECONDS,
        head_enter: float = HEAD_FORWARD_ANGLE_THRESHOLD,
        head_recover: float = HEAD_FORWARD_RECOVERY_ANGLE,
        torso_enter: float = TORSO_FORWARD_DEGREES_THRESHOLD,
        torso_recover: float = TORSO_FORWARD_RECOVERY_DEGREES,
    ):
        self._head = _Channel(
            "head",
            head_duration,
            unknown_grace,
            head_enter,
            head_recover,
            lower_is_worse=True,
        )
        self._torso = _Channel(
            "torso",
            torso_duration,
            unknown_grace,
            torso_enter,
            torso_recover,
        )

    def update(
        self,
        head: PostureIndicator | None,
        torso: PostureIndicator | None,
        timestamp: float,
    ) -> PostureTracking:
        """用外部单调时间戳推进一帧。测试不需要真实等待。"""
        return PostureTracking(
            self._head.update(head, timestamp),
            self._torso.update(torso, timestamp),
        )

    def snapshot(self) -> PostureTracking:
        return PostureTracking(self._head.snapshot(), self._torso.snapshot())

    def reset(self) -> None:
        """清除累计，下一次疑似前倾重新从 0 秒开始。"""
        self._head.reset()
        self._torso.reset()
