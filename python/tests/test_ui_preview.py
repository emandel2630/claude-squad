"""Port of the Go ``ui/preview_test.go``.

Mirrors the two Go tests case-for-case against the Python ``PreviewPane``:

* ``TestPreviewScrolling`` -> :func:`test_preview_scrolling`: drives the full
  scroll-mode lifecycle (normal -> enter scroll on ``ScrollUp`` -> many
  ``ScrollUp`` / ``ScrollDown`` -> ``ResetToNormalMode``) over a mocked tmux
  session whose ``capture-pane -S -`` returns the full 100-line history and
  whose regular ``capture-pane`` returns the last 20 lines.
* ``TestPreviewContentWithoutScrolling`` -> :func:`test_preview_content_without_scrolling`:
  a single ``UpdateContent`` on a freshly started instance shows the captured
  content in normal (non-fallback, non-scroll) mode.

Test infrastructure mirrors the Go helpers:

* ``setup_test_environment`` == ``setupTestEnvironment`` (real git repo +
  mock-PTY tmux session + started instance, with a cleanup callback).
* ``setup_git_repo`` == ``setupGitRepo``.
* ``MockPtyFactory`` == the Go ``MockPtyFactory`` -- on ``start`` it creates a
  real temp file AND runs the command through the mock executor so the
  ``has-session`` / ``new-session`` session-creation logic fires (exactly like
  the Go mock).

Translation of Go raw-output assertions to observable properties (per the
porting ground rules): the Go test reads private struct fields
(``previewPane.isScrolling``, ``previewPane.previewState`` ) and the raw
``viewport.View()`` string.  The Python port exposes the same state via the
``is_scrolling`` / ``preview_state`` properties and the ``viewport`` property,
and compares ANSI-stripped visible content rather than byte-identical SGR.

Requires a real ``git`` binary on PATH (same as the Go test).  ``tmux`` is fully
mocked, so no tmux binary is needed.
"""

from __future__ import annotations

import os
import random
import shutil
import subprocess
import tempfile
import time

import pytest

import ansi
from claude_squad import cmd as cmd_pkg
from claude_squad.cmd import MockCmdExec, to_string
from claude_squad.session import Status
from claude_squad.session.instance import InstanceOptions, NewInstance
from claude_squad.session.tmux.tmux import new_tmux_session
from claude_squad.ui.preview import NewPreviewPane


def _git_available() -> bool:
    return shutil.which("git") is not None


pytestmark = pytest.mark.skipif(not _git_available(), reason="git not available")


# ---------------------------------------------------------------------------
# Mock PTY factory (Go ``MockPtyFactory``)
# ---------------------------------------------------------------------------


class _MockPtyFile:
    """Minimal ``PtyFile`` surface over a real temp file (``close`` is used)."""

    def __init__(self, f):
        self._f = f

    def write(self, data: bytes) -> int:
        return os.write(self._f.fileno(), data)

    def read(self, n: int = 4096) -> bytes:
        return os.read(self._f.fileno(), n)

    def fileno(self) -> int:
        return self._f.fileno()

    def close(self) -> None:
        try:
            self._f.close()
        except OSError:
            pass


class MockPtyFactory:
    """Test double for ``PtyFactory`` (Go ``MockPtyFactory``).

    ``start`` opens a real temp file (Go: ``os.OpenFile(..., O_CREATE|O_RDWR)``),
    records the command and file, AND runs the command through the mock executor
    to trigger session-creation logic (Go: ``pt.cmdExec.Run(cmd)``).
    """

    def __init__(self, name: str, cmd_exec: MockCmdExec):
        self._name = name
        self._cmd_exec = cmd_exec
        self.cmds = []
        self.files = []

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
        # Execute through the mock to trigger session creation logic.
        self._cmd_exec.run(cmd)
        return _MockPtyFile(f), None

    def close(self):
        pass


# ---------------------------------------------------------------------------
# Test environment setup (Go ``setupGitRepo`` / ``setupTestEnvironment``)
# ---------------------------------------------------------------------------


