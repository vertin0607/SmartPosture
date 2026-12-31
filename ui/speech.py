"""在界面线程朗读提醒。测试可以换成不发声的函数。"""

from PySide6.QtCore import QObject
from PySide6.QtTextToSpeech import QTextToSpeech


class SpeechPlayer(QObject):
    """用系统语音读出提醒。上一句还没说完时，后一句排队。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._speech = QTextToSpeech(self)
        self._speech.setVolume(0.65)
        self._queue: list[str] = []
        self._choose_chinese()
        self._speech.stateChanged.connect(self._on_state)

    def speak(self, text: str) -> bool:
        if not text:
            return False
        if self._speech.state() != QTextToSpeech.State.Ready:
            self._queue.append(text)
            return True
        self._speech.say(text)
        return True

    def stop(self) -> None:
        self._queue.clear()
        self._speech.stop()

    def _choose_chinese(self) -> None:
        for voice in self._speech.availableVoices():
            name = f"{voice.name()} {voice.locale().name()}".lower()
            if "zh" in name or "chinese" in name or "中文" in voice.name():
                self._speech.setVoice(voice)
                return

    def _on_state(self, state) -> None:
        if state != QTextToSpeech.State.Ready or not self._queue:
            return
        text = self._queue.pop(0)
        self._speech.say(text)
