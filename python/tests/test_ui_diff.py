"""Tests for ``claude_squad.ui.diff`` (port of ``ui/diff.go``).

No ``ui/diff_test.go`` exists in the Go tree, so these are authored against the
spec + contracts (design/contracts.md §i) rather than ported.  Because lipgloss
emits ANSI through Rich, assertions check *observable* properties -- ANSI-stripped
visible text, presence/absence of SGR colour sequences for the exact contract hex
values, and viewport geometry (line counts) -- not byte-identical SGR with Go.
"""

from __future__ import annotations

import re

import pytest

from claude_squad.ui.diff import (
    AdditionStyle,
    DeletionStyle,
    HunkStyle,
    DiffPane,
    NewDiffPane,
    new_diff_pane,
    colorize_diff,
)
from claude_squad.session.git.diff import DiffStats


# Contract hex colours -> the exact truecolor SGR Rich emits.
GREEN = "\x1b[38;2;34;197;94m"   # #22c55e additions
RED = "\x1b[38;2;239;68;68m"     # #ef4444 deletions
CYAN = "\x1b[38;2;14;165;233m"   # #0ea5e9 hunk headers

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def strip(s: str) -> str:
    """ANSI-strip a rendered string to its visible text."""
    return _ANSI_RE.sub("", s)


class StubInstance:
    """Minimal ``session.Instance`` stand-in exposing the two methods SetDiff
    calls: ``Started()`` and ``GetDiffStats()``."""

    def __init__(self, started: bool, stats):
        self._started = started
        self._stats = stats

    def Started(self) -> bool:  # noqa: N802 - mirrors Go method name
        return self._started

    def GetDiffStats(self):  # noqa: N802 - mirrors Go method name
        return self._stats


# --- construction ------------------------------------------------------------
def test_new_diff_pane_initial_state():
    d = NewDiffPane()
    assert isinstance(d, DiffPane)
    assert d.diff == ""
    assert d.stats == ""
    assert d.width == 0
    assert d.height == 0
    # NewDiffPane and new_diff_pane are the same constructor.
    assert isinstance(new_diff_pane(), DiffPane)


def test_set_size_updates_pane_and_viewport():
    d = NewDiffPane()
    d.SetSize(40, 6)
    assert d.width == 40 and d.height == 6
    assert d.viewport.Width == 40 and d.viewport.Height == 6
    # View is exactly `height` lines.
    assert d.String().count("\n") + 1 == 6


def test_set_size_with_empty_content_does_not_set_viewport():
    # Both diff and stats empty -> viewport content untouched (stays blank).
    d = NewDiffPane()
    d.SetSize(10, 3)
    assert strip(d.String()).strip() == ""


# --- status-message states (contracts §i exact strings) ----------------------
def test_none_instance_shows_no_changes():
    d = NewDiffPane()
    d.SetSize(40, 5)
    d.SetDiff(None)
    assert "No changes" in strip(d.String())


def test_unstarted_instance_shows_no_changes():
    d = NewDiffPane()
    d.SetSize(40, 5)
    d.SetDiff(StubInstance(False, None))
    assert "No changes" in strip(d.String())


def test_nil_stats_shows_setting_up_worktree():
    d = NewDiffPane()
    d.SetSize(40, 5)
    d.SetDiff(StubInstance(True, None))
    assert "Setting up worktree..." in strip(d.String())


def test_stats_error_shows_error_message():
    d = NewDiffPane()
    d.SetSize(40, 5)
    d.SetDiff(StubInstance(True, DiffStats(error=RuntimeError("boom"))))
    # Go formats fmt.Sprintf("Error: %v", err) -> "Error: " + err message.
    assert "Error: boom" in strip(d.String())


def test_empty_stats_clears_and_shows_no_changes():
    d = NewDiffPane()
    d.SetSize(40, 5)
    # First populate, then feed empty stats -> fields cleared.
    d.SetDiff(StubInstance(True, DiffStats(content="@@ x @@\n", added=1, removed=0)))
    assert d.stats != "" and d.diff != ""
    d.SetDiff(StubInstance(True, DiffStats()))
    assert d.stats == "" and d.diff == ""
    assert "No changes" in strip(d.String())


