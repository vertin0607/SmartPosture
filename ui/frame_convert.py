"""把 OpenCV 的 BGR 帧转换成 Qt 使用的 RGB 图像。

供以后的工作线程在把画面交给界面之前调用。界面组件本身不接收 BGR 数组。
"""

import numpy as np
from PySide6.QtGui import QImage


def bgr_to_qimage(frame_bgr: np.ndarray) -> QImage:
    """复制一份 RGB 图像。返回值不再引用原始数组。"""
    if not isinstance(frame_bgr, np.ndarray) or frame_bgr.ndim != 3 or frame_bgr.shape[2] != 3:
        raise ValueError("需要三通道 BGR 图像。")
    if frame_bgr.dtype != np.uint8 or frame_bgr.size == 0:
        raise ValueError("BGR 图像必须是非空的 uint8 数组。")
    rgb = np.ascontiguousarray(frame_bgr[:, :, ::-1])
    height, width, _channels = rgb.shape
    image = QImage(rgb.data, width, height, width * 3, QImage.Format_RGB888)
    return image.copy()


def fitted_size(
    image_width: int,
    image_height: int,
    area_width: int,
    area_height: int,
) -> tuple[int, int]:
    """在区域内按原比例缩放，不拉伸画面。"""
    if min(image_width, image_height, area_width, area_height) <= 0:
        return 0, 0
    scale = min(area_width / image_width, area_height / image_height)
    return max(1, int(image_width * scale)), max(1, int(image_height * scale))
