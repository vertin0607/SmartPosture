"""界面测试使用离屏 Qt，避免弹出真实窗口。"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture(autouse=True)
def isolated_history_database(tmp_path, monkeypatch):
    """主窗口测试使用临时数据库，避免写入项目里的真实历史文件。"""

    def _open(logger):
        from database.db_manager import Database
        from services.history_recorder import HistoryRecorder

        database = Database(tmp_path / "smartposture.db")
        database.connection()
        database.close()
        return HistoryRecorder(database), database

    monkeypatch.setattr("ui.main_window._open_history", _open)


@pytest.fixture(scope="session")
def qapp():
    application = QApplication.instance()
    if application is None:
        application = QApplication([])
    return application
