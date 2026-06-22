"""Tests for ``claude_squad.ui.overlay.overlay`` (the geometry leaf).

No ``overlay_test.go`` exists upstream, so these are authored fresh.  Every
expected value here was captured from the Go reference implementation
(``ui/overlay/overlay.go``) via an oracle harness:

    source .../goenv.sh && cd claude-squad && go test ./ui/overlay/ -run TestOracleCases -v

Per the porting ground rules, byte-identical SGR with Go is *not* the goal --
appearance parity is.  These tests therefore assert observable properties:
ANSI-stripped visible content, ``ansi.printable_width`` per line, line counts,
and the centering coordinates.  Each expected string below is exactly what the
Go oracle printed for the same inputs.
"""

import ansi
from claude_squad.ui.overlay.overlay import (
    CalculateCenterCoordinates,
    PlaceOverlay,
    clamp,
    cut_left,
    get_lines,
    whitespace,
)


def _stripped_lines(out: str) -> list[str]:
    lines, _ = get_lines(out)
    return [ansi.strip_ansi(line) for line in lines]


def _widths(out: str) -> list[int]:
    lines, _ = get_lines(out)
    return [ansi.printable_width(line) for line in lines]


# ---------------------------------------------------------------------------
# get_lines
# ---------------------------------------------------------------------------

def test_get_lines_empty_string():
    # Go contract: strings.Split("", "\n") -> [""] (one empty element), widest 0.
    lines, widest = get_lines("")
    assert lines == [""]
    assert widest == 0


def test_get_lines_widest_ignores_ansi():
    lines, widest = get_lines("\x1b[31mred\x1b[0m\nlonger line")
    assert lines == ["\x1b[31mred\x1b[0m", "longer line"]
    assert widest == len("longer line")


# ---------------------------------------------------------------------------
# CalculateCenterCoordinates
# ---------------------------------------------------------------------------

def test_center_coordinates_matches_oracle():
    # Oracle: cx=1 cy=1
    cx, cy = CalculateCenterCoordinates(
        ["AB", "CD"], ["....", "....", "....", "...."], 2, 4
    )
    assert (cx, cy) == (1, 1)


def test_center_coordinates_truncates_toward_zero_on_negative():
    # fg wider than bg -> negative x; Go int division truncates toward zero.
    # (bgWidth - fgWidth) / 2 = (2 - 5) / 2 = -3 / 2 -> -1 in Go (not -2).
    cx, _ = CalculateCenterCoordinates(["AAAAA"], ["..", ".."], 5, 2)
    assert cx == -1


# ---------------------------------------------------------------------------
# PlaceOverlay -- positioning (oracle-anchored)
# ---------------------------------------------------------------------------

def test_place_overlay_plain_center():
    bg = "..........\n..........\n..........\n.........."
    out = PlaceOverlay(0, 0, "AB\nCD", bg, False, True)
    assert _stripped_lines(out) == [
        "..........",
        "....AB....",
        "....CD....",
        "..........",
    ]
    assert _widths(out) == [10, 10, 10, 10]


def test_place_overlay_plain_xy():
    bg = "..........\n..........\n.........."
    out = PlaceOverlay(2, 1, "XX\nYY", bg, False, False)
    assert _stripped_lines(out) == ["..........", "..XX......", "..YY......"]
    assert _widths(out) == [10, 10, 10]


def test_place_overlay_x0_top_left():
    out = PlaceOverlay(0, 0, "Z", "12345\n67890", False, False)
    assert _stripped_lines(out) == ["Z2345", "67890"]
    assert _widths(out) == [5, 5]


def test_place_overlay_negative_coords_clamped():
    # Negative x,y are clamped to 0,0.
    out = PlaceOverlay(-5, -5, "Q", "abcd\nefgh", False, False)
    assert _stripped_lines(out) == ["Qbcd", "efgh"]
    assert _widths(out) == [4, 4]


def test_place_overlay_single_line_fg_into_middle():
    out = PlaceOverlay(3, 0, "MID", "0123456789", False, False)
    assert _stripped_lines(out) == ["012MID6789"]
    assert _widths(out) == [10]


