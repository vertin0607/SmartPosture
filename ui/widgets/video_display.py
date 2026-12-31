"""摄像头预览区域。只显示已经转换好的 RGB 图像、一段说明，或颈部活动视频。"""

from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import QFrame, QLabel, QSizePolicy, QVBoxLayout

from ui.frame_convert import fitted_size
from ui.preview_notices import NOTICE_NOT_STARTED


class VideoDisplay(QFrame):
    """保持画面比例的视频区域。最小尺寸适合普通笔记本窗口。"""

    guide_finished = Signal()
    guide_failed = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("videoFrame")
        self.setMinimumSize(480, 270)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._message = QLabel(NOTICE_NOT_STARTED)
        self._message.setObjectName("videoMessage")
        self._message.setWordWrap(True)
        self._message.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._image_label = QLabel()
        self._image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._image_label.hide()
        self._caption = QLabel("")
        self._caption.setObjectName("videoCaption")
        self._caption.setWordWrap(True)
        self._caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._caption.hide()

        self._guide = QVideoWidget()
        self._guide.setObjectName("neckGuideVideo")
        self._guide.hide()
        self._player = QMediaPlayer(self)
        self._audio = QAudioOutput(self)
        self._player.setAudioOutput(self._audio)
        self._player.setVideoOutput(self._guide)
        self._player.mediaStatusChanged.connect(self._on_media_status)
        self._player.errorOccurred.connect(self._on_player_error)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.addWidget(self._message)
        layout.addWidget(self._image_label)
        layout.addWidget(self._guide, stretch=1)
        layout.addWidget(self._caption)
        self._source: QImage | None = None
        self._guide_active = False
        self._held_notice = NOTICE_NOT_STARTED

    def notice_text(self) -> str:
        return self._message.text()

    def has_frame(self) -> bool:
        return self._source is not None and not self._source.isNull()

    def caption_text(self) -> str:
        return self._caption.text()

    def guide_active(self) -> bool:
        return self._guide_active

    def show_notice(self, text: str) -> None:
        self._held_notice = text
        if self._guide_active:
            return
        self._source = None
        self._image_label.clear()
        self._image_label.hide()
        self._caption.hide()
        self._caption.setText("")
        self._message.setText(text)
        self._message.show()

    def set_caption(self, text: str) -> None:
        """在实时画面下方显示说明，不盖住已经画出的骨架。"""
        self._caption.setText(text)
        if self._guide_active:
            self._caption.hide()
            return
        self._caption.setVisible(bool(text) and self.has_frame())

    def show_frame(self, image: QImage) -> None:
        """显示 RGB 图像。调用方需要先把 BGR 帧转换好。"""
        if image.isNull():
            raise ValueError("画面为空。")
        self._source = image
        if self._guide_active:
            return
        self._message.hide()
        self._image_label.show()
        self._caption.setVisible(bool(self._caption.text()))
        self._update_pixmap()

    def start_guide(self, path: Path) -> None:
        """在监测框里播放颈部活动视频。监测画面先留着，结束后再恢复。"""
        if not path.is_file():
            self.guide_failed.emit("未找到颈部活动视频。")
            return
        self._guide_active = True
        self._message.hide()
        self._image_label.hide()
        self._caption.hide()
        self._guide.show()
        self._player.setSource(QUrl.fromLocalFile(str(path.resolve())))
        self._player.play()

    def pause_guide(self) -> None:
        if self._guide_active:
            self._player.pause()

    def resume_guide(self) -> None:
        if self._guide_active:
            self._player.play()

    def stop_guide(self) -> None:
        if not self._guide_active and self._player.playbackState() == QMediaPlayer.PlaybackState.StoppedState:
            return
        self._player.stop()
        self._restore_monitor_view()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.has_frame() and not self._guide_active:
            self._update_pixmap()

    def _on_media_status(self, status) -> None:
        if not self._guide_active:
            return
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self._player.stop()
            self._restore_monitor_view()
            self.guide_finished.emit()

    def _on_player_error(self, _error, message: str) -> None:
        if not self._guide_active:
            return
        self._player.stop()
        self._restore_monitor_view()
        self.guide_failed.emit(message or "颈部活动视频无法播放。")

    def _restore_monitor_view(self) -> None:
        self._guide_active = False
        self._guide.hide()
        if self.has_frame():
            self._message.hide()
            self._image_label.show()
            self._caption.setVisible(bool(self._caption.text()))
            self._update_pixmap()
            return
        self._image_label.clear()
        self._image_label.hide()
        self._caption.hide()
        self._message.setText(self._held_notice)
        self._message.show()

    def _update_pixmap(self) -> None:
        image = self._source
        if image is None:
            return
        area = self.contentsRect().size()
        width, height = fitted_size(image.width(), image.height(), area.width(), area.height())
        pixmap = QPixmap.fromImage(image).scaled(
            width,
            height,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._image_label.setPixmap(pixmap)