def _run_git(workdir: str, *args: str) -> None:
    """Run ``git <args>`` in ``workdir``, failing the test on a non-zero exit."""
    proc = subprocess.run(
        ["git", *args],
        cwd=workdir,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    if proc.returncode != 0:
        pytest.fail(
            "git {} failed: exit {}\n{}".format(
                list(args), proc.returncode, proc.stdout.decode("utf-8", "replace")
            )
        )


def setup_git_repo(workdir: str) -> None:
    """Initialize a git repository with one commit (Go ``setupGitRepo``)."""
    _run_git(workdir, "init")
    _run_git(workdir, "config", "--local", "user.email", "test@example.com")
    _run_git(workdir, "config", "--local", "user.name", "Test User")

    test_file = os.path.join(workdir, "test.txt")
    with open(test_file, "w", encoding="utf-8") as f:
        f.write("test content")

    _run_git(workdir, "add", "test.txt")
    _run_git(workdir, "commit", "-m", "initial commit")


class _Setup:
    """Container mirroring Go's ``testSetup`` struct."""

    def __init__(self, workdir, instance, session_name, cleanup_fn):
        self.workdir = workdir
        self.instance = instance
        self.session_name = session_name
        self.cleanup_fn = cleanup_fn


def setup_test_environment(name: str, cmd_exec: MockCmdExec, tmp_home: str) -> _Setup:
    """Build a started instance over a mocked tmux session (Go ``setupTestEnvironment``).

    ``tmp_home`` is used as ``$HOME`` so the worktree lands under a temp
    ``~/.claude-squad`` (the Go test relies on ``t.TempDir()`` HOME isolation
    being arranged by the caller via monkeypatch).
    """
    workdir = tempfile.mkdtemp()
    setup_git_repo(workdir)

    random_suffix = time.time_ns() % 10000000
    session_name = "test-preview-{}-{}-{}".format(name, time.time_ns(), random_suffix)

    instance = NewInstance(
        InstanceOptions(
            title=session_name,
            path=workdir,
            program="bash",
            auto_yes=False,
        )
    )

    pty_factory = MockPtyFactory(name, cmd_exec)
    tmux_session = new_tmux_session(session_name, "bash", pty_factory, cmd_exec)
    instance.SetTmuxSession(tmux_session)

    instance.Start(True)

    def cleanup_fn():
        try:
            instance.Kill()
        except Exception:  # noqa: BLE001 - ignore cleanup errors (Go ``_ =``)
            pass

    return _Setup(workdir, instance, session_name, cleanup_fn)


# ---------------------------------------------------------------------------
# TestPreviewScrolling
# ---------------------------------------------------------------------------


def test_preview_scrolling(monkeypatch, tmp_path):
    """Full scroll-mode lifecycle over a 100-line mocked history.

    Mirrors Go ``TestPreviewScrolling``: enters scroll mode via ``ScrollUp``,
    scrolls up 50x and down 25x, then ``ResetToNormalMode``, asserting the
    ``is_scrolling`` flag toggles correctly and the viewport stays populated.
    """
    temp_home = tmp_path / "home"
    temp_home.mkdir()
    monkeypatch.setenv("HOME", str(temp_home))

    num_lines = 100
    lines = [""] * (num_lines + 1)
    lines[0] = "$ seq 100"  # Command that was run.
    for i in range(1, num_lines + 1):
        lines[i] = str(i)
    full_content = "\n".join(lines)

    state = {"in_copy_mode": False, "scroll_position": 0, "session_created": False}

    def run_func(c: cmd_pkg.Cmd):
        cmd_str = to_string(c)

        # has-session: error (does-not-exist) until new-session has run.
        if "has-session" in cmd_str:
            if state["session_created"]:
                return None
            return Exception("session does not exist")

        if "new-session" in cmd_str:
            state["session_created"] = True
            return None

        if "attach-session" in cmd_str:
            return None

        if "copy-mode" in cmd_str:
            state["in_copy_mode"] = True
        if "send-keys" in cmd_str and "q" in cmd_str:
            state["in_copy_mode"] = False
            state["scroll_position"] = 0
        if "send-keys" in cmd_str and "Up" in cmd_str:
            if state["in_copy_mode"]:
                state["scroll_position"] += 1
        if "send-keys" in cmd_str and "Down" in cmd_str:
            if state["in_copy_mode"] and state["scroll_position"] > 0:
                state["scroll_position"] -= 1

        return None

    def output_func(c: cmd_pkg.Cmd):
        cmd_str = to_string(c)

        if "capture-pane" in cmd_str:
            if "display-message" in cmd_str and "copy_cursor_y" in cmd_str:
                return str(state["scroll_position"]).encode(), None

            # Full-history capture uses ``-S -`` (the Python options pass
            # ``-S - -E -``, so the ``-S -`` substring is present).
            if "-S -" in cmd_str:
                return full_content.encode(), None

            # Regular capture for normal preview mode -- last 20 lines.
            visible_lines = 20
            start_line = max(0, num_lines + 1 - visible_lines)
            visible_content = "\n".join(lines[start_line:])
            return visible_content.encode(), None

        return b"", None

    cmd_exec = MockCmdExec(run_func=run_func, output_func=output_func)

    setup = setup_test_environment("test_preview_scrolling", cmd_exec, str(temp_home))
    try:
        # Simulate running a command that produces lots of output.
        setup.instance.SendKeys("seq 100")
        setup.instance.SendKeys("")  # Simulate pressing Enter.

        preview_pane = NewPreviewPane()
        preview_pane.set_size(80, 30)

        # Step 1: initial content -- normal preview mode.
        preview_pane.update_content(setup.instance)
        assert preview_pane.is_scrolling is False, "should not scroll initially"

        # Step 2: PreviewFullHistory returns all content.
        full_history = setup.instance.PreviewFullHistory()
        assert "$ seq 100" in full_history, "full history should contain the command"
        assert "1" in full_history, "full history should contain earliest output"

        # Step 3: enter scroll mode.
        preview_pane.scroll_up(setup.instance)
        assert preview_pane.is_scrolling is True, "should scroll after ScrollUp"

        # Step 4: viewport content present.
        viewport_content = preview_pane.viewport.view()
        assert viewport_content != ""

        # Step 5: scroll up multiple times (Go loops 50x; it only verifies no
        # errors and that the viewport content stays retrievable -- it does NOT
        # assert the top is reached, since 50 line-ups need not exhaust the
        # scrollback).  After scrolling up, earlier output is now in view.
        for _ in range(50):
            preview_pane.scroll_up(setup.instance)
        viewport_after_scroll_up = preview_pane.viewport.view()
        assert viewport_after_scroll_up != ""
        # The numbered scrollback lines are visible (we scrolled up into them).
        visible_up = ansi.strip_ansi(viewport_after_scroll_up)
        assert any(line.strip().isdigit() for line in visible_up.split("\n"))

        # Step 6: scroll down multiple times (Go loops 25x).
        for _ in range(25):
            preview_pane.scroll_down(setup.instance)
        viewport_after_scroll_down = preview_pane.viewport.view()
        assert viewport_after_scroll_down != ""

        # Step 7: reset to normal mode.
        preview_pane.reset_to_normal_mode(setup.instance)
        assert preview_pane.is_scrolling is False, "should not scroll after reset"
    finally:
        setup.cleanup_fn()


# ---------------------------------------------------------------------------
# TestPreviewContentWithoutScrolling
# ---------------------------------------------------------------------------


def test_preview_content_without_scrolling(monkeypatch, tmp_path):
    """A single update shows captured content in normal mode (Go counterpart)."""
    temp_home = tmp_path / "home"
    temp_home.mkdir()
    monkeypatch.setenv("HOME", str(temp_home))

    expected_content = "$ echo test\ntest"

    state = {"session_created": False}

    def run_func(c: cmd_pkg.Cmd):
        cmd_str = to_string(c)
        if "has-session" in cmd_str:
            if state["session_created"]:
                return None
            return Exception("session does not exist")
        if "new-session" in cmd_str:
            state["session_created"] = True
            return None
        return None

    def output_func(c: cmd_pkg.Cmd):
        cmd_str = to_string(c)
        if "capture-pane" in cmd_str:
            return expected_content.encode(), None
        return b"", None

    cmd_exec = MockCmdExec(run_func=run_func, output_func=output_func)

    setup = setup_test_environment(
        "test_preview_content_without_scrolling", cmd_exec, str(temp_home)
    )
    try:
        preview_pane = NewPreviewPane()
        preview_pane.set_size(80, 30)

        preview_pane.update_content(setup.instance)

        # Not scrolling, not fallback.
        assert preview_pane.is_scrolling is False, "should not be scrolling"
        assert preview_pane.preview_state.fallback is False, "should not be fallback"

        # previewState.text preserved exactly.
        assert preview_pane.preview_state.text == expected_content

        # Rendered output contains the content.
        rendered = str(preview_pane)
        assert "test" in ansi.strip_ansi(rendered)
    finally:
        setup.cleanup_fn()
