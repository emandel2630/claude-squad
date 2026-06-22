"""Pin down the load-bearing lipgloss layout/style semantics (foundation.md §2).

Focus is on the geometry the claude-squad UI relies on, measured ANSI-aware via
the ``ansi`` helpers (never ``len``):

* ``Style.render`` pads every line to ``width`` (with background fill);
* border frame-size getters are EXACT (tabbed_window sizing arithmetic);
* ``place`` / ``join_*`` pad to exact dims and are ANSI-aware;
* Style is clone-on-write (every setter returns a new Style);
* ``border()`` overloads (0 / 1 / 4 bool args);
* CSS-shorthand padding;
* post-construction Border field mutation (tab corner-glyph swapping).
"""

import ansi
import lipgloss


# ---------------------------------------------------------------------------
# Colours / adaptive colour
# ---------------------------------------------------------------------------


def test_color_is_str_subclass():
    c = lipgloss.Color("205")
    assert isinstance(c, str)
    assert c == "205"


def test_adaptive_color_resolves_dark_by_default():
    assert lipgloss.has_dark_background() is True
    ac = lipgloss.AdaptiveColor(light="#874BFD", dark="#7D56F4")
    s = lipgloss.NewStyle().foreground(ac)
    # Dark background -> resolves to the dark colour string.
    assert s.get_foreground() == "#7D56F4"


def test_adaptive_color_resolves_light_when_set_light():
    prev = lipgloss.has_dark_background()
    try:
        lipgloss.set_has_dark_background(False)
        s = lipgloss.NewStyle().foreground(
            lipgloss.AdaptiveColor(light="#111111", dark="#eeeeee")
        )
        assert s.get_foreground() == "#111111"
    finally:
        lipgloss.set_has_dark_background(prev)


# ---------------------------------------------------------------------------
# Clone-on-write
# ---------------------------------------------------------------------------


def test_style_setters_return_new_style():
    base = lipgloss.NewStyle()
    bolded = base.bold(True)
    assert bolded is not base
    # The original is untouched -- render of base has no bold SGR.
    assert "\x1b[1m" not in base.render("x")


def test_style_chain_does_not_mutate_intermediate():
    a = lipgloss.NewStyle().width(10)
    b = a.foreground(lipgloss.Color("205"))
    # a still has no foreground.
    assert a.get_foreground() == ""
    assert b.get_foreground() == "205"


def test_bare_style_zero_value_renders_plain():
    # lipgloss.Style{} zero value (list.go) -- no SGR, just the text.
    assert lipgloss.Style().render("hi") == "hi"


# ---------------------------------------------------------------------------
# render: width padding with background
# ---------------------------------------------------------------------------


def test_render_pads_to_width():
    out = lipgloss.NewStyle().width(10).render("hi")
    # Single line, padded to exactly 10 printable columns.
    assert "\n" not in out
    assert ansi.printable_width(out) == 10


def test_render_pads_every_line_to_width():
    out = lipgloss.NewStyle().width(8).render("a\nbb\nccc")
    lines = out.split("\n")
    assert len(lines) == 3
    for ln in lines:
        assert ansi.printable_width(ln) == 8


def test_render_width_wraps_overlong_line_each_line_padded():
    # lipgloss soft-wraps content wider than ``width``; every resulting line is
    # padded to exactly ``width`` (the load-bearing invariant). "abcdefgh" at
    # width 4 wraps into two 4-column lines.
    out = lipgloss.NewStyle().width(4).render("abcdefgh")
    lines = out.split("\n")
    assert len(lines) == 2
    for ln in lines:
        assert ansi.printable_width(ln) == 4
    assert ansi.strip_ansi(out).replace("\n", "") == "abcdefgh"


def test_render_background_fills_padding():
    out = lipgloss.NewStyle().width(6).background(lipgloss.Color("205")).render("hi")
    # The padded line is exactly 6 columns and carries a background SGR.
    assert ansi.printable_width(out) == 6
    assert "\x1b[" in out  # styling present (background fill)


def test_render_bold_underline_sgr():
    out = lipgloss.NewStyle().bold().underline().render("x")
    assert "\x1b[" in out
    assert ansi.strip_ansi(out) == "x"


def test_render_height_pads_lines():
    out = lipgloss.NewStyle().width(4).height(3).render("a")
    lines = out.split("\n")
    assert len(lines) == 3
    for ln in lines:
        assert ansi.printable_width(ln) == 4


# ---------------------------------------------------------------------------
# Padding CSS shorthand
# ---------------------------------------------------------------------------


