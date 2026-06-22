"""Self-tests for the ported ``claude_squad.daemon`` package.

There is no Go ``*_test.go`` for the daemon package, so per the porting brief
this covers:

* an import smoke test (package + module + namespace re-exports),
* ``StopDaemon`` with no PID file is a no-op (returns None, no raise),
* PID file parse round-trip: the file written by ``LaunchDaemon``'s writer is
  decimal, has no trailing newline, mode 0o644, and parses back to the same int.
"""

from __future__ import annotations

import os
import stat

import pytest


def test_import_smoke():
    """Package and module import; public symbols are re-exported."""
    from claude_squad import daemon
    from claude_squad.daemon import daemon as daemon_mod

    for name in ("RunDaemon", "LaunchDaemon", "StopDaemon", "get_sys_proc_attr"):
        assert hasattr(daemon, name), "daemon package missing {}".format(name)
        assert hasattr(daemon_mod, name), "daemon module missing {}".format(name)

    # snake_case aliases.
    assert daemon.run_daemon is daemon.RunDaemon
    assert daemon.launch_daemon is daemon.LaunchDaemon
    assert daemon.stop_daemon is daemon.StopDaemon


def test_get_sys_proc_attr_returns_popen_kwargs():
    """Detach attrs are valid Popen kwargs and guarded by os.name."""
    from claude_squad.daemon import daemon as daemon_mod

    attrs = daemon_mod.get_sys_proc_attr()
    assert isinstance(attrs, dict)
    if os.name == "nt":
        assert "creationflags" in attrs
    else:
        # Unix: Setsid -> start_new_session (calls setsid in the child).
        assert attrs == {"start_new_session": True}


def test_stop_daemon_no_pid_file_is_noop(tmp_path, monkeypatch):
    """StopDaemon returns None (no error) when the PID file is absent."""
    from claude_squad import config
    from claude_squad.daemon import daemon as daemon_mod

    monkeypatch.setattr(config, "GetConfigDir", lambda: str(tmp_path))
    monkeypatch.setattr(daemon_mod.config, "GetConfigDir", lambda: str(tmp_path))

    assert not (tmp_path / "daemon.pid").exists()
    assert daemon_mod.StopDaemon() is None


def test_pid_file_round_trip(tmp_path):
    """Write the PID file the way LaunchDaemon does, then parse it back.

    Verifies the byte-exact contract: decimal text, no trailing newline, mode
    0o644, and Sscanf-style parse returning the same int.
    """
    from claude_squad.daemon import daemon as daemon_mod

    pid_file = str(tmp_path / "daemon.pid")
    pid = 31415

    daemon_mod._write_pid_file(pid_file, pid)

    raw = open(pid_file, "rb").read()
    # Decimal, no trailing newline.
    assert raw == b"31415"
    assert not raw.endswith(b"\n")

    # Mode 0o644.
    mode = stat.S_IMODE(os.stat(pid_file).st_mode)
    if os.name != "nt":
        assert mode == 0o644

    # Sscanf("%d") round-trip.
    assert daemon_mod._sscanf_int(raw) == pid


@pytest.mark.parametrize(
    "data,expected",
    [
        (b"42", 42),
        (b"  7", 7),
        (b"123\n", 123),
        (b"+9", 9),
        (b"-5", -5),
        (b"100abc", 100),
        (b"", None),
        (b"   ", None),
        (b"abc", None),
    ],
)
def test_sscanf_int_parsing(data, expected):
    """_sscanf_int mirrors Go's fmt.Sscanf("%d") leading-integer parse."""
    from claude_squad.daemon import daemon as daemon_mod

    assert daemon_mod._sscanf_int(data) == expected


def test_signal_string_names():
    """_signal_string renders SIGINT/SIGTERM like Go's os.Signal.String()."""
    import signal

    from claude_squad.daemon import daemon as daemon_mod

    assert daemon_mod._signal_string(signal.SIGINT) == "interrupt"
    assert daemon_mod._signal_string(signal.SIGTERM) == "terminated"
    assert daemon_mod._signal_string(None) == ""
