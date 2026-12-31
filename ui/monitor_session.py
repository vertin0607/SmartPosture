"""主窗口的监测会话。

工作线程负责摄像头和姿态推理。会话在界面线程接收信号、刷新界面，并决定是否播放提醒音。
没有提供线程工厂时，只切换界面状态，不打开摄像头。
"""

import logging
from dataclasses import replace

from PySide6.QtCore import QObject, QTimer, Signal
from database.models import SESSION_COMPLETED, SESSION_INTERRUPTED
from PySide6.QtGui import QImage

from config.settings import (
    POSTURE_CONTINUOUS_ALARM_INTERVAL_MS,
    POSTURE_CONTINUOUS_ALARM_SECONDS,
)
from core.posture_analyzer import PostureIndicator
from core.posture_state_machine import STATUS_LABELS, TRACK_ABNORMAL, PostureTracking
from services.reminder_service import ReminderDecision, play_system_beep
from services.sedentary_service import SedentaryService, should_play_sedentary_alert
from ui.display_model import format_channel
from ui.preview_notices import (
    NOTICE_NOT_STARTED,
    NOTICE_OPENING,
    NOTICE_PAUSED,
    NOTICE_WORKER_PENDING,
)
from ui.reminder_preferences import ReminderPreferences, reminder_allowed
from utils.logger import setup_logger

SESSION_IDLE = "idle"
SESSION_RUNNING = "running"
SESSION_PAUSED = "paused"

SESSION_LABELS = {
    SESSION_IDLE: "未启动",
    SESSION_RUNNING: "监测中",
    SESSION_PAUSED: "已暂停",
}


