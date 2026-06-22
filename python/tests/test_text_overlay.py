"""Tests for ``claude_squad.ui.overlay.text_overlay`` (port of ``textOverlay.go``).

No ``textOverlay_test.go`` exists upstream, so these are authored fresh against
the behaviour the spec pins down (constructor defaults, dismiss-on-any-key,
``OnDismiss`` callback semantics, and the rounded-border render with colour
``62`` and ``Padding(1, 2)`` from ``contracts.md`` §i).

Per the porting ground rules, byte-identical SGR with Go is *not* the goal --
appearance parity is.  The render tests therefore assert observable properties:
ANSI-stripped visible content, ``ansi.printable_width`` per line, line counts,
and the presence of the rounded box-drawing glyphs.
"""

import ansi
import tea
from claude_squad.ui.overlay.text_overlay import NewTextOverlay, TextOverlay


def _stripped_lines(out: str) -> list[str]:
    return [ansi.strip_ansi(line) for line in out.split("\n")]


def _key(s: str = "q") -> "tea.KeyMsg":
    """A minimal printable-rune KeyMsg; HandleKeyPress ignores it anyway."""
    return tea.KeyMsg(type=tea.KeyType.RUNES, runes=[s], _str=s)


# ---------------------------------------------------------------------------
# NewTextOverlay / constructor defaults
# ---------------------------------------------------------------------------

def test_constructor_defaults():
    t = NewTextOverlay("hello")
    assert isinstance(t, TextOverlay)
    assert t.Dismissed is False
    assert t.OnDismiss is None
    assert t._content == "hello"
    assert t._width == 0


def test_constructor_allows_empty_content():
    t = NewTextOverlay("")
    assert t._content == ""
    assert t.Dismissed is False


# ---------------------------------------------------------------------------
# HandleKeyPress
# ---------------------------------------------------------------------------

def test_handle_key_press_sets_dismissed_and_returns_true():
    t = NewTextOverlay("body")
    assert t.HandleKeyPress(_key("a")) is True
    assert t.Dismissed is True


def test_handle_key_press_invokes_on_dismiss_when_set():
    calls: list[int] = []
    t = NewTextOverlay("body")
    t.OnDismiss = lambda: calls.append(1)
    assert t.HandleKeyPress(_key()) is True
    assert calls == [1]
    assert t.Dismissed is True


def test_handle_key_press_no_panic_when_on_dismiss_nil():
    t = NewTextOverlay("body")
    # No OnDismiss set -> must not raise.
    assert t.HandleKeyPress(_key()) is True


def test_handle_key_press_not_idempotent():
    """Each call re-invokes OnDismiss (matches Go: not idempotent by design)."""
    calls: list[int] = []
    t = NewTextOverlay("body")
    t.OnDismiss = lambda: calls.append(1)
    t.HandleKeyPress(_key())
    t.HandleKeyPress(_key())
    t.HandleKeyPress(_key())
    assert calls == [1, 1, 1]


def test_handle_key_press_ignores_key_identity():
    """Any key closes the overlay -- the msg is ignored entirely."""
    for s in ("q", "enter", "esc", " ", "Z"):
        t = NewTextOverlay("body")
        assert t.HandleKeyPress(_key(s)) is True
        assert t.Dismissed is True


# ---------------------------------------------------------------------------
# SetWidth
# ---------------------------------------------------------------------------

def test_set_width_updates_field():
    t = NewTextOverlay("x")
    t.SetWidth(40)
    assert t._width == 40
    # Last value wins.
    t.SetWidth(12)
    assert t._width == 12


def test_set_width_accepts_zero_and_negative():
    t = NewTextOverlay("x")
    t.SetWidth(0)
    assert t._width == 0
    t.SetWidth(-5)
    assert t._width == -5


# ---------------------------------------------------------------------------
# Render
# ---------------------------------------------------------------------------

def test_render_contains_content_text():
    t = NewTextOverlay("hello world")
    t.SetWidth(20)
    out = t.Render()
    visible = "\n".join(_stripped_lines(out))
    assert "hello world" in visible


def test_render_has_rounded_border_glyphs():
    """contracts.md §i: rounded chars ``╭ ╮ ╰ ╯ ─ │``."""
    t = NewTextOverlay("content")
    t.SetWidth(20)
    out = t.Render()
    for glyph in ("╭", "╮", "╰", "╯", "─", "│"):
        assert glyph in out


def test_render_uses_border_color_62():
    """Border foreground is ANSI palette index 62 (lipgloss.Color("62"))."""
    t = NewTextOverlay("content")
    t.SetWidth(20)
    out = t.Render()
    # Rich renders a 256-palette index as an SGR 38;5;N sequence.
    assert "38;5;62" in out


def test_render_layout_geometry():
    """Width(20) + Padding(1, 2) + rounded border on all sides.

    The rounded border adds 1 column/row per side; ``Width`` constrains the
    *content+padding* box, so every rendered line is the same printable width,
    and there are content rows plus 2 padding rows plus 2 border rows.
    """
    t = NewTextOverlay("hello")
    t.SetWidth(20)
    out = t.Render()
    lines = out.split("\n")
    widths = [ansi.printable_width(ln) for ln in lines]
    # All lines share one constant width (lipgloss pads to the box width).
    assert len(set(widths)) == 1
    # Content "hello" (1 line) + 2 vertical-padding lines + 2 border lines = 5.
    assert len(lines) == 5
    stripped = _stripped_lines(out)
    # Top and bottom are pure border rows.
    assert stripped[0].startswith("╭") and stripped[0].endswith("╮")
    assert stripped[-1].startswith("╰") and stripped[-1].endswith("╯")
    # The content row carries the text, with horizontal padding of 2 spaces.
    content_row = next(ln for ln in stripped if "hello" in ln)
    assert content_row.startswith("│  hello")


def test_render_respects_set_width():
    """A wider SetWidth produces wider rendered lines."""
    narrow = NewTextOverlay("hi")
    narrow.SetWidth(10)
    wide = NewTextOverlay("hi")
    wide.SetWidth(40)
    w_narrow = ansi.printable_width(narrow.Render().split("\n")[0])
    w_wide = ansi.printable_width(wide.Render().split("\n")[0])
    assert w_wide > w_narrow


def test_render_ignores_opts():
    """The variadic opts are vestigial; passing them changes nothing."""
    t = NewTextOverlay("body")
    t.SetWidth(20)
    without = t.Render()
    with_opts = t.Render(lambda ws: None, lambda ws: None)
    assert without == with_opts


def test_render_multiline_content():
    t = NewTextOverlay("line one\nline two")
    t.SetWidth(24)
    out = t.Render()
    visible = "\n".join(_stripped_lines(out))
    assert "line one" in visible
    assert "line two" in visible