def test_padding_one_arg_all_sides():
    s = lipgloss.NewStyle().padding(2)
    assert s.get_horizontal_padding() == 4  # left 2 + right 2
    assert s.get_vertical_padding() == 4    # top 2 + bottom 2


def test_padding_two_args_v_h():
    # padding(1, 2) -> top/bottom = 1, left/right = 2.
    s = lipgloss.NewStyle().padding(1, 2)
    assert s.get_vertical_padding() == 2
    assert s.get_horizontal_padding() == 4


def test_padding_four_args_explicit():
    # padding(t, r, b, l) = padding(1, 1, 0, 1) (list.go call site).
    s = lipgloss.NewStyle().padding(1, 1, 0, 1)
    # top 1 + bottom 0 = 1 vertical; left 1 + right 1 = 2 horizontal.
    assert s.get_vertical_padding() == 1
    assert s.get_horizontal_padding() == 2


def test_padding_top_only():
    s = lipgloss.NewStyle().padding_top(1)
    assert s.get_vertical_padding() == 1
    assert s.get_horizontal_padding() == 0


def test_padding_adds_columns_in_render():
    # Horizontal padding widens the rendered block.
    out = lipgloss.NewStyle().padding(0, 2).render("ab")
    # 2 left + 2 content + 2 right = 6 columns.
    assert ansi.printable_width(out) == 6


# ---------------------------------------------------------------------------
# Border presets + overloads + frame size
# ---------------------------------------------------------------------------


def test_rounded_border_glyphs():
    b = lipgloss.rounded_border()
    assert (b.top_left, b.top_right, b.bottom_left, b.bottom_right) == ("╭", "╮", "╰", "╯")
    assert b.top == "─" and b.left == "│"


def test_normal_border_glyphs():
    b = lipgloss.normal_border()
    assert (b.top_left, b.top_right, b.bottom_left, b.bottom_right) == ("┌", "┐", "└", "┘")


def test_border_all_sides_one_bool():
    # Border(b, true) -> all four sides. Frame size = 1 left + 1 right = 2 horiz,
    # 1 top + 1 bottom = 2 vert.
    s = lipgloss.NewStyle().border(lipgloss.normal_border(), True)
    assert s.get_horizontal_frame_size() == 2
    assert s.get_vertical_frame_size() == 2


def test_border_four_bools_no_top():
    # windowStyle: Border(NormalBorder(), false, true, true, true) -> no top.
    s = lipgloss.NewStyle().border(lipgloss.normal_border(), False, True, True, True)
    # vertical frame = top(0) + bottom(1) = 1; horizontal = left(1)+right(1)=2.
    assert s.get_vertical_frame_size() == 1
    assert s.get_horizontal_frame_size() == 2


def test_border_no_bool_turns_on_all_sides_fresh_style():
    # Border(b) on a fresh style draws a box (all sides on).
    s = lipgloss.NewStyle().border(lipgloss.rounded_border())
    assert s.get_horizontal_frame_size() == 2
    assert s.get_vertical_frame_size() == 2


def test_border_no_bool_keeps_existing_sides():
    # tabbed_window re-applies a corner-tweaked border via Border(b) (no bools),
    # expecting the already-active sides to be preserved.
    base = lipgloss.NewStyle().border(lipgloss.normal_border(), False, True, True, True)
    reapplied = base.border(lipgloss.rounded_border())
    _, top, right, bottom, left = reapplied.get_border()
    assert (top, right, bottom, left) == (False, True, True, True)


def test_frame_size_includes_padding_and_border():
    # activeTabStyle-like: all-side border + padding(0,1) -> frame size exact.
    s = lipgloss.NewStyle().border(lipgloss.rounded_border(), True).padding(0, 1)
    # horizontal = border 2 + padding 2 = 4.
    assert s.get_horizontal_frame_size() == 4
    # vertical = border 2 + padding 0 = 2.
    assert s.get_vertical_frame_size() == 2


def test_render_with_border_grows_by_frame():
    s = lipgloss.NewStyle().border(lipgloss.normal_border(), True)
    out = s.render("hi")
    # 3 lines: top edge, content, bottom edge.
    assert lipgloss.height(out) == 3
    # width = content 2 + 2 side borders = 4.
    assert lipgloss.width(out) == 4
    # Corner glyphs present.
    assert "┌" in out and "┘" in out


# ---------------------------------------------------------------------------
# Border field mutation post-construction (tab corner swap)
# ---------------------------------------------------------------------------


