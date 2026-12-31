"""项目初始化阶段的基础测试。"""

import sys
from pathlib import Path

# 直接运行 pytest 时，把项目根目录放进导入路径。
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config import settings  # noqa: E402
from utils.logger import setup_logger  # noqa: E402


def test_settings_can_be_imported():
    """项目配置可以正常导入。"""
    assert settings.PROJECT_ROOT.is_dir()


def test_project_name_is_not_empty():
    """项目名称不为空。"""
    assert isinstance(settings.PROJECT_NAME, str)
    assert settings.PROJECT_NAME.strip()
    assert isinstance(settings.PROJECT_FULL_NAME, str)
    assert settings.PROJECT_FULL_NAME.strip()


def test_project_version_is_not_empty():
    """项目版本不为空。"""
    assert isinstance(settings.PROJECT_VERSION, str)
    assert settings.PROJECT_VERSION.strip()


def test_project_paths_are_valid():
    """项目路径由代码位置推导，并且指向项目内部。"""
    assert settings.PROJECT_ROOT.is_absolute()
    assert (settings.PROJECT_ROOT / "main.py").is_file()
    assert settings.LOG_DIR == settings.PROJECT_ROOT / "logs"
    assert settings.DATABASE_PATH == (
        settings.PROJECT_ROOT / "data" / "smartposture.db"
    )
    assert settings.LOG_DIR.is_absolute()
    assert settings.DATABASE_PATH.is_absolute()


def test_logger_writes_file_and_skips_duplicate_handlers(tmp_path):
    """日志能写入文件，且重复初始化不会叠加处理器。"""
    logger = setup_logger(name="smartposture_test_logger", log_dir=tmp_path)
    try:
        logger.info("日志测试")
        same_logger = setup_logger(name="smartposture_test_logger", log_dir=tmp_path)
        assert same_logger is logger
        assert len(logger.handlers) == 2

        log_file = tmp_path / settings.LOG_FILE_NAME
        for handler in logger.handlers:
            handler.flush()
        content = log_file.read_text(encoding="utf-8")
        assert "INFO" in content
        assert "日志测试" in content
    finally:
        for handler in list(logger.handlers):
            handler.close()
            logger.removeHandler(handler)
