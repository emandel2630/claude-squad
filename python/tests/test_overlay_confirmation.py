"""Tests for ``claude_squad.ui.overlay.confirmation`` (ConfirmationOverlay).

No ``confirmationOverlay_test.go`` exists upstream, so these are authored fresh.
The render-dimension expectations below were captured from the Go reference
implementation (``ui/overlay/confirmationOverlay.go``) via an oracle harness:

    source .../goenv.sh && cd claude-squad
    go test ./ui/overlay/ -run TestConfOracle -v

For the default overlay (message ``"[!] Kill session 'test'?"``) the Go
``Render()`` produces a 7-line rounded box, every line ``lipgloss.Width == 52``
(content width 50 + the two border columns), with the exact stripped lines:

    ╭──────────────────────────────────────────────────╮
    │                                                  │
    │  [!] Kill session 'test'?                        │
    │                                                  │
    │  Press y to confirm, n or esc to cancel          │
    │                                                  │
    ╰──────────────────────────────────────────────────╯

Per the porting ground rules, byte-identical SGR with Go is *not* the goal --
appearance parity is.  These tests therefore assert observable properties:
ANSI-stripped visible content, ``ansi.printable_width`` per line, line counts,
the bold instruction line, plus the (pure-Python) state-machine behaviour of
``handle_key_press`` (return value, ``Dismissed`` flag, callback ordering).
"""

import ansi
import tea

from claude_squad.ui.overlay.confirmation import (
    ConfirmationOverlay,
    NewConfirmationOverlay,
)


def _runes_key(s: str) -> tea.KeyMsg:
    return tea.KeyMsg(type=tea.KeyType.RUNES, runes=list(s), _str=s)


def _esc_key() -> tea.KeyMsg:
    return tea.KeyMsg(type=tea.KeyType.ESC, _str="esc")


def _stripped_lines(out: str) -> list[str]:
    return [ansi.strip_ansi(line) for line in out.split("\n")]


def _widths(out: str) -> list[int]:
    return [ansi.printable_width(line) for line in out.split("\n")]


# ---------------------------------------------------------------------------
# construction / defaults
# ---------------------------------------------------------------------------


def test_constructor_defaults():
    c = NewConfirmationOverlay("Test confirmation")
    assert c.Dismissed is False
    assert c._message == "Test confirmation"
    assert c._width == 50
    assert c.OnConfirm is None
    assert c.OnCancel is None
    assert c.ConfirmKey == "y"
    assert c.CancelKey == "n"
    assert str(c._border_color) == "#de613e"


def test_constructor_allows_empty_message():
    c = NewConfirmationOverlay("")
    assert c._message == ""
    assert c.Dismissed is False


def test_class_init_matches_factory():
    c = ConfirmationOverlay("hi")
    assert c.ConfirmKey == "y"
    assert c.CancelKey == "n"
    assert c._width == 50


# ---------------------------------------------------------------------------
# handle_key_press -- state machine + callbacks
# ---------------------------------------------------------------------------


def test_confirm_key_dismisses_and_returns_true():
    c = NewConfirmationOverlay("m")
    assert c.handle_key_press(_runes_key("y")) is True
    assert c.Dismissed is True


def test_cancel_key_dismisses_and_returns_true():
    c = NewConfirmationOverlay("m")
    assert c.handle_key_press(_runes_key("n")) is True
    assert c.Dismissed is True


def test_esc_always_cancels():
    c = NewConfirmationOverlay("m")
    assert c.handle_key_press(_esc_key()) is True
    assert c.Dismissed is True


def test_other_keys_ignored():
    c = NewConfirmationOverlay("m")
    assert c.handle_key_press(_runes_key("z")) is False
    assert c.Dismissed is False


def test_key_matching_is_case_sensitive():
    c = NewConfirmationOverlay("m")
    # Uppercase "Y" must NOT match the default lowercase confirm key.
    assert c.handle_key_press(_runes_key("Y")) is False
    assert c.Dismissed is False


def test_on_confirm_invoked_on_confirm():
    c = NewConfirmationOverlay("m")
    calls: list[str] = []
    c.OnConfirm = lambda: calls.append("confirm")
    c.OnCancel = lambda: calls.append("cancel")
    c.handle_key_press(_runes_key("y"))
    assert calls == ["confirm"]


def test_on_cancel_invoked_on_cancel_key():
    c = NewConfirmationOverlay("m")
    calls: list[str] = []
    c.OnConfirm = lambda: calls.append("confirm")
    c.OnCancel = lambda: calls.append("cancel")
    c.handle_key_press(_runes_key("n"))
    assert calls == ["cancel"]


def test_on_cancel_invoked_on_esc():
    c = NewConfirmationOverlay("m")
    calls: list[str] = []
    c.OnCancel = lambda: calls.append("cancel")
    c.handle_key_press(_esc_key())
    assert calls == ["cancel"]