def test_get_border_returns_independent_copy():
    s = lipgloss.NewStyle().border(lipgloss.rounded_border(), True)
    border, _t, _r, _b, _l = s.get_border()
    # Mutate the fetched copy as tabbed_window does.
    border.bottom_left = "│"
    border.bottom = " "
    border.bottom_right = "└"
    # The style's own border is untouched.
    border2, *_ = s.get_border()
    assert border2.bottom_left == "╰"
    assert border2.bottom == "─"


def test_border_deep_copies_on_set():
    b = lipgloss.rounded_border()
    s = lipgloss.NewStyle().border(b, True)
    # Mutating the caller's struct after Border() must not affect the style.
    b.bottom = "X"
    border2, *_ = s.get_border()
    assert border2.bottom == "─"


def test_tab_border_with_bottom_pattern():
    # Reproduce tabBorderWithBottom("┘", " ", "└") exactly.
    border = lipgloss.rounded_border()
    border.bottom_left = "┘"
    border.bottom = " "
    border.bottom_right = "└"
    assert border.bottom_left == "┘"
    assert border.bottom == " "
    assert border.bottom_right == "└"
    # Other glyphs are still the rounded ones.
    assert border.top_left == "╭"


# ---------------------------------------------------------------------------
# width / height measurement
# ---------------------------------------------------------------------------


def test_width_max_printable_line():
    assert lipgloss.width("ab\ncde") == 3
    assert lipgloss.width("\x1b[31mhi\x1b[0m") == 2
    assert lipgloss.width("好\nx") == 2


def test_height_line_count():
    assert lipgloss.height("") == 1
    assert lipgloss.height("a") == 1
    assert lipgloss.height("a\nb\nc") == 3


# ---------------------------------------------------------------------------
# place -- exact dims, ANSI-aware
# ---------------------------------------------------------------------------


def test_place_exact_dimensions():
    out = lipgloss.place(20, 5, lipgloss.Center, lipgloss.Center, "hi")
    assert lipgloss.height(out) == 5
    for ln in out.split("\n"):
        assert ansi.printable_width(ln) == 20


def test_place_centers_content():
    out = lipgloss.place(10, 1, lipgloss.Center, lipgloss.Center, "ab")
    # 8 spaces of gap split 4/4 around "ab".
    assert out == "    ab    "


def test_place_left_top():
    out = lipgloss.place(6, 2, lipgloss.Left, lipgloss.Top, "x")
    lines = out.split("\n")
    assert lines[0] == "x     "
    assert ansi.printable_width(lines[1]) == 6


def test_place_ansi_aware():
    # A styled glyph: visible width 2, so 18 columns of padding to width 20.
    content = "\x1b[31m好\x1b[0m"
    out = lipgloss.place(20, 1, lipgloss.Center, lipgloss.Center, content)
    assert ansi.printable_width(out) == 20
    assert "\x1b[31m" in out


# ---------------------------------------------------------------------------
# join_horizontal / join_vertical -- ANSI-aware padding
# ---------------------------------------------------------------------------


def test_join_horizontal_concatenates_rows():
    left = "a\nbb"
    right = "1\n2"
    out = lipgloss.join_horizontal(lipgloss.Top, left, right)
    lines = out.split("\n")
    assert len(lines) == 2
    # Left block padded to its own width (2) then right appended.
    assert lines[0] == "a 1"
    assert lines[1] == "bb2"


def test_join_horizontal_pads_shorter_block_height():
    # Right block is shorter; Top alignment adds blank lines at the bottom.
    out = lipgloss.join_horizontal(lipgloss.Top, "a\nb\nc", "X")
    lines = out.split("\n")
    assert len(lines) == 3
    assert lines[0] == "aX"
    # Remaining rows have the right block padded with spaces (width 1).
    assert lines[1] == "b "
    assert lines[2] == "c "


def test_join_horizontal_ansi_aware_width():
    # Wide glyph in the left block: its width is 2, so the right block aligns
    # after 2 columns.
    out = lipgloss.join_horizontal(lipgloss.Top, "好", "x")
    assert out == "好x"
    assert ansi.printable_width(out) == 3


def test_join_vertical_pads_to_max_width():
    out = lipgloss.join_vertical(lipgloss.Left, "a", "bbb")
    lines = out.split("\n")
    assert lines[0] == "a  "  # padded to width 3
    assert lines[1] == "bbb"


def test_join_vertical_center_alignment():
    out = lipgloss.join_vertical(lipgloss.Center, "x", "aaaaa")
    lines = out.split("\n")
    # "x" centred in width 5 -> 2 left, 2 right.
    assert lines[0] == "  x  "
    assert lines[1] == "aaaaa"
