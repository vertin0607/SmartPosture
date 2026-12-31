"""小声连续警报。音量固定偏低，不使用系统默认提示音。"""

import math
import struct
import tempfile
import wave
from pathlib import Path

from PySide6.QtCore import QObject, QUrl
from PySide6.QtMultimedia import QSoundEffect

from config.settings import POSTURE_ALARM_VOLUME


def _write_quiet_tone() -> str:
    path = Path(tempfile.gettempdir()) / "smartposture_quiet_alarm.wav"
    sample_rate = 22050
    duration = 0.18
    frequency = 620.0
    amplitude = 0.22
    frames = int(sample_rate * duration)
    with wave.open(str(path), "w") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        payload = bytearray()
        for index in range(frames):
            fade = min(1.0, index / 200, (frames - index) / 200)
            sample = int(32767 * amplitude * fade * math.sin(2 * math.pi * frequency * index / sample_rate))
            payload.extend(struct.pack("<h", sample))
        handle.writeframes(payload)
    return str(path)


class QuietAlarm(QObject):
    """播放一声偏低音量的短音。调用后立即返回。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._effect = QSoundEffect(self)
        self._effect.setVolume(POSTURE_ALARM_VOLUME)
        self._effect.setSource(QUrl.fromLocalFile(_write_quiet_tone()))

    def play(self) -> bool:
        self._effect.play()
        return True

    def stop(self) -> None:
        self._effect.stop()
