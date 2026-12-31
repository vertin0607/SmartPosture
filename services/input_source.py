"""监测画面来源。界面只负责选出一种来源，打开和读取留在工作线程。"""

from dataclasses import dataclass
from pathlib import Path

SOURCE_COMPUTER = "computer"
SOURCE_CAMERA = "camera"
SOURCE_FILE = "file"
SOURCE_STREAM = "stream"

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


@dataclass(frozen=True)
class InputSource:
    """一次监测使用的画面来源。"""

    kind: str
    camera_index: int = 0
    path: str = ""
    url: str = ""

    @property
    def live(self) -> bool:
        """摄像头和网络画面是实时的。文件和图片按自身节奏播放。"""
        return self.kind in (SOURCE_COMPUTER, SOURCE_CAMERA, SOURCE_STREAM)

    def problem(self) -> str:
        """开始前就能发现的问题。没有问题时返回空字符串。"""
        if self.kind == SOURCE_FILE:
            if not self.path:
                return "请先选择视频或图片文件。"
            if not Path(self.path).is_file():
                return "找不到所选的视频或图片文件。"
        if self.kind == SOURCE_STREAM and not self.url.strip():
            return "请填写其他摄像头的影像地址。"
        if self.kind not in (SOURCE_COMPUTER, SOURCE_CAMERA, SOURCE_FILE, SOURCE_STREAM):
            return "画面来源无效。"
        return ""

    def label(self) -> str:
        if self.kind == SOURCE_COMPUTER:
            return "电脑摄像头"
        if self.kind == SOURCE_CAMERA:
            return f"摄像头 {self.camera_index}"
        if self.kind == SOURCE_FILE:
            return Path(self.path).name or "视频或图片"
        if self.kind == SOURCE_STREAM:
            return "网络摄像头"
        return "画面来源"


def computer_camera() -> InputSource:
    return InputSource(SOURCE_COMPUTER, camera_index=0)
