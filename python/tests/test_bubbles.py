"""Pin down the bubbles component semantics (foundation.md §3).

Covers the subset claude-squad relies on:

* ``viewport.view()`` returns exactly ``height`` lines, each clamped to
  ``width`` (ANSI-aware), with the scroll offset clamped to a valid range;
* ``spinner`` advances its frame only on a matching ``TickMsg`` and the Tick Cmd
  self-perpetuates;
* ``textarea`` set_value / value round-trip, width/height sizing, editing;
* ``key.Binding`` carries help metadata (``Help().Key`` / ``Help().Desc``).
"""

import ansi
import tea
from bubbles import key, spinner, textarea, viewport


# ===========================================================================
# key.Binding
# ===========================================================================


def test_new_binding_help_metadata():
    b = key.new_binding(key.with_keys("up", "k"), key.with_help("↑/k", "up"))
    assert b.keys == ["up", "k"]
    h = b.help()
    assert h.key == "↑/k"
    assert h.desc == "up"


def test_binding_go_name_aliases():
    # menu.go uses binding.Help().Key / binding.Help().Desc.
    b = key.NewBinding(key.WithKeys("shift+up"), key.WithHelp("shift+↑", "scroll"))
    assert b.Help().Key == "shift+↑"
    assert b.Help().Desc == "scroll"
    assert b.Keys == ["shift+up"]


def test_binding_empty_defaults():
    b = key.new_binding()
    assert b.keys == []
    assert b.help().key == ""
    assert b.help().desc == ""


# ===========================================================================
# viewport.Viewport
# ===========================================================================


def test_viewport_new_sets_fields():
    vp = viewport.new(0, 0)
    assert vp.width == 0
    assert vp.height == 0


def test_viewport_mutable_fields():
    # The call sites assign width/height directly (d.viewport.Width = w).
    vp = viewport.new(0, 0)
    vp.width = 20
    vp.height = 5
    assert vp.width == 20 and vp.height == 5
    # Go-name aliases also work.
    vp.Width = 30
    vp.Height = 6
    assert vp.width == 30 and vp.height == 6


def test_viewport_view_exactly_height_lines():
    vp = viewport.new(10, 4)
    vp.set_content("a\nb")
    out = vp.view()
    lines = out.split("\n")
    assert len(lines) == 4  # exactly height, padded with blanks


def test_viewport_view_each_line_exactly_width():
    vp = viewport.new(8, 3)
    vp.set_content("hi\nlonger line here\nx")
    for ln in vp.view().split("\n"):
        assert ansi.printable_width(ln) == 8


def test_viewport_view_truncates_wide_lines():
    vp = viewport.new(5, 1)
    vp.set_content("abcdefghij")
    out = vp.view()
    assert ansi.printable_width(out) == 5


def test_viewport_view_ansi_aware():
    vp = viewport.new(6, 1)
    vp.set_content("\x1b[31mhi\x1b[0m")
    out = vp.view()
    # Visible width is 6 (2 chars + 4 pad), SGR survives.
    assert ansi.printable_width(out) == 6
    assert "\x1b[31m" in out


def test_viewport_view_zero_height_empty():
    vp = viewport.new(10, 0)
    vp.set_content("content")
    assert vp.view() == ""


def test_viewport_scroll_clamping():
    vp = viewport.new(4, 2)
    vp.set_content("\n".join(str(i) for i in range(10)))  # 10 lines
    # Scroll way past the end; offset clamps so the view stays valid.
    vp.line_down(100)
    top = vp.view().split("\n")
    # Bottom of a 10-line buffer in a height-2 window shows lines 8 and 9.
    assert ansi.strip_ansi(top[0]).strip() == "8"
    assert ansi.strip_ansi(top[1]).strip() == "9"
    # Scrolling up past the start clamps to 0.
    vp.line_up(100)
    top = vp.view().split("\n")
    assert ansi.strip_ansi(top[0]).strip() == "0"


def test_viewport_goto_top_bottom():
    vp = viewport.new(4, 3)
    vp.set_content("\n".join(str(i) for i in range(20)))
    vp.goto_bottom()
    bottom = vp.view().split("\n")
    assert ansi.strip_ansi(bottom[-1]).strip() == "19"
    vp.goto_top()
    top = vp.view().split("\n")
    assert ansi.strip_ansi(top[0]).strip() == "0"


def test_viewport_set_content_empty_then_goto_top_resets():
    vp = viewport.new(4, 2)
    vp.set_content("a\nb\nc\nd")
    vp.goto_bottom()
    # preview.go reset pattern.
    vp.set_content("")
    vp.goto_top()
    out = vp.view()
    # All blank lines, each exactly width.
    for ln in out.split("\n"):
        assert ansi.printable_width(ln) == 4
        assert ansi.strip_ansi(ln).strip() == ""


# ===========================================================================
# spinner.Spinner
# ===========================================================================


def test_spinner_mini_dot_preset():
    assert spinner.MINI_DOT.frames[0] == "⠋"
    assert len(spinner.MINI_DOT.frames) == 10
    assert spinner.MiniDot is spinner.MINI_DOT


def test_spinner_new_with_spinner():
    s = spinner.new(spinner.with_spinner(spinner.MINI_DOT))
    assert s.style is spinner.MINI_DOT
    # Initial frame is the first glyph.
    assert s.view() == "⠋"


def test_spinner_advances_on_matching_tick():
    s = spinner.new(spinner.with_spinner(spinner.MINI_DOT))
    first = s.view()
    tick = spinner.TickMsg(id=s.id)
    s2, cmd = s.update(tick)
    assert s2.view() == spinner.MINI_DOT.frames[1]
    assert s2.view() != first
    # Update returns the next Tick Cmd so the animation perpetuates.
    assert callable(cmd)


