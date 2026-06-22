"""Port of the Go ``ui/terminal_test.go``.

Mirrors the Go test suite case-for-case for :class:`TerminalPane`
(``claude_squad.ui.terminal``):

- ``TestTerminalUpdateContent``   -> ``test_terminal_update_content``
- ``TestTerminalFallbackStates``  -> ``test_terminal_fallback_states``
- ``TestTerminalSessionCaching``  -> ``test_terminal_session_caching``
- ``TestTerminalScrolling``       -> ``test_terminal_scrolling``
- ``TestTerminalCloseForInstance``-> ``test_terminal_close_for_instance``

Translation notes (faithful port, not byte-identical):

* The Go tests inject a *mock* ``tmux.TmuxSession`` backed by ``MockCmdExec`` +
  ``MockPtyFactory`` and a ``makeStartedInstance`` that runs ``git init`` and
  ``instance.Start(true)``. To avoid spawning real ``git``/``tmux``/PTY
  subprocesses (which would be slow and environment-dependent), this port:
  - replaces the mock tmux session with a lightweight :class:`_FakeTmuxSession`
    that implements exactly the methods ``TerminalPane`` calls
    (``does_session_exist``, ``capture_pane_content``,
    ``capture_pane_content_with_options``, ``set_detached_size``, ``close``); and
  - builds a *started* instance directly (``_started = True`` + fake worktree),
    mirroring the ``_make_started_instance`` helper already used in
    ``test_storage.py``.
  These doubles reproduce the only observable behaviours the Go mocks provide:
  the session "exists" and capture-pane returns the configured content.
* ``TestTerminalUpdateContent``'s final ``String()`` assertion in Go checks the
  *raw* rendered string contains ``"whoami"``. lipgloss renders ANSI via Rich,
  so we assert on the ANSI-stripped visible content instead (APPEARANCE parity,
  per the porting ground rules).

Verified against the Go oracle:
    go test ./ui/... -run TestTerminal -v   -> ok
"""

from __future__ import annotations

import os
import re
import tempfile
from typing import List, Optional, Tuple

import pytest

from claude_squad import log
from claude_squad.session import instance as instance_mod
from claude_squad.session.instance import (
    Instance,
    InstanceOptions,
    NewInstance,
    Status,
)
from claude_squad.ui.terminal import NewTerminalPane, TerminalPane


_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _strip_ansi(s: str) -> str:
    """Remove SGR escape sequences, leaving the visible text."""
    return _ANSI_RE.sub("", s)


@pytest.fixture(autouse=True)
def _logging():
    """Mirror ``log.Initialize(false)`` / ``defer log.Close()`` in every test.

    ``log.logFileName`` is a module-level global that other test modules
    (notably ``test_log.py``) reassign without restoring, which can leave it
    pointing at a stale/non-existent path. Snapshot and reset it to the real
    default here so these tests initialize logging hermetically (mirroring Go's
    per-test ``log.Initialize`` with the default file path) and restore it
    afterwards so we do not leak state to other modules.
    """
    saved = log.logFileName
    log.logFileName = os.path.join(tempfile.gettempdir(), "claudesquad.log")
    log.Initialize(False)
    try:
        yield
    finally:
        # Go defers log.Close(); keep it quiet (don't print the log path).
        try:
            if log.globalLogFile is not None:
                log.globalLogFile.close()
        except Exception:  # noqa: BLE001
            pass
        log.logFileName = saved


# ---------------------------------------------------------------------------
# Test doubles
# ---------------------------------------------------------------------------
class _FakeTmuxSession:
    """Lightweight stand-in for ``tmux.TmuxSession``.

    Implements only the surface ``TerminalPane`` touches. ``capture_content`` is
    returned for normal captures *and* for full-history captures (the Go mock's
    ``OutputFunc`` likewise returns ``captureContent`` for any ``capture-pane``).
    """

    def __init__(self, capture_content: str, session_exists: bool = True) -> None:
        self._capture_content = capture_content
        self._session_exists = session_exists
        self.closed = False

    def does_session_exist(self) -> bool:
        return self._session_exists

    def capture_pane_content(self) -> Tuple[str, Optional[Exception]]:
        return self._capture_content, None

    def capture_pane_content_with_options(
        self, start: str, end: str
    ) -> Tuple[str, Optional[Exception]]:
        return self._capture_content, None

    def set_detached_size(self, width: int, height: int) -> Optional[Exception]:
        return None

    def close(self) -> Optional[Exception]:
        self.closed = True
        return None


