"""颈部活动指导。

按预设顺序切换轻度活动，并用调用方传入的单调时间戳倒计时。
不读取摄像头，也不改坐姿状态、前倾提醒或久坐计时。
"""

import math
from dataclasses import dataclass

from config.settings import (
    NECK_FINISH_SECONDS,
    NECK_RELAX_SECONDS,
    NECK_SHOULDER_SECONDS,
    NECK_TILT_SECONDS,
    NECK_TURN_SECONDS,
)

IDLE = "IDLE"
RUNNING = "RUNNING"
PAUSED = "PAUSED"
COMPLETED = "COMPLETED"

COMPLETION_MESSAGE = "本次颈部活动已完成"
SAFETY_TEXT = (
    "动作应在舒适范围内进行。\n"
    "出现疼痛、头晕、麻木或其他不适时立即停止。\n"
    "不要强行拉扯颈部。\n"
    "本功能仅提供日常活动指导，不用于诊断或治疗颈椎疾病。"
)

_REASON_INVALID = "时间戳无效"
_REASON_REVERSED = "时间戳倒退"


@dataclass(frozen=True)
class NeckExercise:
    """一个预设动作。服务不判断用户有没有做标准。"""

    name: str
    instruction: str
    duration_seconds: float


def default_exercises() -> tuple[NeckExercise, ...]:
    """默认的五步轻度活动。两个“自然放松”的说明不同。"""
    return (
        NeckExercise(
            "自然放松",
            "坐直或站立，双肩自然下垂，保持头部处于舒适的自然位置。动作应缓慢，不追求最大幅度。",
            NECK_RELAX_SECONDS,
        ),
        NeckExercise(
            "缓慢转头",
            "在舒适范围内缓慢向一侧转头，再回到中间，换另一侧。不要快速甩头。",
            NECK_TURN_SECONDS,
        ),
        NeckExercise(
            "轻柔侧倾",
            "头部缓慢向一侧倾斜，回到中间后换另一侧，不要用手强行拉扯。",
            NECK_TILT_SECONDS,
        ),
        NeckExercise(
            "肩部放松",
            "缓慢抬起双肩，再自然放下，重复数次。",
            NECK_SHOULDER_SECONDS,
        ),
        NeckExercise(
            "自然放松",
            "回到舒适坐姿或站姿，放松肩颈，正常呼吸。",
            NECK_FINISH_SECONDS,
        ),
    )


@dataclass(frozen=True)
class NeckExerciseSnapshot:
    """界面直接显示的活动快照。剩余时间由服务算好。"""

    state: str
    exercise_index: int
    exercise_count: int
    name: str
    instruction: str
    duration_seconds: float
    remaining_seconds: float
    step_text: str
    progress_text: str
    completed: bool
    entered_new_exercise: bool
    completion_text: str
    reason: str


