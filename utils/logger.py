"""统一日志。

同时输出到控制台和日志文件。重复调用不会叠加处理器。
"""

import logging
import sys
from pathlib import Path

from config.settings import LOG_DIR, LOG_FILE_NAME, PROJECT_NAME

_LOG_FORMAT = "%(asctime)s | %(levelname)s | %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def _configure_console_encoding() -> None:
    """尽量让 Windows 控制台按 UTF-8 输出中文。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8")
        except (OSError, ValueError):
            continue


def setup_logger(
    name: str = PROJECT_NAME,
    log_dir: Path | None = None,
) -> logging.Logger:
    """初始化并返回项目日志器。

    已存在处理器时直接返回，避免同一进程内重复写日志。
    """
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    _configure_console_encoding()

    target_dir = Path(log_dir) if log_dir is not None else LOG_DIR
    target_dir.mkdir(parents=True, exist_ok=True)

    logger.setLevel(logging.INFO)
    logger.propagate = False

    formatter = logging.Formatter(_LOG_FORMAT, datefmt=_DATE_FORMAT)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)

    file_handler = logging.FileHandler(
        target_dir / LOG_FILE_NAME,
        encoding="utf-8",
    )
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(formatter)

    logger.addHandler(console_handler)
    logger.addHandler(file_handler)
    return logger
