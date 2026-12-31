"""把监测会话、坐姿变化和久坐提醒写入 SQLite。

写入失败只记日志。调用方仍继续监测。
时长用单调时钟累计，暂停区间不加进去，也不用开始和结束的日历时间相减。
"""

import logging
import math
import time
from datetime import datetime

from database.db_manager import Database
from database.models import (
    EVENT_ABNORMAL_STARTED,
    EVENT_RECOVERED,
    PART_HEAD,
    PART_TORSO,
    SESSION_COMPLETED,
    SESSION_INTERRUPTED,
    HistorySummary,
    empty_summary,
)
from database.repositories import (
    PostureEventRepository,
    SedentaryEventRepository,
    SessionRepository,
    StatisticsRepository,
)
from utils.logger import setup_logger


def local_now() -> str:
    """本地可读时间。它只用于记录发生时刻，不用于计算监测时长。"""
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")


class HistoryRecorder:
    """一次界面监测会话对应一条数据库会话。"""

    def __init__(
        self,
        database: Database,
        clock=None,
        now=None,
        logger: logging.Logger | None = None,
    ):
        self._database = database
        self._clock = clock or time.monotonic
        self._now = now or local_now
        self._logger = logger or setup_logger()
        self._sessions = SessionRepository(database)
        self._posture = PostureEventRepository(database)
        self._sedentary = SedentaryEventRepository(database)
        self._statistics = StatisticsRepository(database)
        self._session_id: int | None = None
        self._accumulated = 0.0
        self._segment_start: float | None = None
        self._open = {PART_HEAD: False, PART_TORSO: False}
        try:
            database.recover_abandoned_sessions()
        except Exception:
            self._logger.exception("整理未完成的监测会话失败。")

    @property
    def session_id(self) -> int | None:
        return self._session_id

    @property
    def duration_seconds(self) -> float:
        return self._accumulated

    def begin_session(self) -> None:
        """开始一条新会话。上一轮如果还开着，先按异常结束处理。"""
        if self._session_id is not None:
            self.finish_session(SESSION_INTERRUPTED)
        self._accumulated = 0.0
        self._segment_start = self._read_clock()
        self._open = {PART_HEAD: False, PART_TORSO: False}
        try:
            moment = self._now()
            self._session_id = self._sessions.insert_running(moment, moment)
        except Exception:
            self._logger.exception("创建监测会话失败。")
            self._session_id = None

    def pause_session(self) -> None:
        """暂停时停表。状态机被重置不当作恢复正常。"""
        self._bank(keep_running=False)
        self._open = {PART_HEAD: False, PART_TORSO: False}
        self._write_duration()

    def resume_session(self) -> None:
        """恢复后从原累计时长继续。"""
        if self._session_id is None:
            return
        self._segment_start = self._read_clock()

    def flush(self) -> None:
        """把当前累计时长写进数据库，计时不中断。"""
        self._bank(keep_running=True)
        self._write_duration()

    def finish_session(self, status: str = SESSION_COMPLETED) -> None:
        """结束会话。正常停止记为已完成，意外退出记为异常结束。"""
        self._bank(keep_running=False)
        session_id = self._session_id
        duration = self._accumulated
        self._session_id = None
        self._open = {PART_HEAD: False, PART_TORSO: False}
        if session_id is None:
            return
        end_time = None if status == SESSION_INTERRUPTED else self._now()
        try:
            self._sessions.close_session(session_id, end_time, duration, status)
        except Exception:
            self._logger.exception("结束监测会话失败。")

    def observe_posture(self, tracking, head=None, torso=None) -> None:
        """只在进入持续异常或从持续异常恢复到正常时写一行。"""
        if self._session_id is None or tracking is None:
            return
        self._observe_part(PART_HEAD, tracking.head.status, head)
        self._observe_part(PART_TORSO, tracking.torso.status, torso)

    def record_sedentary(self, event) -> None:
        """新的久坐提醒写一行。确认活动不会删掉这一行。"""
        if self._session_id is None or event is None:
            return
        try:
            self._sedentary.insert(
                self._session_id,
                self._now(),
                float(getattr(event, "elapsed_seconds", 0.0)),
            )
        except Exception:
            self._logger.exception("保存久坐提醒失败。")

    def summary(self) -> HistorySummary:
        try:
            return self._statistics.summary()
        except Exception:
            self._logger.exception("读取历史统计失败。")
            return empty_summary("统计数据读取失败，请查看日志。")

    def _observe_part(self, part: str, status: str, indicator) -> None:
        if status == "ABNORMAL":
            if self._open[part]:
                return
            if self._insert_posture(part, EVENT_ABNORMAL_STARTED, indicator):
                self._open[part] = True
            return
        if status == "NORMAL" and self._open[part]:
            if self._insert_posture(part, EVENT_RECOVERED, indicator):
                self._open[part] = False
            return
        if status == "UNKNOWN":
            self._open[part] = False

    def _insert_posture(self, part: str, event_type: str, indicator) -> bool:
        try:
            self._posture.insert(
                self._session_id,
                part,
                event_type,
                self._now(),
                _indicator_value(indicator),
            )
            return True
        except Exception:
            self._logger.exception("保存坐姿事件失败。")
            try:
                self._database.rollback()
            except Exception:
                self._logger.exception("回滚坐姿事件失败。")
            return False

    def _write_duration(self) -> None:
        if self._session_id is None:
            return
        try:
            self._sessions.update_duration(self._session_id, self._accumulated)
        except Exception:
            self._logger.exception("更新监测时长失败。")

    def _bank(self, keep_running: bool) -> None:
        if self._segment_start is None:
            return
        now = self._read_clock()
        if now is None:
            return
        delta = now - self._segment_start
        if delta > 0:
            self._accumulated += delta
        elif delta < 0:
            return
        self._segment_start = now if keep_running else None

    def _read_clock(self) -> float | None:
        try:
            value = self._clock()
        except Exception:
            self._logger.exception("读取单调时钟失败。")
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        if not math.isfinite(float(value)):
            return None
        return float(value)


def _indicator_value(indicator) -> float | None:
    if indicator is None or not getattr(indicator, "valid", False):
        return None
    value = getattr(indicator, "value", None)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(float(value)):
        return None
    return float(value)
