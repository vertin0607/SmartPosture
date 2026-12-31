"""历史统计页。数字和图表都来自数据库查询结果。"""

import math

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from database.db_manager import Database
from database.models import SESSION_STATUS_LABELS, HistorySummary, empty_summary
from database.repositories import StatisticsRepository
from ui.history_charts import draw_duration_chart, draw_posture_chart

EMPTY_TEXT = "暂无历史监测记录，开始一次监测后即可查看统计。"
ERROR_TEXT = "统计数据读取失败，请查看日志。"


def format_duration(seconds: float) -> str:
    """把秒数格式化成 HH:MM:SS。无效和负数显示为 00:00:00。"""
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds):
        seconds = 0
    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


class _SummaryLoader(QThread):
    """在界面线程之外读取统计，避免打开页面时卡住监测。"""

    loaded = Signal(object)
    failed = Signal(str)

    def __init__(self, database: Database):
        super().__init__()
        self._database = database

    def run(self) -> None:
        summary = None
        error = ""
        try:
            summary = StatisticsRepository(self._database).summary()
        except Exception as exc:
            error = str(exc)
        try:
            self._database.close()
        except Exception:
            pass
        if error:
            self.failed.emit(error)
            return
        if summary is None or summary.error:
            self.failed.emit(summary.error if summary is not None else ERROR_TEXT)
            return
        self.loaded.emit(summary)


class StatsPage(QWidget):
    """独立的历史统计页面，不叠在视频区域上。"""

    def __init__(self, database: Database | None):
        super().__init__()
        self.setObjectName("statsPage")
        self._database = database
        self._loader: _SummaryLoader | None = None
        self._reload_again = False
        self._summary = empty_summary()

        self.empty_label = QLabel(EMPTY_TEXT)
        self.empty_label.setObjectName("hint")
        self.empty_label.setWordWrap(True)
        self.error_label = QLabel("")
        self.error_label.setObjectName("statsError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        self.session_count = QLabel("0")
        self.duration_total = QLabel("00:00:00")
        self.head_count = QLabel("0")
        self.torso_count = QLabel("0")
        self.sedentary_count = QLabel("0")
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["开始时间", "结束时间", "监测时长", "会话状态"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.refresh_button = QPushButton("刷新")
        self.refresh_button.setObjectName("statsRefreshButton")
        self.refresh_button.clicked.connect(self.reload)

        self._figure = Figure(figsize=(8, 6), layout="constrained")
        self._duration_axis = self._figure.add_subplot(211)
        self._posture_axis = self._figure.add_subplot(212)
        self.canvas = FigureCanvasQTAgg(self._figure)
        self.canvas.setMinimumHeight(420)

        content = QWidget()
        root = QVBoxLayout(content)
        root.setContentsMargins(20, 12, 20, 20)
        root.setSpacing(12)
        title = QLabel("历史统计")
        title.setObjectName("title")
        root.addWidget(title)
        root.addWidget(self.empty_label)
        root.addWidget(self.error_label)
        root.addWidget(self._build_totals())
        root.addWidget(self.table)
        root.addWidget(self.canvas)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.refresh_button)
        root.addLayout(buttons)
        scroll = QScrollArea()
        scroll.setObjectName("statsScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)
        self.apply_summary(empty_summary())

    def reload(self) -> None:
        """重新查询。上一次查询还没结束时，结束后再查一次。"""
        if self._database is None:
            self.apply_summary(empty_summary(ERROR_TEXT))
            return
        if self._loader is not None and self._loader.isRunning():
            self._reload_again = True
            return
        self._start_loader()

    def _start_loader(self) -> None:
        self._loader = _SummaryLoader(self._database)
        self._loader.loaded.connect(self._finish_load)
        self._loader.failed.connect(self._finish_error)
        self._loader.start()

    def _finish_load(self, summary: HistorySummary) -> None:
        self.apply_summary(summary)
        self._continue_reload()

    def _finish_error(self, message: str) -> None:
        self._show_error(message)
        self._continue_reload()

    def _continue_reload(self) -> None:
        if not self._reload_again or self._database is None:
            self._reload_again = False
            return
        self._reload_again = False
        if self._loader is not None and self._loader.isRunning():
            self._reload_again = True
            return
        self._start_loader()

    def shutdown(self) -> None:
        loader = self._loader
        if loader is not None and loader.isRunning():
            loader.wait(2000)
        self._loader = None

    def apply_summary(self, summary: HistorySummary) -> None:
        self._summary = summary
        failed = bool(summary.error)
        empty = summary.session_count == 0 and not failed
        self.empty_label.setVisible(empty)
        self.error_label.setVisible(failed)
        self.error_label.setText(summary.error if failed else "")
        self.session_count.setText(str(summary.session_count))
        self.duration_total.setText(format_duration(summary.duration_seconds))
        self.head_count.setText(str(summary.head_abnormal_count))
        self.torso_count.setText(str(summary.torso_abnormal_count))
        self.sedentary_count.setText(str(summary.sedentary_count))
        self._fill_table(summary)
        has_chart = bool(summary.daily_durations or summary.daily_posture) and not failed
        self.canvas.setVisible(has_chart)
        self.table.setVisible(not empty and not failed)
        if has_chart:
            draw_duration_chart(self._duration_axis, summary)
            draw_posture_chart(self._posture_axis, summary)
            self.canvas.draw_idle()

    def _show_error(self, message: str) -> None:
        self.apply_summary(empty_summary(message or ERROR_TEXT))

    def _fill_table(self, summary: HistorySummary) -> None:
        self.table.setRowCount(len(summary.recent))
        for row_index, record in enumerate(summary.recent):
            values = (
                record.start_time,
                record.end_time or "—",
                format_duration(record.duration_seconds),
                SESSION_STATUS_LABELS.get(record.status, record.status),
            )
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row_index, column, item)

    def _build_totals(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("statusCard")
        layout = QGridLayout(frame)
        layout.setContentsMargins(16, 12, 16, 12)
        pairs = (
            (0, "历史监测会话", self.session_count),
            (1, "累计有效监测时长", self.duration_total),
            (2, "头部异常事件", self.head_count),
            (3, "躯干异常事件", self.torso_count),
            (4, "久坐提醒", self.sedentary_count),
        )
        for column, caption, value in pairs:
            caption_label = QLabel(caption)
            caption_label.setObjectName("hint")
            value.setObjectName("sessionStatus")
            layout.addWidget(caption_label, 0, column)
            layout.addWidget(value, 1, column)
        return frame
