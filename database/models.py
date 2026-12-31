"""历史记录使用的内存数据结构。这里没有 SQL。"""

from dataclasses import dataclass


SESSION_RUNNING = "running"
SESSION_COMPLETED = "completed"
SESSION_INTERRUPTED = "interrupted"

PART_HEAD = "头部"
PART_TORSO = "躯干"
EVENT_ABNORMAL_STARTED = "abnormal_started"
EVENT_RECOVERED = "recovered"

SESSION_STATUS_LABELS = {
    SESSION_RUNNING: "进行中",
    SESSION_COMPLETED: "已完成",
    SESSION_INTERRUPTED: "异常结束",
}


@dataclass(frozen=True)
class SessionRecord:
    """一条监测会话。"""

    id: int
    start_time: str
    end_time: str | None
    duration_seconds: float
    status: str
    created_at: str


@dataclass(frozen=True)
class PostureEventRecord:
    """一次头部或躯干的异常开始或恢复。"""

    id: int
    session_id: int
    body_part: str
    event_type: str
    event_time: str
    value: float | None


@dataclass(frozen=True)
class SedentaryEventRecord:
    """一次新的久坐提醒。"""

    id: int
    session_id: int
    event_time: str
    accumulated_seconds: float


@dataclass(frozen=True)
class DailyDuration:
    """某一天已经存在的监测时长。没有记录的日期不会出现在这里。"""

    day: str
    duration_seconds: float


@dataclass(frozen=True)
class DailyPostureCounts:
    """某一天的异常开始次数。次数来自当天已有会话，没有会话的日期不出现。"""

    day: str
    head_count: int
    torso_count: int


@dataclass(frozen=True)
class HistorySummary:
    """统计页直接显示的查询结果。"""

    session_count: int
    duration_seconds: float
    head_abnormal_count: int
    torso_abnormal_count: int
    sedentary_count: int
    recent: tuple[SessionRecord, ...]
    daily_durations: tuple[DailyDuration, ...]
    daily_posture: tuple[DailyPostureCounts, ...]
    error: str = ""


def empty_summary(error: str = "") -> HistorySummary:
    """没有记录或查询失败时的结果。失败时带上错误说明。"""
    return HistorySummary(0, 0.0, 0, 0, 0, (), (), (), error)
