"""久坐监测显示。只展示服务给出的秒数和状态，不自己累加时间。"""

import math

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout

from services.sedentary_service import SedentaryService, SedentarySnapshot


def format_clock(seconds: float) -> str:
    """把服务给出的秒数格式化成 HH:MM:SS。负数和无效值显示为 00:00:00。"""
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds):
        seconds = 0
    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


class SedentaryPanel(QFrame):
    """主界面上的久坐监测区域。"""

    def __init__(self):
        super().__init__()
        self.setObjectName("sedentaryPanel")
        self.status_label = QLabel("未启动")
        self.status_label.setObjectName("sedentaryStatus")
        self.elapsed_label = QLabel("00:00:00")
        self.remaining_label = QLabel("00:00:00")
        self.interval_label = QLabel("00:00:00")
        self.alert_label = QLabel("")
        self.alert_label.setObjectName("sedentaryAlert")
        self.alert_label.setWordWrap(True)
        self.alert_label.hide()

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(6)
        title = QLabel("久坐监测")
        title.setObjectName("cardTitle")
        root.addWidget(title)
        root.addWidget(self.status_label)

        times = QHBoxLayout()
        times.addWidget(QLabel("已累计"))
        times.addWidget(self.elapsed_label)
        times.addSpacing(16)
        times.addWidget(QLabel("距离提醒"))
        times.addWidget(self.remaining_label)
        times.addSpacing(16)
        times.addWidget(QLabel("提醒间隔"))
        times.addWidget(self.interval_label)
        times.addStretch(1)
        root.addLayout(times)
        root.addWidget(self.alert_label)
        self.show_snapshot(SedentaryService().snapshot())

    def show_snapshot(self, snapshot: SedentarySnapshot) -> None:
        self.status_label.setText(snapshot.status_text)
        self.elapsed_label.setText(format_clock(snapshot.elapsed_seconds))
        self.remaining_label.setText(format_clock(snapshot.remaining_seconds))
        self.interval_label.setText(format_clock(snapshot.interval_seconds))
        self.alert_label.setText(snapshot.alert_text)
        self.alert_label.setVisible(bool(snapshot.alert_text))
