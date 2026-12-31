"""SmartPosture 主窗口。"""

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMainWindow, QPushButton, QStackedWidget, QVBoxLayout, QWidget

import config.settings as settings
from config.settings import PROJECT_NAME
from ui.monitor_session import MonitorSession
from ui.pages.monitor_page import MonitorPage
from ui.pages.stats_page import StatsPage
from ui.styles import APP_STYLE
from utils.logger import setup_logger

_USE_CAMERA = object()


class MainWindow(QMainWindow):
    """容纳监测页和历史统计页，并把监测按钮交给监测会话。"""

    def __init__(self, worker_factory=_USE_CAMERA, beep=None, history=None, database=None, speak=None):
        super().__init__()
        self.setWindowTitle(PROJECT_NAME)
        self.resize(1100, 900)
        self.setMinimumSize(880, 720)
        self.setFont(QFont("Microsoft YaHei", 10))
        self.setStyleSheet(APP_STYLE)
        self._logger = setup_logger()

        use_selected_source = worker_factory is _USE_CAMERA
        if use_selected_source:
            worker_factory = None
        history_failed = False
        if history is None and database is None:
            history, database = _open_history(self._logger)
            history_failed = history is None
        elif history is None:
            from services.history_recorder import HistoryRecorder

            history = HistoryRecorder(database)
        self.history = history
        self.database = database
        self.session = MonitorSession(
            worker_factory=worker_factory,
            beep=beep,
            history=history,
            speak=speak,
        )
        self.page = MonitorPage(self.session)
        if use_selected_source:
            from services.monitor_worker import create_monitor_worker

            self.session._worker_factory = lambda: create_monitor_worker(
                self.page.current_source(),
                self.page.current_view(),
            )
        self.stats_page = StatsPage(database)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.page)
        self.stack.addWidget(self.stats_page)
        self.monitor_nav = QPushButton("实时监测")
        self.stats_nav = QPushButton("历史统计")
        self.monitor_nav.setObjectName("monitorNavButton")
        self.stats_nav.setObjectName("statsNavButton")
        self.monitor_nav.clicked.connect(self.show_monitor)
        self.stats_nav.clicked.connect(self.show_stats)
        self.history_notice = QLabel("历史数据库不可用，本次监测不会保存记录。实时监测仍可使用。")
        self.history_notice.setObjectName("historyWarning")
        self.history_notice.setWordWrap(True)
        self.history_notice.setVisible(history_failed)

        shell = QWidget()
        shell.setObjectName("root")
        layout = QVBoxLayout(shell)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        nav = QHBoxLayout()
        nav.setContentsMargins(20, 12, 20, 0)
        nav.addWidget(self.monitor_nav)
        nav.addWidget(self.stats_nav)
        nav.addStretch(1)
        layout.addLayout(nav)
        layout.addWidget(self.history_notice)
        layout.addWidget(self.stack, stretch=1)
        self.setCentralWidget(shell)
        self._connect()

    def _start_monitoring(self) -> None:
        """开始前检查画面来源。暂停后的继续不重新选择来源。"""
        if self.session.phase != "paused":
            problem = self.page.source_problem()
            if problem:
                self.page.apply_notice(problem)
                return
        self.session.start()

    def show_monitor(self) -> None:
        self.stack.setCurrentWidget(self.page)

    def show_stats(self) -> None:
        self.session.flush_history()
        self.stack.setCurrentWidget(self.stats_page)
        self.stats_page.reload()

    def closeEvent(self, event) -> None:
        self.page.video.stop_guide()
        self.session.shutdown()
        self.stats_page.shutdown()
        if self.database is not None:
            try:
                self.database.close()
            except Exception:
                self._logger.exception("关闭数据库连接失败。")
        self._logger.info("主窗口关闭，监测会话已结束。")
        event.accept()

    def _connect(self) -> None:
        page = self.page
        session = self.session
        page.start_button.clicked.connect(self._start_monitoring)
        page.pause_button.clicked.connect(session.pause)
        page.stop_button.clicked.connect(session.stop)
        page.head_reminder.toggled.connect(session.set_head_reminder_enabled)
        page.torso_reminder.toggled.connect(session.set_torso_reminder_enabled)
        session.phase_changed.connect(page.apply_phase)
        session.notice_changed.connect(page.apply_notice)
        session.frame_changed.connect(page.apply_frame)
        session.channels_changed.connect(page.apply_channels)
        session.caption_changed.connect(page.apply_caption)
        session.reminder_changed.connect(page.apply_reminder)
        session.sedentary_changed.connect(page.apply_sedentary)
        page.sedentary_reminder.toggled.connect(session.set_sedentary_reminder_enabled)
        page.activity_button.clicked.connect(session.acknowledge_activity)


def _open_history(logger):
    """打开本地数据库。打不开时监测仍可继续，只是不写历史。"""
    try:
        from database.db_manager import Database
        from services.history_recorder import HistoryRecorder

        database = Database(settings.DATABASE_PATH)
        database.connection()
        database.close()
        return HistoryRecorder(database), database
    except Exception:
        logger.exception("历史数据库不可用，本次不保存监测记录。")
        return None, None