def test_place_overlay_oversize_returns_fg():
    # fg larger than bg in both dimensions -> fg returned unchanged.
    fg = "AAAAA\nBBBBB\nCCCCC"
    out = PlaceOverlay(0, 0, fg, "..\n..", False, False)
    assert out == fg
    assert _stripped_lines(out) == ["AAAAA", "BBBBB", "CCCCC"]


def test_place_overlay_preserves_geometry_with_ansi_background():
    # Background has colour SGR that gets faded; the visible glyphs and widths
    # must still match the oracle exactly.
    out = PlaceOverlay(1, 0, "F", "\x1b[31mred\x1b[0mtext", False, False)
    assert _stripped_lines(out) == ["rFdtext"]
    assert _widths(out) == [7]


def test_place_overlay_fades_background_colors():
    # The red foreground SGR (\x1b[31m) must be rewritten to dim grey 240, and
    # the reset (\x1b[0m) must be preserved.
    out = PlaceOverlay(0, 0, "X", "\x1b[31mred\x1b[0m", False, False)
    assert "\x1b[31m" not in out          # original colour gone
    assert "\x1b[38;5;240m" in out        # faded replacement present
    assert "\x1b[0m" in out               # reset preserved
    assert _stripped_lines(out) == ["Xed"]


def test_place_overlay_shadow_is_observationally_noop():
    # shadow=True recursively calls PlaceOverlay and discards the result in Go;
    # the composited output must be identical to shadow=False.
    bg = "..........\n..........\n.........."
    with_shadow = PlaceOverlay(2, 1, "XX\nYY", bg, True, False)
    without_shadow = PlaceOverlay(2, 1, "XX\nYY", bg, False, False)
    assert with_shadow == without_shadow


# ---------------------------------------------------------------------------
# cut_left (oracle-anchored)
# ---------------------------------------------------------------------------

def test_cut_left_plain():
    assert cut_left("0123456789", 3) == "3456789"


def test_cut_left_zero_returns_full():
    assert cut_left("abc", 0) == "abc"


def test_cut_left_beyond_width_returns_empty():
    assert cut_left("abc", 10) == ""


def test_cut_left_preserves_active_ansi_drops_reset():
    # Oracle: \x1b[31mllo\x1b[0mworld -- the active \x1b[31m is carried across
    # the cut, the trailing reset is preserved (it was past the cut point).
    out = cut_left("\x1b[31mhello\x1b[0mworld", 2)
    assert ansi.strip_ansi(out) == "lloworld"
    assert ansi.printable_width(out) == 8
    assert out.startswith("\x1b[31m")


def test_cut_left_drops_reset_before_cut():
    # Oracle: cut_left("a\x1b[1mbc\x1b[0mdef", 4) == "ef" (no carried SGR; the
    # reset cancelled the pending \x1b[1m before the cut boundary).
    out = cut_left("a\x1b[1mbc\x1b[0mdef", 4)
    assert ansi.strip_ansi(out) == "ef"
    assert ansi.printable_width(out) == 2


# ---------------------------------------------------------------------------
# clamp
# ---------------------------------------------------------------------------

def test_clamp():
    assert clamp(5, 0, 10) == 5
    assert clamp(-3, 0, 10) == 0
    assert clamp(99, 0, 10) == 10
    assert clamp(7, 7, 7) == 7


# ---------------------------------------------------------------------------
# whitespace.render
# ---------------------------------------------------------------------------

def test_whitespace_render_default_spaces():
    ws = whitespace()
    assert ws.render(5) == "     "
    assert ansi.printable_width(ws.render(5)) == 5


def test_whitespace_render_zero_width():
    assert whitespace().render(0) == ""


def test_whitespace_render_custom_chars_cycle():
    ws = whitespace(chars="ab")
    out = ws.render(4)
    assert ansi.printable_width(out) == 4
    assert ansi.strip_ansi(out) == "abab"


def test_whitespace_render_applies_style():
    ws = whitespace(style=lambda s: f"<{s}>")
    assert ws.render(3) == "<   >"
