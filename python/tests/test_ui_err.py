"""Tests for the ErrBox component (``claude_squad/ui/err.py``).

Ported from the behavioural contract of ``ui/err.go`` (there is no
``err_test.go`` in the Go tree, so these are new tests written against the Go
source's observable behaviour).

Per the porting ground rules, lipgloss renders ANSI via Rich, so byte-identical
SGR with Go is NOT the goal -- APPEARANCE parity is.  These tests therefore
assert on OBSERVABLE properties: ANSI-stripped visible content, ``lipgloss``
width/height dimensions, the ``//`` newline join, the rune-width-aware
truncation boundary (and its ``width < 3`` guard), and the presence of the
``#FF0000`` red SGR colour in the styled output.
"""

import ansi
import lipgloss
from claude_squad.ui.err import ErrBox, NewErrBox, err_style


# ---------------------------------------------------------------------------
# Construction / state
# ---------------------------------------------------------------------------


def test_new_err_box_zero_initialised():
    e = NewErrBox()
    assert isinstance(e, ErrBox)
    assert e.width == 0
    assert e.height == 0
    assert e.err is None


def test_set_error_and_clear():
    e = NewErrBox()
    e.set_error(ValueError("boom"))
    assert e.err is not None
    e.clear()
    assert e.err is None


def test_set_error_none_clears():
    e = NewErrBox()
    e.set_error(ValueError("boom"))
    e.set_error(None)
    assert e.err is None


def test_set_size_stores_width_then_height():
    e = NewErrBox()
    e.set_size(40, 1)  # SetSize(width, height)
    assert e.width == 40
    assert e.height == 1


# ---------------------------------------------------------------------------
# String() rendering -- dimensions
# ---------------------------------------------------------------------------


def test_no_error_renders_blank_box_of_exact_dims():
    e = NewErrBox()
    e.set_size(20, 1)
    out = str(e)
    # lipgloss.Place pads to exactly width x height.
    assert lipgloss.width(out) == 20
    assert lipgloss.height(out) == 1
    # Nothing visible.
    assert ansi.strip_ansi(out).strip() == ""


def test_simple_error_centred_in_box():
    e = NewErrBox()
    e.set_size(40, 1)
    e.set_error(Exception("oops"))
    out = str(e)
    assert lipgloss.width(out) == 40
    assert lipgloss.height(out) == 1
    assert "oops" in ansi.strip_ansi(out)


def test_multiline_height_box():
    e = NewErrBox()
    e.set_size(40, 5)
    e.set_error(Exception("hello"))
    out = str(e)
    assert lipgloss.width(out) == 40
    assert lipgloss.height(out) == 5
    assert "hello" in ansi.strip_ansi(out)


# ---------------------------------------------------------------------------
# Newline handling -> "//"
# ---------------------------------------------------------------------------


def test_newlines_joined_with_double_slash():
    e = NewErrBox()
    e.set_size(80, 1)  # wide enough that no truncation occurs
    e.set_error(Exception("line1\nline2"))
    visible = ansi.strip_ansi(str(e))
    assert "line1//line2" in visible
    assert "\n" not in visible.strip("\n")  # the box is a single visual row


def test_only_newlines_become_slashes():
    e = NewErrBox()
    e.set_size(80, 1)
    e.set_error(Exception("\n\n"))  # split -> ["", "", ""] -> join -> "////"
    visible = ansi.strip_ansi(str(e))
    assert "////" in visible


# ---------------------------------------------------------------------------
# Truncation (rune-width aware) and the width<3 guard
# ---------------------------------------------------------------------------


def test_long_error_truncated_with_ellipsis():
    e = NewErrBox()
    e.set_size(10, 1)  # limit = width-3 = 7
    e.set_error(Exception("abcdefghijklmnop"))
    visible = ansi.strip_ansi(str(e)).strip()
    # go-runewidth.Truncate(s, 7, "...") treats 7 as the TOTAL budget incl. the
    # tail, so the body is cut to 4 cols + "..." => "abcd..." (verified against
    # the Go oracle: runewidth.Truncate -> "abcd...", width 7).
    assert visible == "abcd..."
    assert ansi.printable_width(visible) == 7


