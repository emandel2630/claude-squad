"""Pin down the *non-interactive* tea runtime semantics (foundation.md §1).

This deliberately exercises ONLY the pure parts -- no Program / raw-mode loop is
started:

* ``KeyMsg.string()`` produces the exact tokens the Go ``GlobalKeyStringsMap``
  and overlays compare against, for every key listed in §1.2 (case-sensitive);
* the input decoder builds those KeyMsgs from the raw escape sequences §1.2 lists
  (CSI arrows + shift-arrows, ESC[Z, CR/LF, 0x7f/0x08, 0x09, 0x1b, 0x20, 0x03,
  0x11, printable runes);
* ``batch`` / ``sequence`` / ``quit`` / ``window_size`` behave as plain callables
  with the right combinator edge cases;
* the message dataclasses carry the documented fields.
"""

import tea
from tea import KeyMsg, KeyType, MouseAction, MouseButton


# ===========================================================================
# KeyType enum (and the ESC == ESCAPE alias)
# ===========================================================================


def test_keytype_members_present():
    for name in (
        "RUNES", "ENTER", "ESC", "BACKSPACE", "SPACE", "TAB", "SHIFT_TAB",
        "UP", "DOWN", "LEFT", "RIGHT",
    ):
        assert hasattr(KeyType, name)


def test_keytype_esc_escape_alias():
    assert KeyType.ESCAPE is KeyType.ESC


# ===========================================================================
# KeyMsg.string() -- canonical tokens (§1.2), case-sensitive
# ===========================================================================


def test_keymsg_string_returns_precomputed():
    k = KeyMsg(type=KeyType.ENTER, _str="enter")
    assert k.string() == "enter"
    assert str(k) == "enter"


def test_keymsg_named_key_tokens():
    # Build each named key as the decoder/app would and check its canonical
    # string matches the GlobalKeyStringsMap tokens exactly.
    cases = {
        "up": KeyType.UP,
        "down": KeyType.DOWN,
        "left": KeyType.LEFT,
        "right": KeyType.RIGHT,
        "enter": KeyType.ENTER,
        "tab": KeyType.TAB,
        "esc": KeyType.ESC,
        "backspace": KeyType.BACKSPACE,
    }
    for token, kt in cases.items():
        assert KeyMsg(type=kt, _str=token).string() == token


def test_keymsg_space_token_is_single_space():
    k = KeyMsg(type=KeyType.SPACE, _str=" ")
    assert k.string() == " "


def test_keymsg_runes_token_is_literal_chars_case_sensitive():
    # KeyRunes string is the literal typed characters; case matters.
    assert KeyMsg(type=KeyType.RUNES, runes=["q"], _str="q").string() == "q"
    assert KeyMsg(type=KeyType.RUNES, runes=["N"], _str="N").string() == "N"
    assert KeyMsg(type=KeyType.RUNES, runes=["n"], _str="n").string() == "n"
    assert KeyMsg(type=KeyType.RUNES, runes=["J"], _str="J").string() == "J"
    assert KeyMsg(type=KeyType.RUNES, runes=["K"], _str="K").string() == "K"
    assert KeyMsg(type=KeyType.RUNES, runes=["y"], _str="y").string() == "y"
    # "N" and "n" are distinct.
    assert (
        KeyMsg(type=KeyType.RUNES, _str="N").string()
        != KeyMsg(type=KeyType.RUNES, _str="n").string()
    )


# ===========================================================================
# Decoder: raw sequences -> the §1.2 canonical strings
# ===========================================================================


def _decode_one(text: str) -> KeyMsg:
    """Decode ``text`` and assert it yielded exactly one message; return it."""
    msgs = tea.Decoder().feed(text)
    assert len(msgs) == 1, f"expected 1 msg, got {msgs!r}"
    return msgs[0]


def test_decode_csi_arrows():
    assert _decode_one("\x1b[A").string() == "up"
    assert _decode_one("\x1b[B").string() == "down"
    assert _decode_one("\x1b[C").string() == "right"
    assert _decode_one("\x1b[D").string() == "left"


def test_decode_shift_arrows():
    assert _decode_one("\x1b[1;2A").string() == "shift+up"
    assert _decode_one("\x1b[1;2B").string() == "shift+down"


def test_decode_shift_tab():
    m = _decode_one("\x1b[Z")
    assert m.type == KeyType.SHIFT_TAB
    assert m.string() == "shift+tab"


def test_decode_enter_cr_and_lf():
    assert _decode_one("\r").string() == "enter"
    assert _decode_one("\n").string() == "enter"
    assert _decode_one("\r").type == KeyType.ENTER


def test_decode_backspace_both_bytes():
    assert _decode_one("\x7f").string() == "backspace"
    assert _decode_one("\x08").string() == "backspace"
    assert _decode_one("\x7f").type == KeyType.BACKSPACE


def test_decode_tab():
    m = _decode_one("\t")
    assert m.type == KeyType.TAB
    assert m.string() == "tab"