class _FakeGitWorktree:
    """Minimal worktree exposing only ``GetWorktreePath`` (used via instance)."""

    def __init__(self, worktree_path: str) -> None:
        self._worktree_path = worktree_path

    def GetWorktreePath(self) -> str:  # noqa: N802 (Go-name parity)
        return self._worktree_path


def _make_started_instance(title: str, program: str = "bash") -> Instance:
    """Build an ``Instance`` reporting ``Started() == True`` without subprocesses.

    Mirrors ``makeStartedInstance`` in the Go test (a started instance with a
    worktree), but skips ``git init`` / ``instance.Start`` to keep the unit test
    hermetic — the ``TerminalPane`` only reads ``Title``, ``Status``,
    ``Started()`` off the instance.
    """
    inst = NewInstance(InstanceOptions(title=title, path="/abs", program=program))
    inst._started = True
    inst.Status = Status.Running
    inst._git_worktree = _FakeGitWorktree(worktree_path="/wt/" + title)
    return inst


def _inject_session(
    tp: TerminalPane, title: str, ts: _FakeTmuxSession, worktree_path: str
) -> None:
    """Inject a fake tmux session into the pane cache (Go ``injectSession``)."""
    from claude_squad.ui.terminal import _TerminalSession

    with tp._mu:
        tp.sessions[title] = _TerminalSession(
            tmux_session=ts, worktree_path=worktree_path
        )
        tp.current_title = title


# ---------------------------------------------------------------------------
# TestTerminalUpdateContent
# ---------------------------------------------------------------------------
def test_terminal_update_content():
    expected_content = "$ whoami\nuser\n$ ls\nfile1.txt  file2.txt"

    instance = _make_started_instance("update-content")

    tp = NewTerminalPane()
    tp.set_size(80, 30)

    # Inject a fake session that returns expected_content on capture.
    ts = _FakeTmuxSession(expected_content, session_exists=True)
    _inject_session(tp, instance.Title, ts, "/tmp/wt")

    # UpdateContent should set fallback=False and capture content.
    err = tp.update_content(instance)
    assert err is None

    with tp._mu:
        assert tp.fallback is False, (
            "should not be in fallback mode after successful content update"
        )
        assert tp.content == expected_content, (
            "content should match captured pane output"
        )

    # Verify String() output contains the content (ANSI-stripped: appearance).
    rendered = tp.string()
    assert "whoami" in _strip_ansi(rendered), (
        "rendered output should contain captured content"
    )


# ---------------------------------------------------------------------------
# TestTerminalFallbackStates
# ---------------------------------------------------------------------------
def test_terminal_fallback_states():
    tp = NewTerminalPane()
    tp.set_size(80, 30)

    # --- nil instance ---
    err = tp.update_content(None)
    assert err is None
    with tp._mu:
        assert tp.fallback is True, "should be in fallback mode for nil instance"
        assert "Select an instance" in tp.fallback_text, (
            "fallback text should prompt to select instance"
        )
        assert tp.content == "", "content should be empty in fallback mode"

    # --- paused instance ---
    # Create an instance without starting it, then set status to Paused.
    # UpdateContent checks Paused status before Started(), so no need to start.
    paused = NewInstance(InstanceOptions(title="paused-inst", path="/abs", program="bash"))
    paused.SetStatus(Status.Paused)

    err = tp.update_content(paused)
    assert err is None
    with tp._mu:
        assert tp.fallback is True, "should be in fallback mode for paused instance"
        assert "paused" in tp.fallback_text, "fallback text should mention paused"

    # --- not started instance ---
    not_started = NewInstance(
        InstanceOptions(title="not-started", path="/abs", program="bash")
    )
    err = tp.update_content(not_started)
    assert err is None
    with tp._mu:
        assert tp.fallback is True, (
            "should be in fallback mode for not-started instance"
        )
        assert "not started" in tp.fallback_text, (
            "fallback text should indicate not started"
        )