def test_spinner_wraps_around_frames():
    s = spinner.new(spinner.with_spinner(spinner.MINI_DOT))
    n = len(spinner.MINI_DOT.frames)
    for _ in range(n):
        s, _ = s.update(spinner.TickMsg(id=s.id))
    # After a full cycle we are back to the first frame.
    assert s.view() == spinner.MINI_DOT.frames[0]


def test_spinner_ignores_foreign_tick():
    s = spinner.new(spinner.with_spinner(spinner.MINI_DOT))
    before = s.view()
    # A tick for a different spinner id is a no-op (frame unchanged, no Cmd).
    s2, cmd = s.update(spinner.TickMsg(id=s.id + 9999))
    assert s2.view() == before
    assert cmd is None


def test_spinner_ignores_non_tick():
    s = spinner.new(spinner.with_spinner(spinner.MINI_DOT))
    before = s.view()
    s2, cmd = s.update(tea.KeyMsg(type=tea.KeyType.ENTER, _str="enter"))
    assert s2.view() == before
    assert cmd is None


def test_spinner_tick_is_a_cmd_returning_tickmsg():
    # Tick is a Cmd value (bound method); calling it yields a TickMsg with this
    # spinner's id. Use a frameless style so the Cmd does not sleep.
    s = spinner.new(spinner.with_spinner(spinner.SpinnerStyle(frames=["x"], fps=0.0)))
    msg = s.tick()
    assert isinstance(msg, spinner.TickMsg)
    assert msg.id == s.id


def test_spinner_distinct_ids():
    a = spinner.new(spinner.with_spinner(spinner.MINI_DOT))
    b = spinner.new(spinner.with_spinner(spinner.MINI_DOT))
    assert a.id != b.id


# ===========================================================================
# textarea.Textarea
# ===========================================================================


def test_textarea_set_value_value_roundtrip():
    ti = textarea.new()
    ti.set_value("hello world")
    assert ti.value() == "hello world"


def test_textarea_multiline_roundtrip():
    ti = textarea.new()
    ti.set_value("line1\nline2\nline3")
    assert ti.value() == "line1\nline2\nline3"


def test_textarea_empty_value():
    ti = textarea.new()
    assert ti.value() == ""
    ti.set_value("")
    assert ti.value() == ""


def test_textarea_overlay_field_config():
    # Reproduce newTextarea() field assignments.
    ti = textarea.new()
    ti.show_line_numbers = False
    ti.prompt = ""
    ti.char_limit = 0
    ti.max_height = 0
    assert ti.show_line_numbers is False
    assert ti.prompt == ""
    assert ti.char_limit == 0
    assert ti.max_height == 0


def test_textarea_go_name_field_aliases():
    ti = textarea.new()
    ti.ShowLineNumbers = False
    ti.Prompt = ""
    ti.CharLimit = 0
    ti.MaxHeight = 0
    assert ti.show_line_numbers is False
    assert ti.prompt == ""


def test_textarea_focused_style_cursor_line_settable():
    import lipgloss
    ti = textarea.new()
    ti.focused_style.cursor_line = lipgloss.NewStyle()
    assert ti.focused_style.cursor_line is not None


def test_textarea_set_width_height():
    ti = textarea.new()
    ti.set_width(40)
    ti.set_height(6)
    # Width is honoured by view() (each rendered row padded to width).
    ti.show_line_numbers = False
    ti.prompt = ""
    ti.set_value("hi")
    out = ti.view()
    lines = out.split("\n")
    assert len(lines) == 6  # padded to height
    for ln in lines:
        assert ansi.printable_width(ln) == 40


def test_textarea_focus_returns_blink_cmd():
    ti = textarea.new()
    cmd = ti.focus()
    assert ti.focused() is True
    # textarea.Blink is returned; it is a callable Cmd.
    assert callable(cmd)


def test_textarea_blur():
    ti = textarea.new()
    ti.focus()
    ti.blur()
    assert ti.focused() is False


def test_textarea_blink_is_noop_cmd():
    assert textarea.blink() is None
    assert textarea.Blink is textarea.blink


def test_textarea_update_inserts_runes():
    ti = textarea.new()
    ti.focus()
    msg = tea.KeyMsg(type=tea.KeyType.RUNES, runes=["h", "i"], _str="hi")
    ti, _ = ti.update(msg)
    assert ti.value() == "hi"


def test_textarea_update_space_and_backspace():
    ti = textarea.new()
    ti.focus()
    ti.set_value("ab")
    ti, _ = ti.update(tea.KeyMsg(type=tea.KeyType.SPACE, _str=" "))
    assert ti.value() == "ab "
    ti, _ = ti.update(tea.KeyMsg(type=tea.KeyType.BACKSPACE, _str="backspace"))
    assert ti.value() == "ab"


def test_textarea_update_enter_splits_line():
    ti = textarea.new()
    ti.focus()
    ti.set_value("ab")
    ti, _ = ti.update(tea.KeyMsg(type=tea.KeyType.ENTER, _str="enter"))
    assert ti.value() == "ab\n"


def test_textarea_update_ignored_when_blurred():
    ti = textarea.new()
    # Not focused -> editing keys are no-ops.
    ti, _ = ti.update(tea.KeyMsg(type=tea.KeyType.RUNES, runes=["x"], _str="x"))
    assert ti.value() == ""


def test_textarea_update_returns_pair():
    ti = textarea.new()
    ti.focus()
    result = ti.update(tea.KeyMsg(type=tea.KeyType.RUNES, runes=["z"], _str="z"))
    assert isinstance(result, tuple) and len(result) == 2
    model, cmd = result
    assert model.value() == "z"
