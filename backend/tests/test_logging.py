"""The app configures root logging and the rotating file log."""
import logging
from pathlib import Path

from psacc import main, settings


def test_file_log_rotates_under_data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DATA_DIR", tmp_path)
    handler = main.file_log_handler()
    assert Path(handler.baseFilename) == tmp_path / "logs" / "psacc.log"
    assert (handler.maxBytes, handler.backupCount) == (2_000_000, 4)
    assert handler.level == logging.INFO


def test_configure_logging_sets_root_info():
    from psacc.main import configure_logging

    root = logging.getLogger()
    saved = root.level, list(root.handlers)
    try:
        root.handlers.clear()
        configure_logging()
        assert root.level == logging.INFO
        assert root.handlers
    finally:
        root.setLevel(saved[0])
        root.handlers[:] = saved[1]
