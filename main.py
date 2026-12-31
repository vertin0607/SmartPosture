"""SmartPosture 程序入口。

启动 PySide6 主窗口。摄像头和姿态推理在监测工作线程中运行，这里不打开 OpenCV 窗口。
"""

import sys
from pathlib import Path

# 保证从任意工作目录运行 main.py 时，仍能导入项目内模块。
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config.settings import (  # noqa: E402
    PROJECT_ENGLISH_NAME,
    PROJECT_FULL_NAME,
    PROJECT_NAME,
    PROJECT_VERSION,
)
from PySide6.QtWidgets import QApplication  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from utils.logger import setup_logger  # noqa: E402


def main() -> int:
    """加载配置、初始化日志，并显示主窗口。"""
    logger = setup_logger()
    logger.info("项目名称：%s", PROJECT_FULL_NAME)
    logger.info("英文名称：%s", PROJECT_ENGLISH_NAME)
    logger.info("项目简称：%s", PROJECT_NAME)
    logger.info("当前版本：%s", PROJECT_VERSION)
    logger.info("程序初始化成功")

    app = QApplication(sys.argv)
    try:
        window = MainWindow()
    except Exception:
        logger.exception("主窗口创建失败。")
        return 1
    window.show()
    logger.info("主窗口已显示。点击开始监测后，摄像头和姿态推理在工作线程中运行。")
    code = app.exec()
    logger.info("程序退出。")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
