"""Terminal input decoder: raw bytes -> :class:`KeyMsg` / :class:`MouseMsg`.

Faithful port of the bubbletea escape-sequence parser, restricted to the
sequences claude-squad actually depends on (§1.2 / §1.3).

The decoder is driven by feeding it decoded text (the runtime reads raw bytes
from the TTY, decodes them as UTF-8, and feeds the resulting string here).  It
buffers across reads so a partial escape sequence split between two ``os.read``
calls is handled correctly: :func:`Decoder.feed` returns the messages it could
fully parse and keeps any incomplete trailing escape sequence in its buffer for
the next call.

Recognised sequences:

* CSI arrows: ``ESC[A``/``B``/``C``/``D`` -> up/down/right/left.
* Shift arrows: ``ESC[1;2A``/``B``/``C``/``D`` -> shift+up/down/right/left.
* ``ESC[Z`` -> shift+tab.
* CR (``\\r``) / LF (``\\n``) -> Enter.
* ``0x7f`` / ``0x08`` -> Backspace.
* ``0x09`` -> Tab.
* ``0x1b`` (lone ESC) -> Esc.
* ``0x20`` -> Space.
* ``0x03`` -> ctrl+c.
* ``0x11`` -> ctrl+q.
* All other printable runes -> KeyRunes (literal characters).
* SGR mouse: ``ESC[<b;x;yM`` (press/motion) / ``ESC[<b;x;ym`` (release).
"""

from __future__ import annotations

from typing import List, Optional, Tuple

from .messages import (
    KeyMsg,
    KeyType,
    MouseAction,
    MouseButton,
    MouseMsg,
    Msg,
)

__all__ = ["Decoder", "decode_bytes"]


ESC = "\x1b"


# ---------------------------------------------------------------------------
# Canonical single-key constructors
# ---------------------------------------------------------------------------


def _key(t: KeyType, s: str) -> KeyMsg:
    return KeyMsg(type=t, runes=[], _str=s)


def _runes_key(runes: List[str]) -> KeyMsg:
    """A KeyRunes message whose canonical string is the literal characters."""
    return KeyMsg(type=KeyType.RUNES, runes=list(runes), _str="".join(runes))


# Control byte -> KeyMsg mapping for the single-byte cases.
_CTRL_MAP = {
    "\r": (KeyType.ENTER, "enter"),
    "\n": (KeyType.ENTER, "enter"),
    "\x7f": (KeyType.BACKSPACE, "backspace"),
    "\x08": (KeyType.BACKSPACE, "backspace"),
    "\t": (KeyType.TAB, "tab"),
    " ": (KeyType.SPACE, " "),
    "\x03": (KeyType.CTRL_C, "ctrl+c"),
    "\x11": (KeyType.CTRL_Q, "ctrl+q"),
}

# Final byte of a CSI arrow sequence -> (KeyType, canonical string).
_ARROW_MAP = {
    "A": (KeyType.UP, "up"),
    "B": (KeyType.DOWN, "down"),
    "C": (KeyType.RIGHT, "right"),
    "D": (KeyType.LEFT, "left"),
}

# Final byte of a shift-modified CSI arrow (ESC[1;2X) -> (KeyType, string).
_SHIFT_ARROW_MAP = {
    "A": (KeyType.SHIFT_UP, "shift+up"),
    "B": (KeyType.SHIFT_DOWN, "shift+down"),
    "C": (KeyType.SHIFT_RIGHT, "shift+right"),
    "D": (KeyType.SHIFT_LEFT, "shift+left"),
}