# ---------------------------------------------------------------------------
# TestTerminalSessionCaching
# ---------------------------------------------------------------------------
def test_terminal_session_caching():
    tp = NewTerminalPane()
    tp.set_size(80, 30)

    content1 = "session-1-content"
    ts1 = _FakeTmuxSession(content1, session_exists=True)

    content2 = "session-2-content"
    ts2 = _FakeTmuxSession(content2, session_exists=True)

    instance1 = _make_started_instance("cache1")
    instance2 = _make_started_instance("cache2")

    # Inject two separate sessions.
    _inject_session(tp, instance1.Title, ts1, "/tmp/wt1")

    from claude_squad.ui.terminal import _TerminalSession

    with tp._mu:
        tp.sessions[instance2.Title] = _TerminalSession(
            tmux_session=ts2, worktree_path="/tmp/wt2"
        )

    # Switch to instance1 and capture.
    with tp._mu:
        tp.current_title = instance1.Title

    err = tp.update_content(instance1)
    assert err is None
    with tp._mu:
        assert tp.content == content1

    # Switch to instance2 and capture.
    with tp._mu:
        tp.current_title = instance2.Title

    err = tp.update_content(instance2)
    assert err is None
    with tp._mu:
        assert tp.content == content2

    # Switch back to instance1 -- session should still exist (cached).
    with tp._mu:
        tp.current_title = instance1.Title

    err = tp.update_content(instance1)
    assert err is None
    with tp._mu:
        assert tp.content == content1, (
            "should get cached session content when switching back"
        )
        # Verify both sessions are still in the map.
        assert len(tp.sessions) == 2, "both sessions should be cached"


# ---------------------------------------------------------------------------
# TestTerminalScrolling
# ---------------------------------------------------------------------------
def test_terminal_scrolling():
    # Create content with many lines for scrolling.
    num_lines = 100
    lines: List[str] = ["line {}".format(i + 1) for i in range(num_lines)]
    full_content = "\n".join(lines)

    instance = _make_started_instance("scroll")

    tp = NewTerminalPane()
    tp.set_size(80, 30)

    ts = _FakeTmuxSession(full_content, session_exists=True)
    _inject_session(tp, instance.Title, ts, "/tmp/wt")

    # Initially not scrolling.
    assert tp.is_scrolling_mode() is False, "should not be scrolling initially"

    # ScrollUp should enter scroll mode.
    err = tp.scroll_up()
    assert err is None
    assert tp.is_scrolling_mode() is True, "should be in scroll mode after ScrollUp"

    # Viewport should contain the content.
    view_content = tp.viewport.View()
    assert view_content != "", "viewport should have content in scroll mode"

    # ScrollDown should continue in scroll mode.
    err = tp.scroll_down()
    assert err is None
    assert tp.is_scrolling_mode() is True, (
        "should still be in scroll mode after ScrollDown"
    )

    # ResetToNormalMode should exit scroll mode.
    tp.reset_to_normal_mode()
    assert tp.is_scrolling_mode() is False, (
        "should not be scrolling after ResetToNormalMode"
    )

    # Viewport content should be cleared.
    with tp._mu:
        assert tp.is_scrolling is False, "is_scrolling should be false"


# ---------------------------------------------------------------------------
# TestTerminalCloseForInstance
# ---------------------------------------------------------------------------
def test_terminal_close_for_instance():
    tp = NewTerminalPane()
    tp.set_size(80, 30)

    content = "some content"

    instance1 = _make_started_instance("close1")
    instance2 = _make_started_instance("close2")

    ts1 = _FakeTmuxSession(content, session_exists=True)
    ts2 = _FakeTmuxSession(content, session_exists=True)

    _inject_session(tp, instance1.Title, ts1, "/tmp/wt1")

    from claude_squad.ui.terminal import _TerminalSession

    with tp._mu:
        tp.sessions[instance2.Title] = _TerminalSession(
            tmux_session=ts2, worktree_path="/tmp/wt2"
        )

    # Verify both sessions exist.
    with tp._mu:
        assert len(tp.sessions) == 2

    # Close instance1's session.
    tp.close_for_instance(instance1.Title)

    # Only instance2 should remain.
    with tp._mu:
        assert len(tp.sessions) == 1, (
            "should have only 1 session after closing instance1"
        )
        assert instance1.Title not in tp.sessions, (
            "instance1 session should be removed"
        )
        assert instance2.Title in tp.sessions, (
            "instance2 session should still exist"
        )
        assert tp.current_title == "", (
            "currentTitle should be cleared when closing current instance"
        )

    # instance1's session should have been closed.
    assert ts1.closed is True

    # Closing a non-existent instance should not raise.
    tp.close_for_instance("non-existent")

    with tp._mu:
        assert len(tp.sessions) == 1, (
            "non-existent close should not affect existing sessions"
        )