def test_truncation_boundary_no_truncate_when_exactly_fits():
    # err width == width-3 means StringWidth(err) > width-3 is FALSE -> no trunc.
    e = NewErrBox()
    e.set_size(10, 1)  # limit = 7
    e.set_error(Exception("abcdefg"))  # width 7 == limit
    visible = ansi.strip_ansi(str(e)).strip()
    assert visible == "abcdefg"
    assert "..." not in visible


def test_truncation_triggers_one_over_limit():
    e = NewErrBox()
    e.set_size(10, 1)  # limit = 7
    e.set_error(Exception("abcdefgh"))  # width 8 > 7 -> truncate
    visible = ansi.strip_ansi(str(e)).strip()
    assert visible.endswith("...")
    assert ansi.printable_width(visible) <= 10


def test_width_guard_below_three_skips_truncation():
    # width < 3 => width-3 < 0 => guard false => NO truncation even if too wide.
    e = NewErrBox()
    e.set_size(2, 1)  # limit = -1, guard blocks truncation
    e.set_error(Exception("abcdefghij"))
    visible = ansi.strip_ansi(str(e))
    # The full (untruncated) message survives -- no ellipsis inserted.
    assert "abcdefghij" in visible
    assert "..." not in visible


def test_width_zero_skips_truncation():
    e = NewErrBox()
    e.set_size(0, 0)  # limit = -3, guard false
    e.set_error(Exception("some error"))
    visible = ansi.strip_ansi(str(e))
    assert "some error" in visible
    assert "..." not in visible


# ---------------------------------------------------------------------------
# CJK / wide-character truncation respects display columns
# ---------------------------------------------------------------------------


def test_cjk_truncation_by_display_width():
    e = NewErrBox()
    # limit = width-3. Each CJK glyph is 2 cols.
    e.set_size(9, 1)  # limit = 6 (total budget incl. "..." tail)
    e.set_error(Exception("你好世界你好"))  # 6 glyphs = 12 cols, far over limit
    out = str(e)
    visible = ansi.strip_ansi(out).strip()
    assert visible.endswith("...")
    # Verified against the Go oracle: runewidth.Truncate("你好世界你好", 6, "...")
    # -> "你..." (one 2-col glyph + 3-col tail = width 5).  Wide glyphs are
    # never split.
    assert visible == "你..."
    assert ansi.printable_width(visible) == 5


# ---------------------------------------------------------------------------
# Empty error message
# ---------------------------------------------------------------------------


def test_empty_error_message_renders_blank():
    e = NewErrBox()
    e.set_size(20, 1)
    e.set_error(Exception(""))  # .Error() == ""
    out = str(e)
    assert lipgloss.width(out) == 20
    assert ansi.strip_ansi(out).strip() == ""


# ---------------------------------------------------------------------------
# Colour contract: pure red #FF0000
# ---------------------------------------------------------------------------


def test_error_styled_red():
    # err_style.render emits the #FF0000 truecolor SGR (38;2;255;0;0).
    rendered = err_style.render("X")
    assert "\x1b[" in rendered  # has SGR styling
    assert "255;0;0" in rendered  # red foreground (truecolor 255,0,0)


def test_view_matches_str():
    e = NewErrBox()
    e.set_size(30, 1)
    e.set_error(Exception("hi"))
    assert e.view() == str(e)


# ---------------------------------------------------------------------------
# Chained workflow
# ---------------------------------------------------------------------------


def test_chained_set_then_clear_then_render():
    e = NewErrBox()
    e.set_size(40, 1)
    e.set_error(Exception("first"))
    assert "first" in ansi.strip_ansi(str(e))
    e.clear()
    assert ansi.strip_ansi(str(e)).strip() == ""
    # dimensions preserved after clear
    assert lipgloss.width(str(e)) == 40