class Decoder:
    """Incremental terminal-input decoder.

    Feed it decoded text via :meth:`feed`; it returns the list of fully-parsed
    messages and retains any incomplete trailing escape sequence for the next
    call.
    """

    __slots__ = ("_buf",)

    def __init__(self) -> None:
        self._buf: str = ""

    def feed(self, text: str) -> List[Msg]:
        """Consume ``text``, returning all messages that could be fully parsed.

        An incomplete trailing escape sequence is buffered and parsed on the
        next call.
        """
        self._buf += text
        out: List[Msg] = []
        i = 0
        n = len(self._buf)

        while i < n:
            ch = self._buf[i]

            if ch == ESC:
                consumed, msg, incomplete = self._parse_escape(self._buf, i)
                if incomplete:
                    # Not enough bytes yet; keep the rest for next feed().
                    break
                if msg is not None:
                    out.append(msg)
                i += consumed
                continue

            # Single-byte control / space keys.
            mapped = _CTRL_MAP.get(ch)
            if mapped is not None:
                out.append(_key(mapped[0], mapped[1]))
                i += 1
                continue

            # Other C0 control bytes (besides the ones handled above) are
            # ignored -- bubbletea does not surface them to claude-squad.
            if ord(ch) < 0x20:
                i += 1
                continue

            # Printable rune. Coalesce a run of consecutive printables into a
            # single KeyRunes message (mirrors bubbletea batching pasted text /
            # multi-byte input into one KeyMsg with multiple runes).
            j = i
            runes: List[str] = []
            while j < n:
                cj = self._buf[j]
                if cj == ESC or ord(cj) < 0x20 or cj == "\x7f":
                    break
                runes.append(cj)
                j += 1
            out.append(_runes_key(runes))
            i = j

        self._buf = self._buf[i:]
        return out

    # -- escape sequence parsing ------------------------------------------

    def _parse_escape(
        self, s: str, start: int
    ) -> Tuple[int, Optional[Msg], bool]:
        """Parse an escape sequence beginning at ``s[start]`` (which is ESC).

        Returns ``(consumed, msg, incomplete)``:

        * ``incomplete=True`` means there aren't enough bytes yet to decide;
          the caller should stop and wait for more input.  ``consumed`` / ``msg``
          are then ignored.
        * Otherwise ``consumed`` is the number of characters to advance past and
          ``msg`` is the decoded message (or ``None`` for sequences we ignore).
        """
        n = len(s)
        # Only ESC so far -> could be a lone Esc key, or the start of a longer
        # sequence. We treat a trailing lone ESC at the very end of the buffer
        # as "incomplete" only if more might follow; but since reads are line/
        # chunk based and a real key press arrives atomically, a lone ESC with
        # nothing after it is the Escape key.
        if start + 1 >= n:
            # Lone ESC at end of buffer -> Escape key.
            return 1, _key(KeyType.ESC, "esc"), False

        nxt = s[start + 1]

        if nxt == "[":
            return self._parse_csi(s, start)

        if nxt == "O":
            # SS3 sequences (ESC O A/B/C/D) -- some terminals send arrows this
            # way in application keypad mode.
            if start + 2 >= n:
                return 0, None, True
            final = s[start + 2]
            arrow = _ARROW_MAP.get(final)
            if arrow is not None:
                return 3, _key(arrow[0], arrow[1]), False
            # Unknown SS3 -> swallow ESC O <final>.
            return 3, None, False

        # ESC followed by a non-CSI char: treat the ESC as a standalone Escape
        # key and let the following char be processed normally on the next loop
        # iteration. This matches bubbletea surfacing a bare Esc.
        return 1, _key(KeyType.ESC, "esc"), False

    def _parse_csi(self, s: str, start: int) -> Tuple[int, Optional[Msg], bool]:
        """Parse a CSI sequence ``ESC[ ...`` beginning at ``s[start]``."""
        n = len(s)
        # s[start] == ESC, s[start+1] == '['
        if start + 2 >= n:
            return 0, None, True

        third = s[start + 2]

        # ESC[Z  -> shift+tab
        if third == "Z":
            return 3, _key(KeyType.SHIFT_TAB, "shift+tab"), False

        # Plain CSI arrows: ESC[A/B/C/D
        arrow = _ARROW_MAP.get(third)
        if arrow is not None:
            return 3, _key(arrow[0], arrow[1]), False

        # SGR mouse: ESC[< ... M/m
        if third == "<":
            return self._parse_sgr_mouse(s, start)

        # Parameterised CSI: ESC[ <params> <final>.  Collect params (digits and
        # ';') up to a final letter byte.  Used for shift-arrows ESC[1;2A etc.
        j = start + 2
        params: List[str] = []
        while j < n:
            cj = s[j]
            if cj.isdigit() or cj == ";":
                params.append(cj)
                j += 1
                continue
            break
        if j >= n:
            # Final byte not yet received.
            return 0, None, True

        final = s[j]
        consumed = (j - start) + 1
        param_str = "".join(params)

        # Shift-modified arrows: ESC[1;2A/B/C/D  (modifier 2 == shift).
        if final in _SHIFT_ARROW_MAP:
            parts = param_str.split(";")
            modifier = parts[1] if len(parts) >= 2 else ""
            if modifier == "2":
                kt, ks = _SHIFT_ARROW_MAP[final]
                return consumed, _key(kt, ks), False
            # Other modifiers fall back to the plain arrow.
            kt, ks = _ARROW_MAP[final]
            return consumed, _key(kt, ks), False

        # Any other terminated CSI sequence we don't model -> swallow it.
        return consumed, None, False

    def _parse_sgr_mouse(
        self, s: str, start: int
    ) -> Tuple[int, Optional[Msg], bool]:
        """Parse an SGR mouse sequence ``ESC[< b;x;y M`` (or trailing ``m``).

        Returns a :class:`MouseMsg`.  ``M`` is press/motion, ``m`` is release.
        The button field's low bits select the button; bit 0x40 marks a wheel
        event (0x40 -> wheel up, 0x41 -> wheel down).
        """
        n = len(s)
        j = start + 3  # past ESC [ <
        params: List[str] = []
        while j < n:
            cj = s[j]
            if cj.isdigit() or cj == ";":
                params.append(cj)
                j += 1
                continue
            break
        if j >= n:
            return 0, None, True  # final M/m not received yet

        final = s[j]
        consumed = (j - start) + 1
        if final not in ("M", "m"):
            # Malformed; swallow what we have.
            return consumed, None, False

        parts = "".join(params).split(";")
        try:
            b = int(parts[0]) if parts and parts[0] != "" else 0
        except ValueError:
            b = 0

        action = MouseAction.PRESS if final == "M" else MouseAction.RELEASE
        button = MouseButton.NONE

        if b & 0x40:
            # Wheel events.
            if b & 0x01:
                button = MouseButton.WHEEL_DOWN
            else:
                button = MouseButton.WHEEL_UP
            # Wheel events are reported as press in the SGR protocol.
            action = MouseAction.PRESS
        else:
            if b & 0x20:
                # Motion (drag) flag.
                action = MouseAction.MOTION
            low = b & 0x03
            if low == 0:
                button = MouseButton.LEFT
            elif low == 1:
                button = MouseButton.MIDDLE
            elif low == 2:
                button = MouseButton.RIGHT
            else:
                button = MouseButton.NONE

        return consumed, MouseMsg(action=action, button=button), False


def decode_bytes(data: bytes) -> List[Msg]:
    """One-shot convenience decoder for a complete chunk of input bytes.

    Decodes ``data`` as UTF-8 (replacing undecodable bytes) and runs it through
    a fresh :class:`Decoder`.  Any trailing incomplete escape sequence is
    dropped (use :class:`Decoder` directly for streaming).
    """
    text = data.decode("utf-8", errors="replace")
    return Decoder().feed(text)