def test_decode_lone_esc():
    m = _decode_one("\x1b")
    assert m.type == KeyType.ESC
    assert m.string() == "esc"


def test_decode_space():
    m = _decode_one(" ")
    assert m.type == KeyType.SPACE
    assert m.string() == " "


def test_decode_ctrl_c_and_ctrl_q():
    c = _decode_one("\x03")
    assert c.type == KeyType.CTRL_C
    assert c.string() == "ctrl+c"
    q = _decode_one("\x11")
    assert q.type == KeyType.CTRL_Q
    assert q.string() == "ctrl+q"


def test_decode_printable_runes():
    # A run of printables coalesces into one KeyRunes message.
    m = _decode_one("q")
    assert m.type == KeyType.RUNES
    assert m.string() == "q"
    # Case preserved.
    assert _decode_one("N").string() == "N"
    assert _decode_one("J").string() == "J"


def test_decode_partial_escape_buffered():
    # A CSI split across two feeds is held until complete (no premature msg).
    d = tea.Decoder()
    assert d.feed("\x1b[") == []
    msgs = d.feed("A")
    assert len(msgs) == 1
    assert msgs[0].string() == "up"


# ===========================================================================
# quit -- plain callable returning QuitMsg
# ===========================================================================


def test_quit_is_callable_returning_quitmsg():
    assert callable(tea.quit)
    msg = tea.quit()
    assert isinstance(msg, tea.QuitMsg)


# ===========================================================================
# window_size -- plain callable returning a Cmd that yields a WindowSizeMsg
# ===========================================================================


def test_window_size_returns_cmd_yielding_window_size_msg():
    cmd = tea.window_size()
    assert callable(cmd)
    msg = cmd()
    assert isinstance(msg, tea.WindowSizeMsg)
    assert isinstance(msg.width, int)
    assert isinstance(msg.height, int)


# ===========================================================================
# batch / sequence -- combinator edge cases (plain callables)
# ===========================================================================


def test_batch_drops_none_children():
    a = lambda: tea.QuitMsg()
    b = lambda: tea.QuitMsg()
    out = tea.batch(None, a, None, b)
    # Two valid children -> a BatchCmd carrying both.
    assert isinstance(out, tea.BatchCmd)
    assert out.cmds == [a, b]


def test_batch_zero_children_is_none():
    assert tea.batch() is None
    assert tea.batch(None, None) is None


def test_batch_single_child_unwrapped():
    a = lambda: None
    assert tea.batch(None, a) is a


def test_sequence_preserves_order():
    a = lambda: None
    b = lambda: None
    c = lambda: None
    out = tea.sequence(a, b, c)
    assert isinstance(out, tea.SequenceCmd)
    assert out.cmds == [a, b, c]


def test_sequence_zero_children_is_none():
    assert tea.sequence() is None
    assert tea.sequence(None) is None


def test_sequence_single_child_unwrapped():
    a = lambda: None
    assert tea.sequence(None, a) is a


def test_batch_cmd_is_callable_roundtrip():
    # If a BatchCmd is invoked like a plain Cmd it returns itself so a runtime
    # can still recognise and expand it.
    bc = tea.batch(lambda: None, lambda: None)
    assert bc() is bc


# ===========================================================================
# Message dataclasses -- documented fields
# ===========================================================================


def test_keymsg_fields():
    k = KeyMsg(type=KeyType.RUNES, runes=["a", "b"], _str="ab")
    assert k.type == KeyType.RUNES
    assert k.runes == ["a", "b"]
    assert k.string() == "ab"


def test_window_size_msg_fields():
    m = tea.WindowSizeMsg(width=120, height=40)
    assert m.width == 120
    assert m.height == 40


def test_mouse_msg_fields():
    m = tea.MouseMsg(action=MouseAction.PRESS, button=MouseButton.WHEEL_UP)
    assert m.action == MouseAction.PRESS
    assert m.button == MouseButton.WHEEL_UP


def test_mouse_enums():
    assert MouseAction.PRESS == 0
    assert MouseButton.WHEEL_UP == 4
    assert MouseButton.WHEEL_DOWN == 5


def test_quit_msg_is_dataclass():
    q1 = tea.QuitMsg()
    q2 = tea.QuitMsg()
    assert q1 == q2  # frozen dataclass equality


def test_decode_sgr_mouse_wheel():
    # SGR wheel-up: ESC[<64;X;YM -> MouseMsg press + wheel up (diff/preview
    # scroll is the only mouse consumer per spec).
    msgs = tea.Decoder().feed("\x1b[<64;10;5M")
    assert len(msgs) == 1
    m = msgs[0]
    assert isinstance(m, tea.MouseMsg)
    assert m.action == MouseAction.PRESS
    assert m.button == MouseButton.WHEEL_UP
    # Wheel-down is button code 65.
    m2 = tea.Decoder().feed("\x1b[<65;10;5M")[0]
    assert m2.button == MouseButton.WHEEL_DOWN
