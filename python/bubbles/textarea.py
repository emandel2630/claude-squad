"""``bubbles.textarea`` -- a multi-line text input.

Faithful, minimal port of the subset of
``github.com/charmbracelet/bubbles/textarea`` used by claude-squad's prompt
overlay (ui/overlay/textInput.go ``newTextarea``).

Call-site surface (the entire API needed)::

    ti := textarea.New()
    ti.SetValue(initialValue)
    ti.Focus()
    ti.ShowLineNumbers = false
    ti.Prompt = ""
    ti.FocusedStyle.CursorLine = lipgloss.NewStyle()
    ti.CharLimit = 0          # 0 = unlimited
    ti.MaxHeight = 0          # 0 = unlimited
    ti.SetWidth(w)
    ti.SetHeight(h)
    s := ti.View()
    ti, _ = ti.Update(msg)    # key / rune / space / backspace / enter
    v := ti.Value()
    ti.Blur()

    textarea.Blink            # module-level Cmd (cursor blink; no-op for v1)

Behaviour:

* A multi-line buffer with a cursor (row, col).  ``set_value`` / ``value``
  round-trip the text.  Editing happens in :meth:`update` from key messages:
  printable runes / space insert at the cursor, backspace deletes the rune
  before the cursor (joining lines at column 0), enter splits the line, and the
  arrow keys move the cursor.
* ``char_limit`` (0 = unlimited) caps the total number of runes; inserts past
  the limit are dropped.  ``max_height`` (0 = unlimited) caps the number of
  logical lines (enter past the limit is ignored).
* ``view`` renders the buffer **soft-wrapped** to ``width`` (ANSI/wide-char
  aware), padded to ``height`` rows, with each row prefixed by ``prompt`` and
  (optionally) a right-aligned line number.  The cursor cell is highlighted via
  reverse-video when focused.  Blink is a no-op (a steady cursor) for v1.

Field names mirror the Go attribute names the call sites use
(``ShowLineNumbers`` -> ``show_line_numbers``, ``Prompt`` -> ``prompt``,
``CharLimit`` -> ``char_limit``, ``MaxHeight`` -> ``max_height``,
``FocusedStyle.CursorLine`` -> ``focused_style.cursor_line``).  Go-name
attribute aliases are provided so either spelling works.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import ansi
import lipgloss
import tea

__all__ = [
    "Textarea",
    "TextareaStyles",
    "new",
    "New",
    "blink",
    "Blink",
]


# ---------------------------------------------------------------------------
# Styles container
# ---------------------------------------------------------------------------


@dataclass
class TextareaStyles:
    """Style bundle for the textarea (mirrors ``textarea.Style``).

    The full bubbles type carries many fields; claude-squad only ever assigns
    ``FocusedStyle.CursorLine``, so that is the only one modelled.  It defaults
    to a bare :class:`lipgloss.Style` (the call site sets it to
    ``lipgloss.NewStyle()`` anyway).
    """

    cursor_line: "lipgloss.Style" = field(default_factory=lipgloss.Style)

    # Go-name alias (``FocusedStyle.CursorLine``).
    @property
    def CursorLine(self) -> "lipgloss.Style":  # noqa: N802 - Go-name alias
        return self.cursor_line

    @CursorLine.setter
    def CursorLine(self, value: "lipgloss.Style") -> None:  # noqa: N802
        self.cursor_line = value


# ---------------------------------------------------------------------------
# The cursor highlight (reverse video).  bubbles draws the cursor cell with a
# reversed SGR; we reproduce that with the standard reverse-video pair so the
# rendered cursor is visible without depending on a particular palette.
# ---------------------------------------------------------------------------
_CURSOR_ON = "\x1b[7m"
_CURSOR_OFF = "\x1b[27m"


class Textarea:
    """A multi-line text input model (mirrors ``textarea.Model``)."""

    __slots__ = (
        "show_line_numbers",
        "prompt",
        "char_limit",
        "max_height",
        "focused_style",
        "_lines",
        "_row",
        "_col",
        "_width",
        "_height",
        "_focused",
    )

    def __init__(self) -> None:
        # Public mutable fields (assigned directly by ``newTextarea``).
        self.show_line_numbers: bool = True
        self.prompt: str = "> "
        self.char_limit: int = 0  # 0 == unlimited
        self.max_height: int = 0  # 0 == unlimited
        self.focused_style: TextareaStyles = TextareaStyles()

        # Internal buffer state: a list of logical lines + a cursor (row, col).
        self._lines: List[str] = [""]
        self._row: int = 0
        self._col: int = 0
        self._width: int = 0
        self._height: int = 0
        self._focused: bool = False

    # -- value round-trip ------------------------------------------------
    def set_value(self, s: str) -> None:
        """Replace the buffer contents (mirrors ``SetValue``).

        Splits on ``\\n`` and places the cursor at the end of the text.  An
        empty string yields a single empty line.  Honours ``char_limit`` by
        truncating overflowing input.
        """
        if self.char_limit and self.char_limit > 0:
            # Count runes excluding newlines toward the limit (bubbles counts
            # the value's rune length).  Truncate the whole string if needed.
            if _rune_len(s) > self.char_limit:
                s = _truncate_runes(s, self.char_limit)
        self._lines = s.split("\n") if s != "" else [""]
        self._row = len(self._lines) - 1
        self._col = len(self._lines[self._row])

    def value(self) -> str:
        """Return the full buffer text (mirrors ``Value``)."""
        return "\n".join(self._lines)

    # -- focus -----------------------------------------------------------
    def focus(self) -> Optional["tea.Cmd"]:
        """Focus the textarea, returning the blink Cmd (mirrors ``Focus``).

        bubbles returns ``Blink`` from ``Focus``; we return the module-level
        :data:`blink` Cmd for parity (it is a no-op that emits nothing).
        """
        self._focused = True
        return blink

    def blur(self) -> None:
        """Remove focus (mirrors ``Blur``)."""
        self._focused = False

    def focused(self) -> bool:
        """Return whether the textarea is focused (mirrors ``Focused``)."""
        return self._focused

    # -- sizing ----------------------------------------------------------
    def set_width(self, w: int) -> None:
        """Set the render width in columns (mirrors ``SetWidth``)."""
        self._width = max(0, int(w))

    def set_height(self, h: int) -> None:
        """Set the render height in rows (mirrors ``SetHeight``)."""
        self._height = max(0, int(h))

    # -- editing primitives ----------------------------------------------
    def _total_runes(self) -> int:
        """Total rune count across all lines (newlines not counted)."""
        return sum(len(ln) for ln in self._lines)

    def _at_char_limit(self) -> bool:
        return bool(self.char_limit and self.char_limit > 0 and self._total_runes() >= self.char_limit)

    def _insert_runes(self, runes: str) -> None:
        """Insert ``runes`` at the cursor, respecting ``char_limit``."""
        for ch in runes:
            if ch == "\n":
                self._split_line()
                continue
            if self._at_char_limit():
                return
            line = self._lines[self._row]
            self._lines[self._row] = line[: self._col] + ch + line[self._col :]
            self._col += 1

    def _split_line(self) -> None:
        """Handle Enter: split the current line at the cursor.

        Respects ``max_height`` (a new logical line past the limit is ignored).
        """
        if self.max_height and self.max_height > 0 and len(self._lines) >= self.max_height:
            return
        line = self._lines[self._row]
        before, after = line[: self._col], line[self._col :]
        self._lines[self._row] = before
        self._lines.insert(self._row + 1, after)
        self._row += 1
        self._col = 0

    def _backspace(self) -> None:
        """Delete the rune before the cursor (joining lines at column 0)."""
        if self._col > 0:
            line = self._lines[self._row]
            self._lines[self._row] = line[: self._col - 1] + line[self._col :]
            self._col -= 1
        elif self._row > 0:
            prev = self._lines[self._row - 1]
            self._col = len(prev)
            self._lines[self._row - 1] = prev + self._lines[self._row]
            del self._lines[self._row]
            self._row -= 1

    def _move_left(self) -> None:
        if self._col > 0:
            self._col -= 1
        elif self._row > 0:
            self._row -= 1
            self._col = len(self._lines[self._row])

    def _move_right(self) -> None:
        if self._col < len(self._lines[self._row]):
            self._col += 1
        elif self._row < len(self._lines) - 1:
            self._row += 1
            self._col = 0

    def _move_up(self) -> None:
        if self._row > 0:
            self._row -= 1
            self._col = min(self._col, len(self._lines[self._row]))

    def _move_down(self) -> None:
        if self._row < len(self._lines) - 1:
            self._row += 1
            self._col = min(self._col, len(self._lines[self._row]))

    # -- update ----------------------------------------------------------
    def update(self, msg) -> Tuple["Textarea", Optional["tea.Cmd"]]:
        """Apply a key message, editing the buffer (mirrors ``Update``).

        Handles the keys the overlay forwards: printable runes, space,
        backspace, enter, and the arrow keys.  Returns ``(self, cmd)``; the
        overlay discards the Cmd (``t.textarea, _ = t.textarea.Update(msg)``).
        Editing only happens while focused, matching bubbles.
        """
        if not isinstance(msg, tea.KeyMsg):
            return self, None
        if not self._focused:
            return self, None

        kt = msg.type
        if kt == tea.KeyType.ENTER:
            self._split_line()
        elif kt == tea.KeyType.BACKSPACE:
            self._backspace()
        elif kt == tea.KeyType.SPACE:
            self._insert_runes(" ")
        elif kt == tea.KeyType.LEFT:
            self._move_left()
        elif kt == tea.KeyType.RIGHT:
            self._move_right()
        elif kt == tea.KeyType.UP:
            self._move_up()
        elif kt == tea.KeyType.DOWN:
            self._move_down()
        elif kt == tea.KeyType.RUNES:
            if msg.runes:
                self._insert_runes("".join(msg.runes))
            else:
                # Some decoders carry the literal char in ``string()`` only.
                s = msg.string()
                if s and "\x1b" not in s:
                    self._insert_runes(s)
        # Other key types (tab, shift+tab, esc, ...) are handled by the overlay,
        # not the textarea, so they are no-ops here.
        return self, None

    # -- rendering -------------------------------------------------------
    def _line_number_width(self) -> int:
        """Column width reserved for line numbers (0 if disabled)."""
        if not self.show_line_numbers:
            return 0
        # bubbles right-aligns the 1-based line number in a field one wider than
        # the widest number, followed by a space.
        digits = len(str(max(1, len(self._lines))))
        return digits + 1

    def _wrap_line(self, line: str, content_width: int) -> List[str]:
        """Soft-wrap ``line`` to ``content_width`` visible columns (ANSI-aware).

        Splits on cell boundaries using printable width so wide glyphs and SGR
        sequences are handled correctly.  An empty line yields ``[""]`` so it
        still occupies a row.
        """
        if content_width <= 0:
            return [line]
        if ansi.printable_width(line) <= content_width:
            return [line]
        out: List[str] = []
        rest = line
        while ansi.printable_width(rest) > content_width:
            head = ansi.truncate(rest, content_width)
            # Advance past the runes we just emitted using cut_left on cells.
            consumed = ansi.printable_width(head)
            if consumed <= 0:
                # Degenerate (e.g. a single wide glyph wider than the field);
                # emit one rune to guarantee progress.
                out.append(rest[:1])
                rest = rest[1:]
                continue
            out.append(head)
            rest = ansi.cut_left(rest, consumed)
        out.append(rest)
        return out

    def view(self) -> str:
        """Render the textarea (mirrors ``View``).

        Produces ``height`` rows (when a height is set), each row = optional
        right-aligned line number + ``prompt`` + soft-wrapped content, padded to
        ``width``.  The cursor cell is reverse-video highlighted when focused.
        Blink is a no-op (steady cursor).
        """
        prompt = self.prompt
        prompt_w = ansi.printable_width(prompt)
        ln_w = self._line_number_width()

        total_width = self._width if self._width > 0 else 0
        content_width = total_width - prompt_w - ln_w if total_width > 0 else 0
        if content_width < 1:
            # Still render content; just don't wrap to an impossible width.
            content_width = 0

        rendered_rows: List[str] = []
        for row_idx, logical in enumerate(self._lines):
            # Insert the cursor marker on the cursor's logical line.
            display = logical
            if self._focused and row_idx == self._row:
                display = self._with_cursor(logical, self._col)

            segments = (
                self._wrap_line(display, content_width)
                if content_width > 0
                else [display]
            )
            for seg_idx, seg in enumerate(segments):
                prefix = ""
                if self.show_line_numbers:
                    if seg_idx == 0:
                        num = str(row_idx + 1)
                        prefix += num.rjust(ln_w - 1) + " "
                    else:
                        prefix += " " * ln_w
                prefix += prompt
                row = prefix + seg
                if total_width > 0:
                    row = _pad_to_width(row, total_width)
                rendered_rows.append(row)

        # Pad / truncate to the configured height.
        if self._height > 0:
            if len(rendered_rows) > self._height:
                rendered_rows = rendered_rows[: self._height]
            else:
                blank = _pad_to_width("", total_width) if total_width > 0 else ""
                while len(rendered_rows) < self._height:
                    rendered_rows.append(blank)

        return "\n".join(rendered_rows)

    def _with_cursor(self, line: str, col: int) -> str:
        """Insert a reverse-video cursor cell into ``line`` at rune ``col``."""
        if col >= len(line):
            # Cursor past end-of-line: highlight a trailing space.
            return line + _CURSOR_ON + " " + _CURSOR_OFF
        ch = line[col]
        return line[:col] + _CURSOR_ON + ch + _CURSOR_OFF + line[col + 1 :]

    # -- Go-name aliases (fields) ----------------------------------------
    @property
    def ShowLineNumbers(self) -> bool:  # noqa: N802 - Go-name alias
        return self.show_line_numbers

    @ShowLineNumbers.setter
    def ShowLineNumbers(self, v: bool) -> None:  # noqa: N802
        self.show_line_numbers = bool(v)

    @property
    def Prompt(self) -> str:  # noqa: N802 - Go-name alias
        return self.prompt

    @Prompt.setter
    def Prompt(self, v: str) -> None:  # noqa: N802
        self.prompt = v

    @property
    def CharLimit(self) -> int:  # noqa: N802 - Go-name alias
        return self.char_limit

    @CharLimit.setter
    def CharLimit(self, v: int) -> None:  # noqa: N802
        self.char_limit = int(v)

    @property
    def MaxHeight(self) -> int:  # noqa: N802 - Go-name alias
        return self.max_height

    @MaxHeight.setter
    def MaxHeight(self, v: int) -> None:  # noqa: N802
        self.max_height = int(v)

    @property
    def FocusedStyle(self) -> TextareaStyles:  # noqa: N802 - Go-name alias
        return self.focused_style

    @FocusedStyle.setter
    def FocusedStyle(self, v: TextareaStyles) -> None:  # noqa: N802
        self.focused_style = v

    # -- Go-name aliases (methods) ---------------------------------------
    def SetValue(self, s: str) -> None:  # noqa: N802 - Go-name alias
        self.set_value(s)

    def Value(self) -> str:  # noqa: N802 - Go-name alias
        return self.value()

    def Focus(self) -> Optional["tea.Cmd"]:  # noqa: N802 - Go-name alias
        return self.focus()

    def Blur(self) -> None:  # noqa: N802 - Go-name alias
        self.blur()

    def Focused(self) -> bool:  # noqa: N802 - Go-name alias
        return self.focused()

    def SetWidth(self, w: int) -> None:  # noqa: N802 - Go-name alias
        self.set_width(w)

    def SetHeight(self, h: int) -> None:  # noqa: N802 - Go-name alias
        self.set_height(h)

    def View(self) -> str:  # noqa: N802 - Go-name alias
        return self.view()

    def Update(self, msg):  # noqa: N802 - Go-name alias
        return self.update(msg)


# ---------------------------------------------------------------------------
# Module-level helpers / Cmds
# ---------------------------------------------------------------------------


def _rune_len(s: str) -> int:
    """Rune count excluding newlines (for char_limit accounting)."""
    return sum(1 for ch in s if ch != "\n")


def _truncate_runes(s: str, limit: int) -> str:
    """Truncate ``s`` to ``limit`` non-newline runes, preserving newlines."""
    out: List[str] = []
    count = 0
    for ch in s:
        if ch == "\n":
            out.append(ch)
            continue
        if count >= limit:
            break
        out.append(ch)
        count += 1
    return "".join(out)


def _pad_to_width(s: str, width: int) -> str:
    """Right-pad (ANSI/wide-aware) ``s`` to exactly ``width`` columns."""
    if width <= 0:
        return s
    w = ansi.printable_width(s)
    if w >= width:
        return ansi.truncate(s, width)
    return s + " " * (width - w)


def blink() -> Optional["tea.Msg"]:
    """The cursor-blink Cmd (mirrors ``textarea.Blink``).

    bubbles uses this to toggle cursor visibility on a timer.  The overlay's
    ``Init`` returns it and discards the result; for v1 we make it a no-op Cmd
    that emits no message (a steady, always-visible cursor), which is visually
    acceptable and avoids a needless ticker.
    """
    return None


# Go-name alias.
Blink = blink


def new() -> Textarea:
    """Construct a :class:`Textarea` (mirrors ``textarea.New()``)."""
    return Textarea()


# Go-name alias.
New = new
