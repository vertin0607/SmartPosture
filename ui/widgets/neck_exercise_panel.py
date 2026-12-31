"""颈部活动指导。右侧只保留播放控制，视频在监测框里播放。"""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

SAFETY_TEXT = "动作请在舒适范围内进行。出现疼痛、头晕或不适时应马上停止。"


class NeckExercisePanel(QFrame):
    """颈部活动控制区。不展示文字版动作步骤。"""

    start_requested = Signal()
    pause_requested = Signal()
    resume_requested = Signal()
    stop_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("neckExercisePanel")
        self._state = "idle"

        self.status_label = QLabel("未开始")
        self.status_label.setObjectName("neckStatus")
        self.safety_label = QLabel(SAFETY_TEXT)
        self.safety_label.setObjectName("neckSafety")
        self.safety_label.setWordWrap(True)
        self.completion_label = QLabel("")
        self.completion_label.setObjectName("neckCompletion")
        self.completion_label.setWordWrap(True)
        self.completion_label.hide()

        self.start_button = QPushButton("开始活动")
        self.pause_button = QPushButton("暂停")
        self.resume_button = QPushButton("继续")
        self.stop_button = QPushButton("结束")
        self.start_button.setObjectName("neckStartButton")
        self.pause_button.setObjectName("neckPauseButton")
        self.resume_button.setObjectName("neckResumeButton")
        self.stop_button.setObjectName("neckStopButton")
        self.start_button.clicked.connect(self._start)
        self.pause_button.clicked.connect(self._pause)
        self.resume_button.clicked.connect(self._resume)
        self.stop_button.clicked.connect(self._stop)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(6)
        title = QLabel("颈部活动指导")
        title.setObjectName("cardTitle")
        root.addWidget(title)
        root.addWidget(self.safety_label)
        root.addWidget(self.status_label)
        root.addWidget(self.completion_label)
        buttons = QHBoxLayout()
        for button in (
            self.start_button,
            self.pause_button,
            self.resume_button,
            self.stop_button,
        ):
            buttons.addWidget(button)
        buttons.addStretch(1)
        root.addLayout(buttons)
        self._sync_buttons()

    def mark_playing(self) -> None:
        self._state = "playing"
        self.status_label.setText("进行中")
        self.completion_label.hide()
        self.completion_label.setText("")
        self._sync_buttons()

    def mark_paused(self) -> None:
        self._state = "paused"
        self.status_label.setText("已暂停")
        self._sync_buttons()

    def mark_completed(self) -> None:
        self._state = "completed"
        self.status_label.setText("已完成")
        self.completion_label.setText("本次颈部活动视频已播放完。")
        self.completion_label.show()
        self._sync_buttons()

    def mark_idle(self, message: str = "") -> None:
        self._state = "idle"
        self.status_label.setText("未开始")
        self.completion_label.setText(message)
        self.completion_label.setVisible(bool(message))
        self._sync_buttons()

    def _start(self) -> None:
        self.start_requested.emit()

    def _pause(self) -> None:
        self.pause_requested.emit()

    def _resume(self) -> None:
        self.resume_requested.emit()

    def _stop(self) -> None:
        self.stop_requested.emit()

    def _sync_buttons(self) -> None:
        self.start_button.setEnabled(self._state in ("idle", "completed"))
        self.pause_button.setEnabled(self._state == "playing")
        self.resume_button.setEnabled(self._state == "paused")
        self.stop_button.setEnabled(self._state in ("playing", "paused"))
