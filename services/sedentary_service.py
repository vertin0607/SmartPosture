"""久坐监测。

只根据“是否检测到人体”和调用方传入的单调时间戳累计有效监测时间。
不判断坐姿，也不使用头部或躯干提醒的冷却。
"""

import math
from dataclasses import dataclass

from config.settings import SEDENTARY_REMINDER_INTERVAL_SECONDS

SEDENTARY = "SEDENTARY"
SEDENTARY_MESSAGE = "您已连续监测较长时间，建议起身活动一下。"

_REASON_INVALID = "时间戳无效"
_REASON_REVERSED = "时间戳倒退"
_REASON_NOT_STARTED = "监测未开始"

_STATUS_IDLE = "未启动"
_STATUS_PAUSED = "监测已暂停"
_STATUS_WAITING = "等待检测到人体"
_STATUS_COUNTING = "正在累计"
_STATUS_RESTARTED = "已重新计时"


@dataclass(frozen=True)
class SedentaryEvent:
    """一个计时周期内只产生一次的久坐提醒。"""

    kind: str
    message: str
    timestamp: float
    elapsed_seconds: float


@dataclass(frozen=True)
class SedentarySnapshot:
    """界面直接显示的久坐数据。时长都由服务算好。"""

    elapsed_seconds: float
    remaining_seconds: float
    interval_seconds: float
    person_present: bool
    monitoring_paused: bool
    session_open: bool
    alerted: bool
    status_text: str
    alert_text: str
    event: SedentaryEvent | None
    reason: str


def should_play_sedentary_alert(enabled: bool, event: SedentaryEvent | None) -> bool:
    """开关关闭时不播放。没有新事件时也不播放。"""
    return bool(enabled) and event is not None


class SedentaryService:
    """累计人体处于画面中的监测时间，并在达到间隔时提醒一次。"""

    def __init__(self, interval_seconds: float = SEDENTARY_REMINDER_INTERVAL_SECONDS):
        if isinstance(interval_seconds, bool) or not isinstance(interval_seconds, (int, float)):
            raise ValueError("久坐提醒间隔必须是数字。")
        if not math.isfinite(interval_seconds) or interval_seconds <= 0:
            raise ValueError("久坐提醒间隔必须大于 0。")
        self._interval = float(interval_seconds)
        self._elapsed = 0.0
        self._segment_start: float | None = None
        self._last_timestamp: float | None = None
        self._session_open = False
        self._paused = False
        self._person_present = False
        self._alerted = False
        self._restarted = False

    def start(self) -> SedentarySnapshot:
        """开始一次监测会话，累计时间从 0 计。"""
        self._elapsed = 0.0
        self._segment_start = None
        self._last_timestamp = None
        self._session_open = True
        self._paused = False
        self._person_present = False
        self._alerted = False
        self._restarted = False
        return self.snapshot()

    def pause(self) -> SedentarySnapshot:
        """暂停监测。已累计的时间保留，暂停区间不计入。"""
        self._segment_start = None
        self._person_present = False
        self._paused = True
        return self.snapshot()

    def resume(self) -> SedentarySnapshot:
        """恢复监测。下一次检测到人体时从原累计时间继续。"""
        self._paused = False
        self._segment_start = None
        self._person_present = False
        return self.snapshot()

    def stop(self) -> SedentarySnapshot:
        """结束会话并清零。"""
        self._elapsed = 0.0
        self._segment_start = None
        self._last_timestamp = None
        self._session_open = False
        self._paused = False
        self._person_present = False
        self._alerted = False
        self._restarted = False
        return self.snapshot()

    def acknowledge_activity(self) -> SedentarySnapshot:
        """用户确认已经活动。只开启新的久坐周期，不处理坐姿提醒。"""
        self._elapsed = 0.0
        self._segment_start = None
        self._person_present = False
        self._alerted = False
        self._restarted = True
        return self.snapshot()

    def update(self, person_detected: bool, timestamp: float) -> SedentarySnapshot:
        """用一帧的人体检测结果推进计时。人离开画面时不增加时长。"""
        if not self._session_open:
            return self.snapshot(reason=_REASON_NOT_STARTED)
        problem = self._timestamp_problem(timestamp)
        if problem is not None:
            return self.snapshot(reason=problem)
        if self._last_timestamp is not None and timestamp < self._last_timestamp:
            return self.snapshot(reason=_REASON_REVERSED)
        if self._paused:
            return self.snapshot()

        event = None
        self._person_present = bool(person_detected)
        if person_detected:
            if self._segment_start is None:
                self._segment_start = timestamp
            else:
                self._elapsed += timestamp - self._segment_start
                self._segment_start = timestamp
            if self._elapsed > 0:
                self._restarted = False
        else:
            self._segment_start = None
        self._last_timestamp = timestamp
        if not self._alerted and self._elapsed >= self._interval:
            self._alerted = True
            event = SedentaryEvent(SEDENTARY, SEDENTARY_MESSAGE, timestamp, self._elapsed)
        return self.snapshot(event=event)

    def snapshot(self, event: SedentaryEvent | None = None, reason: str = "") -> SedentarySnapshot:
        remaining = max(0.0, self._interval - self._elapsed)
        return SedentarySnapshot(
            elapsed_seconds=self._elapsed,
            remaining_seconds=remaining,
            interval_seconds=self._interval,
            person_present=self._person_present,
            monitoring_paused=self._paused,
            session_open=self._session_open,
            alerted=self._alerted,
            status_text=self._status_text(),
            alert_text=SEDENTARY_MESSAGE if self._alerted else "",
            event=event,
            reason=reason,
        )

    def _status_text(self) -> str:
        if not self._session_open:
            return _STATUS_IDLE
        if self._paused:
            return _STATUS_PAUSED
        if self._restarted and self._elapsed == 0:
            return _STATUS_RESTARTED
        if not self._person_present:
            return _STATUS_WAITING
        return _STATUS_COUNTING

    def _timestamp_problem(self, timestamp: float) -> str | None:
        if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)):
            return _REASON_INVALID
        if not math.isfinite(float(timestamp)):
            return _REASON_INVALID
        return None