def test_nil_callbacks_still_dismiss():
    # Both callbacks None: still returns True and sets Dismissed.
    c = NewConfirmationOverlay("m")
    assert c.handle_key_press(_runes_key("y")) is True
    assert c.Dismissed is True
    c2 = NewConfirmationOverlay("m")
    assert c2.handle_key_press(_runes_key("n")) is True
    assert c2.Dismissed is True


def test_dismissed_set_before_callback_fires():
    # Contract: Dismissed must already be True when the callback runs.
    c = NewConfirmationOverlay("m")
    observed: list[bool] = []
    c.OnConfirm = lambda: observed.append(c.Dismissed)
    c.handle_key_press(_runes_key("y"))
    assert observed == [True]

    c2 = NewConfirmationOverlay("m")
    observed2: list[bool] = []
    c2.OnCancel = lambda: observed2.append(c2.Dismissed)
    c2.handle_key_press(_esc_key())
    assert observed2 == [True]


def test_custom_keys_via_setters():
    c = NewConfirmationOverlay("m")
    c.set_confirm_key("a")
    c.set_cancel_key("b")
    assert c.ConfirmKey == "a"
    assert c.CancelKey == "b"
    # Old defaults no longer confirm/cancel.
    assert c.handle_key_press(_runes_key("y")) is False
    assert c.Dismissed is False
    # New confirm key works.
    assert c.handle_key_press(_runes_key("a")) is True
    assert c.Dismissed is True
    # esc still cancels regardless of custom cancel key.
    c2 = NewConfirmationOverlay("m")
    c2.set_cancel_key("b")
    assert c2.handle_key_press(_esc_key()) is True


# ---------------------------------------------------------------------------
# render -- appearance parity with the Go oracle
# ---------------------------------------------------------------------------

# Captured from the Go reference (see module docstring).
EXPECTED_STRIPPED = [
    "╭──────────────────────────────────────────────────╮",
    "│                                                  │",
    "│  [!] Kill session 'test'?                        │",
    "│                                                  │",
    "│  Press y to confirm, n or esc to cancel          │",
    "│                                                  │",
    "╰──────────────────────────────────────────────────╯",
]


def test_render_dimensions_match_oracle():
    c = NewConfirmationOverlay("[!] Kill session 'test'?")
    out = c.render()
    lines = out.split("\n")
    # 7 lines: top border, padding, message, blank, instructions, padding,
    # bottom border.
    assert len(lines) == 7
    # Every line is width 50 (content) + 2 border columns == 52.
    assert _widths(out) == [52] * 7


def test_render_stripped_content_matches_oracle():
    c = NewConfirmationOverlay("[!] Kill session 'test'?")
    assert _stripped_lines(c.render()) == EXPECTED_STRIPPED


def test_render_rounded_border_glyphs():
    c = NewConfirmationOverlay("m")
    stripped = _stripped_lines(c.render())
    assert stripped[0].startswith("╭") and stripped[0].endswith("╮")
    assert stripped[-1].startswith("╰") and stripped[-1].endswith("╯")
    for mid in stripped[1:-1]:
        assert mid.startswith("│") and mid.endswith("│")


def test_render_instruction_line_present():
    c = NewConfirmationOverlay("Proceed?")
    stripped = _stripped_lines(c.render())
    joined = "\n".join(stripped)
    assert "Proceed?" in joined
    assert "Press y to confirm, n or esc to cancel" in joined


def test_render_uses_custom_keys():
    c = NewConfirmationOverlay("Proceed?")
    c.set_confirm_key("a")
    c.set_cancel_key("b")
    joined = "\n".join(_stripped_lines(c.render()))
    assert "Press a to confirm, b or esc to cancel" in joined


def test_render_keys_are_bold():
    # The confirm/cancel/esc tokens are rendered bold (SGR 1) in the raw output.
    c = NewConfirmationOverlay("Proceed?")
    raw = c.render()
    # Bold SGR introducer appears for the three bold-rendered key segments.
    assert "\x1b[1m" in raw


def test_render_respects_custom_width():
    c = NewConfirmationOverlay("m")
    c.set_width(30)
    out = c.render()
    # content width 30 + 2 border columns.
    assert _widths(out) == [32] * len(out.split("\n"))


def test_render_is_pure():
    c = NewConfirmationOverlay("m")
    before = c.Dismissed
    c.render()
    c.render()
    assert c.Dismissed == before is False


def test_render_ignores_whitespace_options():
    # opts are accepted (interface parity) but unused; passing some changes
    # nothing observable.
    c = NewConfirmationOverlay("[!] Kill session 'test'?")
    out_no_opts = c.render()

    def _noop(_ws):  # a WhitespaceOption-shaped callable
        return None

    out_with_opts = c.render(_noop, _noop)
    assert _stripped_lines(out_no_opts) == _stripped_lines(out_with_opts)