class MonitorSession(QObject):
    """界面和摄像头工作线程之间的会话。"""

    phase_changed = Signal(str)
    notice_changed = Signal(str)
    frame_changed = Signal(QImage)
    channels_changed = Signal(object, object)
    preferences_changed = Signal(object)
    caption_changed = Signal(str)
    reminder_changed = Signal(str)
    sedentary_changed = Signal(object)
    shutdown_finished = Signal()

    def __init__(self, worker_factory=None, beep=None, logger: logging.Logger | None = None, history=None, speak=None):
        super().__init__()
        self._phase = SESSION_IDLE
        self._worker = None
        self._worker_factory = worker_factory
        self._has_frame = False
        self._preferences = ReminderPreferences()
        self._shut_down = False
        self._closing_ids: set[int] = set()
        self._error_text = ""
        self._beep = play_system_beep if beep is None else beep
        if speak is not None:
            self._speech = None
            self._speak = speak
        elif beep is None:
            self._speech = None
            self._speak = self._speak_with_player
        else:
            self._speech = None
            self._speak = lambda message: False
        self._logger = logger or setup_logger()
        self._pending_image: QImage | None = None
        self._frame_flush_posted = False
        self._pending_sedentary = None
        self._sedentary_flush_posted = False
        self._last_posture_label = ""
        self._history = history
        self._history_timer = QTimer(self)
        self._history_timer.setInterval(5000)
        self._history_timer.timeout.connect(self.flush_history)
        self._alarm_timer = QTimer(self)
        self._alarm_timer.setInterval(POSTURE_CONTINUOUS_ALARM_INTERVAL_MS)
        self._alarm_timer.timeout.connect(self._play_continuous_alarm)
        if beep is None:
            from ui.quiet_alarm import QuietAlarm

            self._quiet_alarm = QuietAlarm(self)
            self._alarm_play = self._quiet_alarm.play
        else:
            self._quiet_alarm = None
            self._alarm_play = self._beep

    @property
    def phase(self) -> str:
        return self._phase

    @property
    def phase_label(self) -> str:
        return SESSION_LABELS[self._phase]

    @property
    def worker(self):
        return self._worker

    @property
    def preferences(self) -> ReminderPreferences:
        return self._preferences

    @property
    def shut_down(self) -> bool:
        return self._shut_down

    def attach_worker(self, worker) -> None:
        """挂入一个尚未启动的工作线程。窗口关闭时会调用 stop() 和 wait()。"""
        if self._shut_down:
            raise RuntimeError("会话已经关闭，不能再接入工作线程。")
        if self._worker is not None and self._worker is not worker:
            self._release_worker()
        if isinstance(worker, QObject):
            worker.setParent(self)
        self._bind(worker)
        self._worker = worker

    def start(self) -> None:
        """开始监测，或从暂停中恢复。已经在监测时忽略重复点击。"""
        if self._shut_down or self._phase == SESSION_RUNNING:
            return
        if self._phase == SESSION_PAUSED and self._worker_alive():
            self._worker.resume_monitoring()
            self._phase = SESSION_RUNNING
            self._error_text = ""
            self.phase_changed.emit(self._phase)
            self._record("resume_session")
            self._history_timer.start()
            return
        if self._worker is None:
            if self._worker_factory is None:
                self._phase = SESSION_RUNNING
                self.phase_changed.emit(self._phase)
                if not self._has_frame:
                    self.notice_changed.emit(NOTICE_WORKER_PENDING)
                return
            try:
                worker = self._worker_factory()
            except Exception:
                self._logger.exception("创建监测线程失败。")
                self.notice_changed.emit("无法创建监测线程。")
                return
            self.attach_worker(worker)
        self._error_text = ""
        self._phase = SESSION_RUNNING
        self.phase_changed.emit(self._phase)
        starter = getattr(self._worker, "start", None)
        if not callable(starter):
            if not self._has_frame:
                self.notice_changed.emit(NOTICE_WORKER_PENDING)
            return
        self.notice_changed.emit(NOTICE_OPENING)
        self._record("begin_session")
        self._history_timer.start()
        try:
            starter()
        except Exception:
            self._logger.exception("启动监测线程失败。")
            self._history_timer.stop()
            self._record("finish_session", SESSION_INTERRUPTED)
            self._release_worker()
            self._phase = SESSION_IDLE
            self.phase_changed.emit(self._phase)
            self.notice_changed.emit("无法启动监测线程。")

    def pause(self) -> None:
        """暂停监测。工作线程会重置状态机和提醒服务，暂停时间不计入异常。"""
        if self._shut_down or self._phase != SESSION_RUNNING:
            return
        self._phase = SESSION_PAUSED
        self.phase_changed.emit(self._phase)
        self._history_timer.stop()
        self._record("pause_session")
        worker = self._worker
        if worker is not None:
            pause = getattr(worker, "pause_monitoring", None)
            if callable(pause):
                pause()
        self._has_frame = False
        self._pending_image = None
        self.notice_changed.emit(NOTICE_PAUSED)
        self.channels_changed.emit(None, None)
        self.reminder_changed.emit("")
        self._stop_speech()
        self._stop_alarm()

    def stop(self) -> None:
        """停止监测并释放已经接入的工作线程。可以重复调用。"""
        self._error_text = ""
        self._history_timer.stop()
        self._record("finish_session", SESSION_COMPLETED)
        self._release_worker()
        self._has_frame = False
        self._pending_image = None
        self._last_posture_label = ""
        if self._phase != SESSION_IDLE:
            self._phase = SESSION_IDLE
            self.phase_changed.emit(self._phase)
        self.notice_changed.emit(NOTICE_NOT_STARTED)
        self.channels_changed.emit(None, None)
        self.reminder_changed.emit("")
        self._stop_speech()
        self._stop_alarm()
        self._show_idle_sedentary()

    def shutdown(self) -> None:
        """窗口关闭时调用。重复调用不会再次等待工作线程。"""
        if self._shut_down:
            return
        self.stop()
        self._shut_down = True
        self.shutdown_finished.emit()

    def set_head_reminder_enabled(self, enabled: bool) -> None:
        self._preferences = replace(self._preferences, head_enabled=bool(enabled))
        self.preferences_changed.emit(self._preferences)

    def set_torso_reminder_enabled(self, enabled: bool) -> None:
        self._preferences = replace(self._preferences, torso_enabled=bool(enabled))
        self.preferences_changed.emit(self._preferences)

    def set_sedentary_reminder_enabled(self, enabled: bool) -> None:
        self._preferences = replace(self._preferences, sedentary_enabled=bool(enabled))
        self.preferences_changed.emit(self._preferences)

    def flush_history(self) -> None:
        """把当前累计的监测时长写入数据库。暂停时不再增加。"""
        self._record("flush")

    def acknowledge_activity(self) -> None:
        """请求工作线程清零久坐周期。不重置坐姿状态和前倾冷却。"""
        worker = self._worker
        if worker is None:
            return
        method = getattr(worker, "acknowledge_activity", None)
        if callable(method):
            method()

    def would_play(self, decision: ReminderDecision) -> bool:
        """查看当前开关是否会播放提醒服务已经允许的一次提醒。"""
        return reminder_allowed(decision, self._preferences)

    def present(
        self,
        tracking: PostureTracking,
        head: PostureIndicator | None = None,
        torso: PostureIndicator | None = None,
    ) -> None:
        """显示状态机和单帧指标已经给出的结果。"""
        self.channels_changed.emit(
            format_channel(tracking.head, head),
            format_channel(tracking.torso, torso),
        )

    def present_notice(self, notice: str) -> None:
        self._has_frame = False
        self.notice_changed.emit(notice)

    def present_frame(self, image: QImage) -> None:
        if image.isNull():
            raise ValueError("画面为空。")
        self._has_frame = True
        self.frame_changed.emit(image)

    def _bind(self, worker) -> None:
        connections = (
            ("frame_ready", self._on_frame),
            ("posture_updated", self._on_posture),
            ("notice_updated", self._on_notice),
            ("error_occurred", self._on_error),
            ("reminder_triggered", self._on_reminder),
            ("sedentary_updated", self._on_sedentary),
            ("sedentary_triggered", self._on_sedentary_alert),
            ("finished", self._on_worker_finished),
        )
        for name, slot in connections:
            signal = getattr(worker, name, None)
            if signal is not None and hasattr(signal, "connect"):
                signal.connect(slot)

    def _on_frame(self, image: QImage) -> None:
        if self._phase != SESSION_RUNNING or image is None or image.isNull():
            return
        self._pending_image = image
        if self._frame_flush_posted:
            return
        self._frame_flush_posted = True
        QTimer.singleShot(0, self._flush_frame)

    def _flush_frame(self) -> None:
        self._frame_flush_posted = False
        image = self._pending_image
        self._pending_image = None
        if self._phase == SESSION_RUNNING and image is not None and not image.isNull():
            self.present_frame(image)

    def _on_posture(self, sample) -> None:
        if self._phase != SESSION_RUNNING:
            return
        self._record("observe_posture", sample.tracking, sample.head, sample.torso)
        self.present(sample.tracking, sample.head, sample.torso)
        label = (
            f"头部 {STATUS_LABELS.get(sample.tracking.head.status, sample.tracking.head.status)}"
            f"；躯干 {STATUS_LABELS.get(sample.tracking.torso.status, sample.tracking.torso.status)}"
        )
        if label != self._last_posture_label:
            self._last_posture_label = label
            self._logger.info("坐姿状态：%s", label)
            self._log_reason("头部", sample.tracking.head)
            self._log_reason("躯干", sample.tracking.torso)
        self._update_continuous_alarm(sample.tracking)

    def _on_notice(self, text: str) -> None:
        if self._phase != SESSION_RUNNING or not text:
            return
        self.caption_changed.emit(text)

    def _on_error(self, text: str) -> None:
        self._error_text = text
        self._logger.error("%s", text)
        self.notice_changed.emit(text)

    def _on_reminder(self, decision: ReminderDecision) -> None:
        if self._phase != SESSION_RUNNING or not self.would_play(decision):
            return
        self.reminder_changed.emit(decision.message)
        spoken = False
        try:
            spoken = bool(self._speak(decision.message))
        except Exception:
            self._logger.exception("朗读提醒失败。")
        try:
            played = self._play_notice_tone()
        except Exception:
            self._logger.exception("播放提醒音失败。")
            played = False
        if spoken or played:
            self._logger.info("提醒：%s", decision.message)
        else:
            self._logger.warning("提醒没有朗读成功，提示音也没有播放成功。")

    def _on_sedentary(self, snapshot) -> None:
        if self._phase == SESSION_IDLE:
            return
        self._pending_sedentary = snapshot
        if self._sedentary_flush_posted:
            return
        self._sedentary_flush_posted = True
        QTimer.singleShot(0, self._flush_sedentary)

    def _flush_sedentary(self) -> None:
        self._sedentary_flush_posted = False
        snapshot = self._pending_sedentary
        self._pending_sedentary = None
        if snapshot is not None and self._phase != SESSION_IDLE:
            self.sedentary_changed.emit(snapshot)

    def _on_sedentary_alert(self, event) -> None:
        if event is not None and self._phase == SESSION_RUNNING:
            self._record("record_sedentary", event)
        if self._phase != SESSION_RUNNING or not should_play_sedentary_alert(
            self._preferences.sedentary_enabled,
            event,
        ):
            if event is not None and not self._preferences.sedentary_enabled:
                self._logger.info("久坐提醒已关闭，跳过播放。")
            return
        spoken = False
        try:
            spoken = bool(self._speak(event.message))
        except Exception:
            self._logger.exception("朗读久坐提醒失败。")
        try:
            played = self._play_notice_tone()
        except Exception:
            self._logger.exception("播放久坐提醒音失败。")
            played = False
        if spoken or played:
            self._logger.info("久坐提醒：%s", event.message)
        else:
            self._logger.warning("久坐提醒没有朗读成功，提示音也没有播放成功。")

    def _show_idle_sedentary(self) -> None:
        self.sedentary_changed.emit(SedentaryService().snapshot())

    def _on_worker_finished(self) -> None:
        sender = self.sender()
        sender_id = id(sender) if sender is not None else None
        if sender is self._worker:
            self._worker = None
        if isinstance(sender, QObject):
            sender.deleteLater()
        if sender_id in self._closing_ids or self._shut_down:
            self._closing_ids.discard(sender_id)
            return
        self._history_timer.stop()
        ended = bool(getattr(sender, "ended_normally", False))
        self._record("finish_session", SESSION_COMPLETED if ended else SESSION_INTERRUPTED)
        self._has_frame = False
        self._pending_image = None
        if self._phase != SESSION_IDLE:
            self._phase = SESSION_IDLE
            self.phase_changed.emit(self._phase)
        if ended and not self._error_text:
            self.notice_changed.emit("视频已播放结束。")
        else:
            self.notice_changed.emit(self._error_text or "监测意外停止。")
        self._error_text = ""
        self.channels_changed.emit(None, None)
        self.reminder_changed.emit("")
        self._stop_speech()
        self._stop_alarm()
        self._show_idle_sedentary()

    def _update_continuous_alarm(self, tracking: PostureTracking) -> None:
        if self._phase != SESSION_RUNNING or not self._alarm_needed(tracking):
            self._stop_alarm()
            return
        if not self._alarm_timer.isActive():
            self._play_continuous_alarm()
            self._alarm_timer.start()
            self._logger.info("坐姿长时间不标准，开始小声连续警报。")

    def _alarm_needed(self, tracking: PostureTracking) -> bool:
        head_alarm = (
            self._preferences.head_enabled
            and tracking.head.status == TRACK_ABNORMAL
            and tracking.head.elapsed_seconds >= POSTURE_CONTINUOUS_ALARM_SECONDS
        )
        torso_alarm = (
            self._preferences.torso_enabled
            and tracking.torso.status == TRACK_ABNORMAL
            and tracking.torso.elapsed_seconds >= POSTURE_CONTINUOUS_ALARM_SECONDS
        )
        return head_alarm or torso_alarm

    def _play_notice_tone(self) -> bool:
        if self._quiet_alarm is not None:
            return self._quiet_alarm.play()
        return bool(self._beep())

    def _play_continuous_alarm(self) -> None:
        if self._phase != SESSION_RUNNING:
            self._stop_alarm()
            return
        try:
            self._alarm_play()
        except Exception:
            self._logger.exception("播放连续警报失败。")

    def _stop_alarm(self) -> None:
        self._alarm_timer.stop()
        alarm = getattr(self, "_quiet_alarm", None)
        if alarm is not None:
            alarm.stop()

    def _speak_with_player(self, message: str) -> bool:
        if self._speech is None:
            from ui.speech import SpeechPlayer

            self._speech = SpeechPlayer(self)
        return self._speech.speak(message)

    def _stop_speech(self) -> None:
        speech = getattr(self, "_speech", None)
        if speech is not None:
            speech.stop()

    def _release_worker(self) -> None:
        worker = self._worker
        self._worker = None
        if worker is None:
            return
        self._closing_ids.add(id(worker))
        try:
            worker.stop()
        finally:
            worker.wait()

    def _worker_alive(self) -> bool:
        worker = self._worker
        if worker is None:
            return False
        is_running = getattr(worker, "isRunning", None)
        if not callable(is_running):
            return False
        return bool(is_running())

    def _record(self, name: str, *args) -> None:
        recorder = self._history
        if recorder is None:
            return
        method = getattr(recorder, name, None)
        if not callable(method):
            return
        try:
            method(*args)
        except Exception:
            self._logger.exception("写入监测历史失败。")

    def _log_reason(self, name: str, channel) -> None:
        if channel.status == "UNKNOWN" and channel.invalid_reason:
            self._logger.info("%s无法判断：%s", name, channel.invalid_reason)
