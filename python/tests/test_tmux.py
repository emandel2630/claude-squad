"""Port of the Go ``session/tmux/tmux_test.go``.

Mirrors the Go tests case-for-case with identical expected literals:

- ``MockPtyFactory``: records the commands it was asked to start and the file
  handles it created (real temp files, like the Go mock's ``os.OpenFile``).
- ``TestSanitizeName``: name sanitization (whitespace collapse + ``.`` -> ``_``).
- ``TestStartTmuxSession``: full ``Start`` lifecycle — exact tmux argv for the
  two PTY-started commands, two files created, file[0] closed after polling,
  file[1] (attach) still open.

Verified against the Go oracle:
    go test ./session/tmux/... -v
    --- PASS: TestSanitizeName
    --- PASS: TestStartTmuxSession
"""

from __future__ import annotations

import os
import random
import tempfile

from claude_squad import cmd as cmd_pkg
from claude_squad.cmd import MockCmdExec, to_string
from claude_squad.session.tmux import TmuxPrefix, NewTmuxSession
from claude_squad.session.tmux.tmux import new_tmux_session


class _MockPtyFile:
    """Wrapper exposing the ``PtyFile`` surface over a real temp file.

    ``TmuxSession`` calls ``.close()`` (on the new-session PTY after polling)
    and ``.write()``/``.read()`` (during attach); the underlying real file lets
    the test assert open/closed state via ``os.fstat``.
    """

    def __init__(self, f):
        self._f = f

    def write(self, data: bytes) -> int:
        return os.write(self._f.fileno(), data)

    def read(self, n: int = 4096) -> bytes:
        return os.read(self._f.fileno(), n)

    def fileno(self) -> int:
        return self._f.fileno()

    def close(self) -> None:
        self._f.close()


class MockPtyFactory:
    """Test double for ``PtyFactory`` (Go ``MockPtyFactory``).

    ``start`` creates a real temp file (mirroring the Go mock's
    ``os.OpenFile(..., O_CREATE|O_RDWR, 0644)``), records the command and the
    file, and returns the wrapped handle with ``None`` error.
    """

    def __init__(self, name: str):
        self._name = name
        self.cmds = []  # list[cmd_pkg.Cmd]
        self.files = []  # list[file objects] (real temp files)

    def start(self, cmd):
        file_path = os.path.join(
            tempfile.gettempdir(),
            "pty-{}-{}".format(self._name, random.randint(0, 2**31 - 1)),
        )
        try:
            fd = os.open(file_path, os.O_CREAT | os.O_RDWR, 0o644)
            f = os.fdopen(fd, "r+b")
        except OSError as e:
            return None, e
        self.cmds.append(cmd)
        self.files.append(f)
        return _MockPtyFile(f), None

    def close(self):
        pass


def _is_open(f) -> bool:
    """Return True if the file handle is still open (Go's Stat succeeds)."""
    try:
        os.fstat(f.fileno())
        return True
    except (OSError, ValueError):
        return False


def test_sanitize_name():
    session = NewTmuxSession("asdf", "program")
    assert session.sanitized_name == TmuxPrefix + "asdf"

    session = NewTmuxSession("a sd f . . asdf", "program")
    assert session.sanitized_name == TmuxPrefix + "asdf__asdf"


def test_start_tmux_session():
    pty_factory = MockPtyFactory("test_start_tmux_session")

    state = {"created": False}

    def run_func(c: cmd_pkg.Cmd):
        if "has-session" in to_string(c) and not state["created"]:
            state["created"] = True
            return Exception("session already exists")
        return None

    def output_func(c: cmd_pkg.Cmd):
        return b"output", None

    cmd_exec = MockCmdExec(run_func=run_func, output_func=output_func)

    workdir = tempfile.mkdtemp()
    session = new_tmux_session("test-session", "claude", pty_factory, cmd_exec)

    err = session.start(workdir)
    assert err is None, "expected no error, got: {}".format(err)

    assert len(pty_factory.cmds) == 2
    assert (
        to_string(pty_factory.cmds[0])
        == "tmux new-session -d -s claudesquad_test-session -c {} claude".format(
            workdir
        )
    )
    assert (
        to_string(pty_factory.cmds[1])
        == "tmux attach-session -t claudesquad_test-session"
    )

    assert len(pty_factory.files) == 2

    # File[0] (new-session PTY) should be closed after polling.
    assert not _is_open(pty_factory.files[0])
    # File[1] (attach PTY) should be open.
    assert _is_open(pty_factory.files[1])
