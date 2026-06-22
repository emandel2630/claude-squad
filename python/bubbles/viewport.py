"""``bubbles.viewport`` -- a scrollable content window.

Faithful, minimal port of the subset of
``github.com/charmbracelet/bubbles/viewport`` used by claude-squad's
``DiffPane`` (ui/diff.go), ``PreviewPane`` (ui/preview.go) and ``TerminalPane``
(ui/terminal.go).

Call-site surface (the entire API needed):

    vp := viewport.New(0, 0)
    vp.Width  = w          # public mutable field, assigned directly
    vp.Height = h          # public mutable field, assigned directly
    vp.SetContent(s)
    out := vp.View()       # exactly Height lines, each padded/truncated to Width
    vp.LineUp(1)
    vp.LineDown(1)
    vp.GotoTop()
    vp.GotoBottom()

Behaviour (matching bubbletea's viewport for this subset):

* ``set_content`` stores the content split into lines and re-clamps the scroll
  offset.
* the scroll offset (``y_offset``, the index of the first visible line) is
  always clamped to ``[0, max(0, len(lines) - height)]`` so you can never
  scroll past the end or before the start.
* ``view`` returns **exactly** ``height`` lines, each padded with spaces (or
  ANSI-truncated) to **exactly** ``width`` visible columns; the width math is
  ANSI- and wide-char-aware (it never splits an escape sequence and treats CJK
  glyphs as 2 cells).  Lines beyond the content are blank (``width`` spaces).
* ``line_up`` / ``line_down`` move the offset by ``n`` (clamped).
* ``goto_top`` / ``goto_bottom`` jump to the extremes.

Width/height are **public mutable attributes** assigned directly by the call
sites (``d.viewport.Width = w``), so they are plain instance attributes, not
clone-on-write setters.  Go-name aliases (``Width``, ``Height``, ``SetContent``,
``View``, ``LineUp``, ``LineDown``, ``GotoTop``, ``GotoBottom``) are provided.
"""

from __future__ import annotations

from typing import List

import ansi

__all__ = ["Viewport", "new", "New"]


def _pad_or_truncate(line: str, width: int) -> str:
    """Return ``line`` adjusted to exactly ``width`` visible columns.

    ANSI-aware: escape sequences are preserved and contribute no width, wide
    glyphs count as 2 cells.  If the line is too wide it is truncated (without
    splitting an escape sequence); if too narrow it is right-padded with spaces.
    A line whose final wide glyph would straddle the boundary is dropped and the
    gap padded, so the result is always exactly ``width`` columns.
    """
    if width <= 0:
        return ""
    w = ansi.printable_width(line)
    if w == width:
        return line
    if w > width:
        truncated = ansi.truncate(line, width)
        tw = ansi.printable_width(truncated)
        if tw < width:
            # A wide glyph straddled the cut; pad the remaining column(s).
            truncated += " " * (width - tw)
        return truncated
    # Too short: right-pad with spaces.
    return line + " " * (width - w)


class Viewport:
    """A scrollable window over a block of (possibly styled) text.

    ``width`` and ``height`` are public mutable fields assigned directly by the
    caller (mirrors ``viewport.Model.Width`` / ``.Height``).
    """

    __slots__ = ("width", "height", "_lines", "_y_offset")

    def __init__(self, width: int = 0, height: int = 0):
        self.width: int = int(width)
        self.height: int = int(height)
        self._lines: List[str] = []
        self._y_offset: int = 0

    # -- internal --------------------------------------------------------
    def _max_offset(self) -> int:
        """Largest valid top offset: ``max(0, len(lines) - height)``."""
        h = self.height if self.height > 0 else 0
        return max(0, len(self._lines) - h)

    def _clamp_offset(self) -> None:
        """Clamp ``_y_offset`` into ``[0, max_offset]``."""
        max_off = self._max_offset()
        if self._y_offset > max_off:
            self._y_offset = max_off
        if self._y_offset < 0:
            self._y_offset = 0

    # -- content ---------------------------------------------------------
    def set_content(self, s: str) -> None:
        """Replace the content (mirrors ``SetContent``).

        Splits ``s`` into lines and re-clamps the scroll offset so it stays
        valid for the new content.  Setting ``""`` yields a single empty line
        (matching ``strings.Split`` semantics); pairing it with
        :meth:`goto_top` resets the viewport, as ``preview.go`` does.
        """
        if s == "":
            self._lines = []
        else:
            self._lines = s.split("\n")
        self._clamp_offset()

    # -- scrolling -------------------------------------------------------
    def line_up(self, n: int) -> None:
        """Scroll up by ``n`` lines (mirrors ``LineUp``)."""
        self._y_offset -= int(n)
        self._clamp_offset()

    def line_down(self, n: int) -> None:
        """Scroll down by ``n`` lines (mirrors ``LineDown``)."""
        self._y_offset += int(n)
        self._clamp_offset()

    def goto_top(self) -> None:
        """Jump to the first line (mirrors ``GotoTop``)."""
        self._y_offset = 0

    def goto_bottom(self) -> None:
        """Jump so the last line is at the bottom (mirrors ``GotoBottom``)."""
        self._y_offset = self._max_offset()

    # -- rendering -------------------------------------------------------
    def view(self) -> str:
        """Render the current window (mirrors ``View``).

        Returns exactly ``height`` lines joined by ``\\n``, each padded or
        truncated (ANSI-aware) to exactly ``width`` columns.  Lines past the end
        of the content are blank.  With a non-positive height the result is the
        empty string.
        """
        h = self.height
        if h <= 0:
            return ""
        self._clamp_offset()
        out: List[str] = []
        for i in range(h):
            idx = self._y_offset + i
            if 0 <= idx < len(self._lines):
                out.append(_pad_or_truncate(self._lines[idx], self.width))
            else:
                out.append(_pad_or_truncate("", self.width))
        return "\n".join(out)

    # -- Go-name aliases -------------------------------------------------
    def SetContent(self, s: str) -> None:  # noqa: N802 - Go-name alias
        self.set_content(s)

    def View(self) -> str:  # noqa: N802 - Go-name alias
        return self.view()

    def LineUp(self, n: int) -> None:  # noqa: N802 - Go-name alias
        self.line_up(n)

    def LineDown(self, n: int) -> None:  # noqa: N802 - Go-name alias
        self.line_down(n)

    def GotoTop(self) -> None:  # noqa: N802 - Go-name alias
        self.goto_top()

    def GotoBottom(self) -> None:  # noqa: N802 - Go-name alias
        self.goto_bottom()

    # ``Width`` / ``Height`` as Go-name aliases for the public fields.
    @property
    def Width(self) -> int:  # noqa: N802 - Go-name alias
        return self.width

    @Width.setter
    def Width(self, value: int) -> None:  # noqa: N802 - Go-name alias
        self.width = int(value)

    @property
    def Height(self) -> int:  # noqa: N802 - Go-name alias
        return self.height

    @Height.setter
    def Height(self, value: int) -> None:  # noqa: N802 - Go-name alias
        self.height = int(value)


def new(width: int, height: int) -> Viewport:
    """Construct a :class:`Viewport` (mirrors ``viewport.New(w, h)``)."""
    return Viewport(width, height)


# Go-name alias.
New = new
