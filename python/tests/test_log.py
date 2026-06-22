"""Tests for the ported claude_squad.log package.

No Go *_test.go exists for the log package; these tests exercise the
documented behaviors: Initialize/Printf/Close, log-line format parity with
Go's Ldate|Ltime|Lshortfile output, and the Every throttling state machine.
"""

import importlib
import os
import re
import tempfile

import pytest


@pytest.fixture()
def log_mod(tmp_path, monkeypatch):
    """Fresh import of the log module with the log file redirected to tmp_path."""
    import claude_squad.log as log

    log = importlib.reload(log)
    target = str(tmp_path / "claudesquad.log")
    # Redirect the module-level path so we never touch the real temp file.
    log.logFileName = target
    yield log
    # Ensure the file handle is closed between tests.
    if log.globalLogFile is not None:
        try:
            log.globalLogFile.close()
        except Exception:
            pass


def _read(path):
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def test_log_file_path_default():
    import claude_squad.log as log

    log = importlib.reload(log)
    assert log.logFileName == os.path.join(tempfile.gettempdir(), "claudesquad.log")


def test_loggers_none_before_initialize():
    import claude_squad.log as log

    log = importlib.reload(log)
    assert log.InfoLog is None
    assert log.WarningLog is None
    assert log.ErrorLog is None


def test_initialize_creates_file_and_loggers(log_mod):
    log_mod.Initialize(False)
    assert os.path.exists(log_mod.logFileName)
    assert log_mod.InfoLog is not None
    assert log_mod.WarningLog is not None
    assert log_mod.ErrorLog is not None


def test_file_mode_append(log_mod):
    # Pre-seed the file with content; Initialize must not truncate it.
    with open(log_mod.logFileName, "w", encoding="utf-8") as f:
        f.write("preexisting\n")
    log_mod.Initialize(False)
    log_mod.InfoLog.Printf("after")
    log_mod.Close()
    contents = _read(log_mod.logFileName)
    assert contents.startswith("preexisting\n")
    assert "after" in contents


def test_printf_format_parity(log_mod):
    log_mod.Initialize(False)
    log_mod.InfoLog.Printf("hello %s", "world")
    log_mod.Close()
    line = _read(log_mod.logFileName).strip()
    # INFO:2026/06/18 21:13:00 test_log.py:NN: hello world
    pattern = (
        r"^INFO:\d{4}/\d{2}/\d{2} \d{2}:\d{2}:\d{2} test_log\.py:\d+: hello world$"
    )
    assert re.match(pattern, line), line


def test_info_warning_error_prefixes(log_mod):
    log_mod.Initialize(False)
    log_mod.InfoLog.Printf("i")
    log_mod.WarningLog.Printf("w")
    log_mod.ErrorLog.Printf("e")
    log_mod.Close()
    lines = _read(log_mod.logFileName).splitlines()
    assert lines[0].startswith("INFO:")
    assert lines[1].startswith("WARNING:")
    assert lines[2].startswith("ERROR:")
    assert lines[0].endswith(" i")
    assert lines[1].endswith(" w")
    assert lines[2].endswith(" e")


def test_daemon_prefixes(log_mod):
    log_mod.Initialize(True)
    log_mod.InfoLog.Printf("i")
    log_mod.WarningLog.Printf("w")
    log_mod.ErrorLog.Printf("e")
    log_mod.Close()
    lines = _read(log_mod.logFileName).splitlines()
    assert lines[0].startswith("[DAEMON] INFO:")
    assert lines[1].startswith("[DAEMON] WARNING:")
    assert lines[2].startswith("[DAEMON] ERROR:")


def test_print_and_println(log_mod):
    log_mod.Initialize(False)
    log_mod.ErrorLog.Print("plain print")
    log_mod.ErrorLog.Println("plain println")
    log_mod.Close()
    lines = _read(log_mod.logFileName).splitlines()
    assert lines[0].endswith(": plain print")
    assert lines[1].endswith(": plain println")


def test_print_single_error_object(log_mod):
    log_mod.Initialize(False)
    log_mod.ErrorLog.Print(RuntimeError("boom"))
    log_mod.Close()
    line = _read(log_mod.logFileName).strip()
    assert line.endswith(": boom")


def test_close_prints_path(log_mod, capsys):
    log_mod.Initialize(False)
    log_mod.Close()
    captured = capsys.readouterr()
    assert captured.out == "wrote logs to " + log_mod.logFileName + "\n"


def test_initialize_open_failure_raises(log_mod, tmp_path):
    # Point at a path whose parent does not exist -> open fails.
    log_mod.logFileName = str(tmp_path / "nope" / "deeper" / "claudesquad.log")
    with pytest.raises(RuntimeError) as exc:
        log_mod.Initialize(False)
    assert "could not open log file:" in str(exc.value)


# --- Every / NewEvery -----------------------------------------------------


def test_every_first_call_true():
    import claude_squad.log as log

    e = log.NewEvery(60.0)
    assert e.ShouldLog() is True


def test_every_throttles_within_timeout():
    import claude_squad.log as log

    e = log.NewEvery(60.0)
    assert e.ShouldLog() is True  # first call arms timer
    assert e.ShouldLog() is False  # well within 60s
    assert e.ShouldLog() is False


def test_every_fires_after_timeout(monkeypatch):
    import claude_squad.log as log

    fake = {"t": 1000.0}
    monkeypatch.setattr(log._time, "monotonic", lambda: fake["t"])

    e = log.NewEvery(60.0)
    assert e.ShouldLog() is True  # t=1000, deadline=1060
    fake["t"] = 1001.0
    assert e.ShouldLog() is False  # 1s < 60s
    fake["t"] = 1030.0
    assert e.ShouldLog() is False  # 30s < 60s
    fake["t"] = 1060.0
    assert e.ShouldLog() is True  # timer fired, deadline=1120
    fake["t"] = 1061.0
    assert e.ShouldLog() is False
    fake["t"] = 1120.0
    assert e.ShouldLog() is True


def test_every_instances_independent():
    import claude_squad.log as log

    a = log.NewEvery(60.0)
    b = log.NewEvery(60.0)
    assert a.ShouldLog() is True
    assert b.ShouldLog() is True
    assert a.ShouldLog() is False
    assert b.ShouldLog() is False


def test_every_zero_timeout_always_true(monkeypatch):
    import claude_squad.log as log

    fake = {"t": 5.0}
    monkeypatch.setattr(log._time, "monotonic", lambda: fake["t"])
    e = log.NewEvery(0.0)
    assert e.ShouldLog() is True
    assert e.ShouldLog() is True  # now >= deadline (deadline == now)


def test_snake_case_aliases():
    import claude_squad.log as log

    assert log.initialize is log.Initialize
    assert log.close is log.Close
    assert log.new_every is log.NewEvery