# --- populated state ---------------------------------------------------------
def test_populated_stats_header_format():
    d = NewDiffPane()
    d.SetSize(60, 10)
    st = DiffStats(content="@@ -1 +1 @@\n+new\n-old\n", added=3, removed=2)
    d.SetDiff(StubInstance(True, st))
    visible = strip(d.String())
    # Exact contract format strings: "%d additions(+)" / "%d deletions(-)".
    assert "3 additions(+)" in visible
    assert "2 deletions(-)" in visible


def test_populated_stats_header_colours():
    d = NewDiffPane()
    d.SetSize(60, 10)
    st = DiffStats(content="@@ -1 +1 @@\n+new\n", added=7, removed=4)
    d.SetDiff(StubInstance(True, st))
    out = d.String()
    # Additions rendered green, deletions red.
    assert GREEN + "7 additions(+)" in out
    assert RED + "4 deletions(-)" in out


# --- colorize_diff -----------------------------------------------------------
def test_colorize_hunk_header_cyan():
    out = colorize_diff("@@ -1,2 +1,3 @@\n")
    assert out.startswith(CYAN + "@@ -1,2 +1,3 @@")
    assert out.endswith("\n")


def test_colorize_added_line_green():
    out = colorize_diff("+added\n")
    assert out == GREEN + "+added" + "\x1b[0m\n" or out.startswith(GREEN + "+added")
    assert GREEN in out


def test_colorize_deleted_line_red():
    out = colorize_diff("-removed\n")
    assert RED in out
    assert out.lstrip().startswith(RED) or out.startswith(RED)


def test_colorize_single_char_plus_minus_are_coloured():
    assert GREEN in colorize_diff("+")
    assert RED in colorize_diff("-")


def test_colorize_metadata_lines_uncoloured():
    # +++ and --- are file-metadata, must NOT be colourised.
    plus_meta = colorize_diff("+++ b/file.go\n")
    minus_meta = colorize_diff("--- a/file.go\n")
    assert GREEN not in plus_meta
    assert RED not in minus_meta
    assert "+++ b/file.go\n" in plus_meta
    assert "--- a/file.go\n" in minus_meta


def test_colorize_context_line_uncoloured():
    out = colorize_diff(" unchanged context\n")
    assert _ANSI_RE.search(out) is None
    assert out == " unchanged context\n\n"


def test_colorize_preserves_empty_lines():
    # Trailing newline -> trailing empty element from split; emitted as "\n".
    out = colorize_diff("+a\n\n-b")
    visible = strip(out)
    assert "+a\n\n-b\n" == visible


def test_colorize_empty_input():
    # "".split("\n") == [""] -> single empty line preserved as "\n".
    assert colorize_diff("") == "\n"


# --- scrolling ---------------------------------------------------------------
def test_scroll_does_not_crash_on_empty():
    d = NewDiffPane()
    d.SetSize(20, 4)
    d.ScrollUp()
    d.ScrollDown()  # no-ops, must not raise


def test_scroll_down_then_up_moves_window():
    d = NewDiffPane()
    d.SetSize(20, 3)
    # Many content lines so the window can scroll.
    lines = "\n".join("line{}".format(i) for i in range(20))
    st = DiffStats(content=lines, added=1, removed=0)
    d.SetDiff(StubInstance(True, st))
    top = strip(d.String())
    d.ScrollDown()
    d.ScrollDown()
    scrolled = strip(d.String())
    assert scrolled != top
    d.ScrollUp()
    d.ScrollUp()
    assert strip(d.String()) == top


# --- module-level styles ------------------------------------------------------
def test_style_constants_render_contract_colours():
    assert GREEN in AdditionStyle.render("x")
    assert RED in DeletionStyle.render("x")
    assert CYAN in HunkStyle.render("x")


# --- set_size preserves scroll after populated -------------------------------
def test_set_size_rejoins_when_content_present():
    d = NewDiffPane()
    d.SetSize(40, 4)
    lines = "\n".join("L{}".format(i) for i in range(10))
    d.SetDiff(StubInstance(True, DiffStats(content=lines, added=2, removed=1)))
    # Resize -> viewport content re-joined; still renders header + diff.
    d.SetSize(50, 6)
    visible = strip(d.String())
    assert "2 additions(+)" in visible
    assert d.viewport.Width == 50 and d.viewport.Height == 6


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