class NeckExerciseService:
    """管理一轮颈部活动的顺序、暂停和倒计时。"""

    def __init__(self, exercises: tuple[NeckExercise, ...] | list[NeckExercise] | None = None):
        chosen = tuple(default_exercises() if exercises is None else exercises)
        if not chosen:
            raise ValueError("颈部活动至少需要一个动作。")
        for item in chosen:
            if not isinstance(item.duration_seconds, (int, float)) or isinstance(item.duration_seconds, bool):
                raise ValueError("动作时长必须是数字。")
            if not math.isfinite(item.duration_seconds) or item.duration_seconds <= 0:
                raise ValueError("动作时长必须大于 0。")
        self._exercises = chosen
        self._state = IDLE
        self._index = -1
        self._remaining = 0.0
        self._anchor: float | None = None
        self._mark: float | None = None
        self._entered = False
        self._reason = ""

    def start(self) -> NeckExerciseSnapshot:
        """开始新的一轮，并清掉上一轮的进度。"""
        self._state = RUNNING
        self._index = 0
        self._remaining = self._exercises[0].duration_seconds
        self._anchor = None
        self._mark = None
        self._entered = True
        self._reason = ""
        return self.snapshot()

    def pause(self, timestamp: float) -> NeckExerciseSnapshot:
        """暂停。先结算到这个时间戳，暂停之后不再减少剩余时间。"""
        if self._state != RUNNING:
            return self.snapshot()
        if not self._accept(timestamp):
            return self.snapshot()
        self._consume(timestamp)
        if self._state == RUNNING:
            self._state = PAUSED
        self._anchor = None
        return self.snapshot()

    def resume(self, timestamp: float) -> NeckExerciseSnapshot:
        """从暂停前的剩余时间继续。暂停区间不计入。"""
        if self._state != PAUSED:
            return self.snapshot()
        if not self._accept(timestamp):
            return self.snapshot()
        self._state = RUNNING
        self._anchor = timestamp
        self._mark = timestamp
        self._entered = False
        self._reason = ""
        return self.snapshot()

    def skip_current(self, timestamp: float) -> NeckExerciseSnapshot:
        """立即结束当前动作。进行中或暂停时都可以跳过。"""
        if self._state not in (RUNNING, PAUSED):
            return self.snapshot()
        if not self._accept(timestamp):
            return self.snapshot()
        self._enter_next(keep_paused=self._state == PAUSED, timestamp=timestamp)
        return self.snapshot()

    def stop(self) -> NeckExerciseSnapshot:
        """结束活动并回到未开始。可以重复调用。"""
        self._clear()
        return self.snapshot()

    def update(self, timestamp: float) -> NeckExerciseSnapshot:
        """按单调时间戳减少剩余时间。暂停、完成和未开始时不推进。"""
        if self._state != RUNNING:
            return self.snapshot()
        if not self._accept(timestamp):
            return self.snapshot()
        self._consume(timestamp)
        return self.snapshot()

    def snapshot(self) -> NeckExerciseSnapshot:
        exercise = self._current()
        completed = self._state == COMPLETED
        count = len(self._exercises)
        if self._state == IDLE:
            progress_current = 0
        elif completed:
            progress_current = count
        else:
            progress_current = self._index + 1
        if self._state == IDLE:
            step_text = "未开始"
            name = "未开始"
            instruction = self._introduction()
            duration = 0.0
            remaining = 0.0
        else:
            step_text = f"第 {self._index + 1} / {count} 项"
            name = exercise.name if exercise is not None else ""
            instruction = exercise.instruction if exercise is not None else ""
            duration = exercise.duration_seconds if exercise is not None else 0.0
            remaining = 0.0 if completed else max(0.0, self._remaining)
        return NeckExerciseSnapshot(
            state=self._state,
            exercise_index=self._index,
            exercise_count=count,
            name=name,
            instruction=instruction,
            duration_seconds=duration,
            remaining_seconds=remaining,
            step_text=step_text,
            progress_text=f"整体进度 {progress_current} / {count}",
            completed=completed,
            entered_new_exercise=self._entered,
            completion_text=COMPLETION_MESSAGE if completed else "",
            reason=self._reason,
        )

    def _clear(self) -> None:
        self._state = IDLE
        self._index = -1
        self._remaining = 0.0
        self._anchor = None
        self._mark = None
        self._entered = False
        self._reason = ""

    def _current(self) -> NeckExercise | None:
        if self._index < 0 or self._index >= len(self._exercises):
            return None
        return self._exercises[self._index]

    def _introduction(self) -> str:
        lines = [
            f"{index + 1}. {item.name}（{self._seconds_label(item.duration_seconds)}）"
            for index, item in enumerate(self._exercises)
        ]
        return "本次活动依次为：\n" + "\n".join(lines)

    def _accept(self, timestamp: float) -> bool:
        problem = _timestamp_problem(timestamp)
        if problem is None and self._mark is not None and timestamp < self._mark:
            problem = _REASON_REVERSED
        self._reason = problem or ""
        return problem is None

    def _consume(self, timestamp: float) -> None:
        self._entered = False
        self._reason = ""
        if self._anchor is None:
            self._anchor = timestamp
            self._mark = timestamp
            return
        delta = timestamp - self._anchor
        self._anchor = timestamp
        self._mark = timestamp
        if delta <= 0:
            return
        while self._state == RUNNING and delta > 0:
            if delta + 1e-9 < self._remaining:
                self._remaining -= delta
                if self._remaining < 0:
                    self._remaining = 0.0
                return
            delta -= self._remaining
            if delta < 0:
                delta = 0.0
            self._enter_next(keep_paused=False, timestamp=timestamp)
            if self._state != RUNNING or delta <= 1e-12:
                return

    def _enter_next(self, keep_paused: bool, timestamp: float) -> None:
        self._mark = timestamp
        if self._index + 1 >= len(self._exercises):
            self._state = COMPLETED
            self._remaining = 0.0
            self._anchor = None
            self._entered = False
            return
        self._index += 1
        self._remaining = self._exercises[self._index].duration_seconds
        self._entered = True
        if keep_paused:
            self._state = PAUSED
            self._anchor = None
        else:
            self._state = RUNNING
            self._anchor = timestamp

    @staticmethod
    def _seconds_label(seconds: float) -> str:
        if float(seconds).is_integer():
            return f"{int(seconds)} 秒"
        return f"{seconds:g} 秒"


def _timestamp_problem(timestamp: float) -> str | None:
    if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)):
        return _REASON_INVALID
    if not math.isfinite(float(timestamp)):
        return _REASON_INVALID
    return None
