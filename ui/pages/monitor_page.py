"""坐姿监测页面的布局。页面不计算姿态，只摆放组件。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from config.settings import (
    HEAD_REMINDER_COOLDOWN_SECONDS,
    NECK_EXERCISE_VIDEO,
    PROJECT_NAME,
    TORSO_REMINDER_COOLDOWN_SECONDS,
)
from services.input_source import (
    SOURCE_CAMERA,
    SOURCE_COMPUTER,
    SOURCE_FILE,
    SOURCE_STREAM,
    InputSource,
)
from ui.monitor_session import SESSION_LABELS, MonitorSession
from ui.widgets.neck_exercise_panel import NeckExercisePanel
from ui.widgets.sedentary_panel import SedentaryPanel
from ui.widgets.status_card import StatusCard
from ui.widgets.video_display import VideoDisplay


class MonitorPage(QWidget):
    """监测页：顶栏、视频、两张状态卡片和底部操作。"""

    def __init__(self, session: MonitorSession):
        super().__init__()
        self.setObjectName("root")
        self._session = session

        self.session_status = QLabel(SESSION_LABELS[session.phase])
        self.session_status.setObjectName("sessionStatus")
        self.video = VideoDisplay()
        self.reminder_label = QLabel("")
        self.reminder_label.setObjectName("postureReminder")
        self.reminder_label.setWordWrap(True)
        self.reminder_label.hide()
        self.head_card = StatusCard("头部", "当前前倾指标")
        self.torso_card = StatusCard("躯干", "当前偏离角度")
        self.start_button = QPushButton("开始监测")
        self.pause_button = QPushButton("暂停监测")
        self.stop_button = QPushButton("停止监测")
        self.start_button.setObjectName("startButton")
        self.pause_button.setObjectName("pauseButton")
        self.stop_button.setObjectName("stopButton")
        self.head_reminder = QCheckBox("头部提醒")
        self.torso_reminder = QCheckBox("躯干提醒")
        self.head_reminder.setChecked(session.preferences.head_enabled)
        self.torso_reminder.setChecked(session.preferences.torso_enabled)
        self.head_cooldown = QLabel(_cooldown_text(HEAD_REMINDER_COOLDOWN_SECONDS))
        self.torso_cooldown = QLabel(_cooldown_text(TORSO_REMINDER_COOLDOWN_SECONDS))
        self.sedentary_panel = SedentaryPanel()
        self.sedentary_reminder = QCheckBox("久坐提醒")
        self.sedentary_reminder.setChecked(session.preferences.sedentary_enabled)
        self.activity_button = QPushButton("我已活动，重新计时")
        self.activity_button.setObjectName("activityButton")
        self.neck_panel = NeckExercisePanel()
        self.neck_panel.start_requested.connect(self._start_neck_video)
        self.neck_panel.pause_requested.connect(self._pause_neck_video)
        self.neck_panel.resume_requested.connect(self._resume_neck_video)
        self.neck_panel.stop_requested.connect(self._stop_neck_video)
        self.video.guide_finished.connect(self.neck_panel.mark_completed)
        self.video.guide_failed.connect(self._neck_video_failed)
        self.source_box = QComboBox()
        self.source_box.setObjectName("sourceBox")
        self.source_box.addItem("电脑摄像头", SOURCE_COMPUTER)
        self.source_box.addItem("其他摄像头", SOURCE_CAMERA)
        self.source_box.addItem("视频或图片", SOURCE_FILE)
        self.source_box.addItem("网络摄像头", SOURCE_STREAM)
        self.camera_index = QSpinBox()
        self.camera_index.setObjectName("cameraIndex")
        self.camera_index.setRange(0, 9)
        self.camera_index.setValue(1)
        self.camera_index.setPrefix("编号 ")
        self.file_path = QLineEdit()
        self.file_path.setObjectName("filePath")
        self.file_path.setPlaceholderText("选择视频或图片")
        self.file_path.setReadOnly(True)
        self.browse_button = QPushButton("选择文件")
        self.browse_button.setObjectName("browseButton")
        self.stream_url = QLineEdit()
        self.stream_url.setObjectName("streamUrl")
        self.stream_url.setPlaceholderText("例如 rtsp:// 或 http://")
        self.view_box = QComboBox()
        self.view_box.setObjectName("viewBox")
        self.view_box.addItem("自动判断视角", "auto")
        self.view_box.addItem("侧面", "side")
        self.view_box.addItem("正面", "front")
        self.view_box.addItem("背面", "back")
        self.view_box.addItem("俯视", "top")
        self.source_box.currentIndexChanged.connect(self._sync_source_fields)
        self.browse_button.clicked.connect(self._choose_file)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(16)
        root.addWidget(self._build_header())
        root.addWidget(self.reminder_label)
        root.addLayout(self._build_body(), stretch=1)
        root.addWidget(self._build_footer())
        self.apply_phase(session.phase)

    def apply_phase(self, phase: str) -> None:
        running = phase == "running"
        paused = phase == "paused"
        self.session_status.setText(SESSION_LABELS[phase])
        self.start_button.setEnabled(not running)
        self.pause_button.setEnabled(running)
        self.stop_button.setEnabled(running or paused)
        self.activity_button.setEnabled(running or paused)
        source_locked = running or paused
        self.source_box.setEnabled(not source_locked)
        self.camera_index.setEnabled(not source_locked)
        self.file_path.setEnabled(not source_locked)
        self.browse_button.setEnabled(not source_locked)
        self.stream_url.setEnabled(not source_locked)
        self.view_box.setEnabled(not source_locked)
        self._sync_source_fields()

    def apply_notice(self, text: str) -> None:
        self.video.show_notice(text)

    def apply_frame(self, image) -> None:
        self.video.show_frame(image)

    def apply_caption(self, text: str) -> None:
        self.video.set_caption(text)

    def apply_reminder(self, text: str) -> None:
        self.reminder_label.setText(text)
        self.reminder_label.setVisible(bool(text))

    def apply_sedentary(self, snapshot) -> None:
        self.sedentary_panel.show_snapshot(snapshot)

    def apply_channels(self, head, torso) -> None:
        if head is None or torso is None:
            self.head_card.show_placeholder()
            self.torso_card.show_placeholder()
            return
        self.head_card.show_display(head)
        self.torso_card.show_display(torso)

    def _build_header(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("header")
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(20, 16, 20, 16)
        titles = QVBoxLayout()
        title = QLabel(PROJECT_NAME)
        title.setObjectName("title")
        subtitle = QLabel("智能坐姿监测与健康提醒系统")
        subtitle.setObjectName("subtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        layout.addLayout(titles)
        layout.addStretch(1)
        status_box = QVBoxLayout()
        caption = QLabel("当前监测状态")
        caption.setObjectName("hint")
        caption.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.session_status.setAlignment(Qt.AlignmentFlag.AlignRight)
        status_box.addWidget(caption)
        status_box.addWidget(self.session_status)
        layout.addLayout(status_box)
        return frame

    def _build_body(self) -> QHBoxLayout:
        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(self.video, stretch=3)
        side = QVBoxLayout()
        side.setSpacing(16)
        side.addWidget(self.head_card)
        side.addWidget(self.torso_card)
        side.addWidget(self._build_sedentary())
        side.addWidget(self.neck_panel)
        side.addStretch(1)
        host = QWidget()
        host.setLayout(side)
        scroll = QScrollArea()
        scroll.setObjectName("sideScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(host)
        body.addWidget(scroll, stretch=2)
        return body

    def _build_footer(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("footer")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)

        layout.addLayout(self._build_source_row())

        buttons = QHBoxLayout()
        buttons.addWidget(self.start_button)
        buttons.addWidget(self.pause_button)
        buttons.addWidget(self.stop_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        reminders = QHBoxLayout()
        reminders.addWidget(self.head_reminder)
        reminders.addWidget(self.head_cooldown)
        reminders.addSpacing(24)
        reminders.addWidget(self.torso_reminder)
        reminders.addWidget(self.torso_cooldown)
        reminders.addStretch(1)
        layout.addLayout(reminders)

        hint = QLabel("疑似时先轻度提醒，持续不标准后再说明具体问题。暂停会清除本次累计；久坐时间会保留，恢复后继续。")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        return frame

    def current_source(self) -> InputSource:
        kind = self.source_box.currentData()
        if kind == SOURCE_CAMERA:
            return InputSource(SOURCE_CAMERA, camera_index=int(self.camera_index.value()))
        if kind == SOURCE_FILE:
            return InputSource(SOURCE_FILE, path=self.file_path.text().strip())
        if kind == SOURCE_STREAM:
            return InputSource(SOURCE_STREAM, url=self.stream_url.text().strip())
        return InputSource(SOURCE_COMPUTER, camera_index=0)

    def source_problem(self) -> str:
        return self.current_source().problem()

    def current_view(self) -> str:
        view = self.view_box.currentData()
        return view if isinstance(view, str) else "auto"

    def _sync_source_fields(self) -> None:
        kind = self.source_box.currentData()
        self.camera_index.setVisible(kind == SOURCE_CAMERA)
        self.file_path.setVisible(kind == SOURCE_FILE)
        self.browse_button.setVisible(kind == SOURCE_FILE)
        self.stream_url.setVisible(kind == SOURCE_STREAM)

    def _start_neck_video(self) -> None:
        self.video.start_guide(NECK_EXERCISE_VIDEO)
        if self.video.guide_active():
            self.neck_panel.mark_playing()

    def _pause_neck_video(self) -> None:
        self.video.pause_guide()
        self.neck_panel.mark_paused()

    def _resume_neck_video(self) -> None:
        self.video.resume_guide()
        self.neck_panel.mark_playing()

    def _stop_neck_video(self) -> None:
        self.video.stop_guide()
        self.neck_panel.mark_idle()

    def _neck_video_failed(self, message: str) -> None:
        self.neck_panel.mark_idle(message)

    def _choose_file(self) -> None:
        path, _selected = QFileDialog.getOpenFileName(
            self,
            "选择视频或图片",
            "",
            "影像 (*.mp4 *.avi *.mov *.mkv *.wmv *.jpg *.jpeg *.png *.bmp *.webp)",
        )
        if path:
            self.file_path.setText(path)

    def _build_source_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        label = QLabel("画面来源")
        label.setObjectName("hint")
        row.addWidget(label)
        row.addWidget(self.source_box)
        row.addWidget(self.camera_index)
        row.addWidget(self.file_path, stretch=1)
        row.addWidget(self.browse_button)
        row.addWidget(self.stream_url, stretch=1)
        view_label = QLabel("视角")
        view_label.setObjectName("hint")
        row.addWidget(view_label)
        row.addWidget(self.view_box)
        row.addStretch(1)
        return row

    def _build_sedentary(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("statusCard")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self.sedentary_panel)
        actions = QHBoxLayout()
        actions.setContentsMargins(12, 0, 12, 12)
        actions.addWidget(self.sedentary_reminder)
        actions.addStretch(1)
        actions.addWidget(self.activity_button)
        layout.addLayout(actions)
        return frame


def _cooldown_text(seconds: float) -> str:
    if float(seconds).is_integer():
        return f"冷却时间：{int(seconds)} 秒"
    return f"冷却时间：{seconds:g} 秒"
