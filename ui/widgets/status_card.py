"""头部或躯干的状态卡片。文字和颜色一起显示，不单独依靠颜色。"""

from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout

from ui.display_model import STATUS_COLORS, ChannelDisplay


class StatusCard(QFrame):
    """展示一个部位的状态、指标和已累计时间。"""

    def __init__(self, title: str, metric_caption: str):
        super().__init__()
        self.setObjectName("statusCard")
        self._status_code = ""
        self._color = STATUS_COLORS["UNKNOWN"]

        self._title = QLabel(title)
        self._title.setObjectName("cardTitle")
        self._status = QLabel("尚未监测")
        self._metric_caption = QLabel(metric_caption)
        self._metric_caption.setObjectName("metricCaption")
        self._metric = QLabel("—")
        self._elapsed_caption = QLabel("持续累计")
        self._elapsed_caption.setObjectName("elapsedCaption")
        self._elapsed = QLabel("—")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(6)
        layout.addWidget(self._title)
        layout.addWidget(self._status)
        layout.addSpacing(8)
        layout.addWidget(self._metric_caption)
        layout.addWidget(self._metric)
        layout.addSpacing(8)
        layout.addWidget(self._elapsed_caption)
        layout.addWidget(self._elapsed)
        self._paint_status()

    def show_placeholder(self) -> None:
        self._status_code = ""
        self._color = STATUS_COLORS["UNKNOWN"]
        self._status.setText("尚未监测")
        self._metric.setText("—")
        self._elapsed.setText("—")
        self._paint_status()

    def show_display(self, display: ChannelDisplay) -> None:
        self._status_code = display.status_code
        self._color = display.color
        self._status.setText(display.status_text)
        self._metric.setText(display.metric_text)
        self._elapsed.setText(display.elapsed_text)
        self._paint_status()

    def status_text(self) -> str:
        return self._status.text()

    def status_code(self) -> str:
        return self._status_code

    def status_color(self) -> str:
        return self._color

    def metric_text(self) -> str:
        return self._metric.text()

    def elapsed_text(self) -> str:
        return self._elapsed.text()

    def _paint_status(self) -> None:
        self._status.setStyleSheet(f"color: {self._color}; font-size: 20px; font-weight: 700;")
