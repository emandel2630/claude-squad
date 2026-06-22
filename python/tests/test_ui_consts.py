"""Tests for claude_squad.ui.consts (port of ui/consts.go).

ui/consts.go ships no Go test. These tests pin the observable properties of the
:data:`FallBackText` banner instead of raw ANSI bytes (there are none here):
the banner is plain text, so we assert visible content, line count, and
lipgloss width/height. The expected geometry (height=15, width=49) and the
per-line layout were verified against the Go oracle
(`lipgloss.JoinVertical(lipgloss.Center, ...)`).
"""

import lipgloss
from claude_squad.ui.consts import FallBackText

# The two raw ASCII-art blocks, byte-for-byte from the Go source.
_CLAUDE_LINES = [
    "░█████╗░██╗░░░░░░█████╗░██╗░░░██╗██████╗░███████╗",
    "██╔══██╗██║░░░░░██╔══██╗██║░░░██║██╔══██╗██╔════╝",
    "██║░░╚═╝██║░░░░░███████║██║░░░██║██║░░██║█████╗░░",
    "██║░░██╗██║░░░░░██╔══██║██║░░░██║██║░░██║██╔══╝░░",
    "╚█████╔╝███████╗██║░░██║╚██████╔╝██████╔╝███████╗",
    "░╚════╝░╚══════╝╚═╝░░╚═╝░╚═════╝░╚═════╝░╚══════╝",
]
_SQUAD_LINES = [
    "░██████╗░██████╗░██╗░░░██╗░█████╗░██████╗░",
    "██╔════╝██╔═══██╗██║░░░██║██╔══██╗██╔══██╗",
    "╚█████╗░██║██╗██║██║░░░██║███████║██║░░██║",
    "░╚═══██╗╚██████╔╝██║░░░██║██╔══██║██║░░██║",
    "██████╔╝░╚═██╔═╝░╚██████╔╝██║░░██║██████╔╝",
]


def test_is_nonempty_string():
    assert isinstance(FallBackText, str)
    assert FallBackText != ""


def test_geometry_matches_go_oracle():
    # Verified against `lipgloss.JoinVertical(lipgloss.Center, ...)` in Go.
    assert lipgloss.height(FallBackText) == 15
    assert lipgloss.width(FallBackText) == 49
    assert len(FallBackText.split("\n")) == 15


def test_all_art_lines_present_verbatim():
    for line in _CLAUDE_LINES + _SQUAD_LINES:
        assert line in FallBackText


def test_box_drawing_chars_preserved():
    for ch in ["░", "█", "╗", "╔", "╚", "╝"]:
        assert ch in FallBackText


def test_layout_centered_like_go():
    # CLAUDE block (width 49) sits flush left; the narrower SQUAD block (width
    # 41) is centered, i.e. padded with 4 leading spaces. Blank padding lines
    # separate and bookend the blocks. This mirrors the Go oracle line-for-line.
    lines = FallBackText.split("\n")
    blank = " " * 49
    assert lines[0] == blank
    assert lines[1:7] == _CLAUDE_LINES
    assert lines[7] == blank
    assert lines[8] == blank
    for got, art in zip(lines[9:14], _SQUAD_LINES):
        assert got == "    " + art + "   "
    assert lines[14] == blank
