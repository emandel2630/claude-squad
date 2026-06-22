"""Pin down the load-bearing semantics of the ``ansi`` width/cut helpers.

These are *not* ports of Go tests -- they pin the behaviour that the foundation
spec (foundation.md §4.2) says everything else in the runtime relies on:

* ``printable_width`` ignores SGR escape sequences and counts wide (CJK) glyphs
  as 2 columns (it is the single most important primitive);
* ``truncate`` is ANSI-safe, reserves room for its tail, and drops a straddling
  wide glyph rather than half-rendering it;
* ``cut_left`` drops left columns while re-emitting the active SGR state so the
  surviving tail keeps its styling.
"""

import ansi


# ---------------------------------------------------------------------------
# printable_width  (ansi.PrintableRuneWidth)
# ---------------------------------------------------------------------------


def test_printable_width_plain_ascii():
    assert ansi.printable_width("hello") == 5
    assert ansi.printable_width("") == 0


def test_printable_width_ignores_sgr():
    # Colour codes carry no printable width.
    assert ansi.printable_width("\x1b[31mhi\x1b[0m") == 2
    assert ansi.printable_width("\x1b[1;38;5;205mABCD\x1b[0m") == 4


def test_printable_width_wide_cjk_counts_as_two():
    # Each CJK glyph is 2 cells.
    assert ansi.printable_width("你好") == 4
    # Mixed: 2 ASCII + one wide glyph (2) = 4.
    assert ansi.printable_width("ab好") == 4


def test_printable_width_sgr_plus_wide():
    # The combination the spec calls out: SGR-wrapped wide chars.
    assert ansi.printable_width("\x1b[32m你好\x1b[0m") == 4
    assert ansi.printable_width("\x1b[7m字\x1b[27mx") == 3


def test_printable_width_strips_osc():
    # OSC sequence (e.g. a hyperlink) terminated by BEL contributes no width.
    s = "\x1b]8;;http://example.com\x07link\x1b]8;;\x07"
    assert ansi.printable_width(s) == 4


def test_printable_width_combining_and_control_zero():
    # Control chars / combining marks add 0 columns.
    assert ansi.printable_width("a\x00b") == 2  # NUL = 0
    # e + combining acute accent renders in one cell.
    assert ansi.printable_width("é") == 1


# ---------------------------------------------------------------------------
# strip_ansi / rune_width / is_terminator
# ---------------------------------------------------------------------------


def test_strip_ansi():
    assert ansi.strip_ansi("\x1b[31mred\x1b[0m") == "red"
    assert ansi.strip_ansi("plain") == "plain"


def test_rune_width():
    assert ansi.rune_width("a") == 1
    assert ansi.rune_width("好") == 2
    assert ansi.rune_width("\x00") == 0  # control clamps to 0


def test_is_terminator():
    # SGR terminator and arrow finals are terminators.
    assert ansi.is_terminator("m")
    assert ansi.is_terminator("A")
    assert ansi.is_terminator("Z")
    # CSI introducer is NOT a terminator (otherwise cut_left breaks).
    assert not ansi.is_terminator("[")
    assert not ansi.is_terminator("0")
    assert not ansi.is_terminator("")


# ---------------------------------------------------------------------------
# get_lines  (overlay.getLines)
# ---------------------------------------------------------------------------


def test_get_lines_basic():
    lines, widest = ansi.get_lines("ab\ncde\nf")
    assert lines == ["ab", "cde", "f"]
    assert widest == 3


def test_get_lines_empty_string_one_element():
    # strings.Split("", "\n") -> [""]; widest 0.
    lines, widest = ansi.get_lines("")
    assert lines == [""]
    assert widest == 0


def test_get_lines_widest_is_printable_width():
    # SGR doesn't inflate the widest measurement; wide glyph counts as 2.
    lines, widest = ansi.get_lines("\x1b[31mhi\x1b[0m\n好")
    assert lines == ["\x1b[31mhi\x1b[0m", "好"]
    assert widest == 2


# ---------------------------------------------------------------------------
# truncate  (reflow/truncate.String)
# ---------------------------------------------------------------------------


def test_truncate_no_op_when_fits():
    assert ansi.truncate("hello", 10) == "hello"
    assert ansi.truncate("hello", 5) == "hello"


def test_truncate_plain():
    assert ansi.truncate("hello world", 5) == "hello"


def test_truncate_with_tail_reserves_width():
    # body + tail must fit in width.
    out = ansi.truncate("hello world", 8, "...")
    assert ansi.printable_width(out) <= 8
    assert out.endswith("...")
    assert out == "hello..."


def test_truncate_preserves_sgr():
    # Escape sequences are copied through and never counted toward width.
    out = ansi.truncate("\x1b[31mhello world\x1b[0m", 5)
    assert "\x1b[31m" in out
    assert ansi.printable_width(out) == 5


def test_truncate_drops_straddling_wide_glyph():
    # "a好b" widths: a=1, 好=2, b=1. Truncating to width 2 cannot fit the wide
    # glyph (would straddle), so only "a" survives.
    out = ansi.truncate("a好b", 2)
    assert out == "a"
    assert ansi.printable_width(out) == 1


def test_truncate_zero_width():
    assert ansi.truncate("anything", 0) == ""


# ---------------------------------------------------------------------------
# cut_left  (overlay.cutLeft)
# ---------------------------------------------------------------------------


def test_cut_left_plain():
    assert ansi.cut_left("hello", 2) == "llo"
    assert ansi.cut_left("hello", 0) == "hello"


def test_cut_left_drops_all():
    assert ansi.cut_left("hi", 5) == ""


def test_cut_left_preserves_active_sgr():
    # Cutting into the middle of a styled run must re-emit the active SGR so the
    # tail keeps its colour.
    out = ansi.cut_left("\x1b[31mhello\x1b[0m", 2)
    assert "\x1b[31m" in out
    assert ansi.printable_width(out) == 3  # "llo"
    assert ansi.strip_ansi(out) == "llo"


def test_cut_left_reset_clears_pending_state():
    # A reset before the cut point means there is no active style to carry.
    out = ansi.cut_left("\x1b[31mab\x1b[0mcdef", 4)
    # After the reset, the carried-across buffer is empty; "ef" survives plain.
    assert ansi.strip_ansi(out) == "ef"
    assert "\x1b[31m" not in out


def test_cut_left_wide_glyph_straddle_pads_space():
    # A 2-cell glyph straddling the cut boundary is replaced by a single space.
    # "好x": 好 occupies columns 0-1. Cutting 1 column lands mid-glyph.
    out = ansi.cut_left("好x", 1)
    assert ansi.printable_width(out) == 1
