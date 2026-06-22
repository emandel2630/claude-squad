"""Terminal UI overlay rendering (faithful port of ``ui/overlay/overlay.go``).

This module is the *geometry leaf* used by every modal overlay in claude-squad
(branch picker, confirmation, profile picker, text input, text overlay).  It
composites a foreground box on top of a background string at a given ``x``/``y``
(or centered), ANSI-aware, preserving SGR styling across the cut boundaries.

The public surface mirrors the Go package exactly:

* :func:`PlaceOverlay` -- composite ``fg`` over ``bg`` at ``x,y`` (or centered).
* :func:`CalculateCenterCoordinates` -- the centering math used by PlaceOverlay.
* :func:`get_lines` -- split + widest-line helper (``overlay.getLines``).
* :func:`cut_left` -- drop the left ``cut_width`` columns, preserving SGR.
* :func:`clamp`, :func:`_max`, :func:`_min` -- the integer helpers.
* :class:`WhitespaceOption`, :class:`whitespace` -- the functional-option pattern
  for customising how padding gaps are filled.

All width math goes through :mod:`ansi` (``printable_width`` / ``cut_left`` /
``rune_width``) so SGR escape sequences are ignored and wide (CJK) glyphs count
as two columns -- exactly like ``ansi.PrintableRuneWidth`` /
``runewidth.RuneWidth`` in Go.

Fidelity notes (the places a naive port breaks):

* The background gets a **fade** pass: every colour SGR is rewritten to a dim
  grey before compositing.  The three regexes and their replacement codes are
  byte-identical to the Go source:
    - ``\\x1b[48;[25];...m``  (background colour) -> ``\\x1b[48;5;236m``
    - ``\\x1b[38;[25];...m``  (foreground colour) -> ``\\x1b[38;5;240m``
    - ``\\x1b[<n>m``          (simple code)       -> ``\\x1b[38;5;240m``
      except ``\\x1b[0m`` (reset) which is left untouched.
* ``shadow=True`` recursively calls ``PlaceOverlay`` and **discards** the
  result (dead/placeholder code in the Go source); we keep the side-effect-free
  call for parity but it changes nothing observable.
* The ``cut_left`` reset/whitespace handling matches Go byte-for-byte (delegated
  to :func:`ansi.cut_left`).
"""

from __future__ import annotations

import re
from typing import Callable, Optional

import ansi
import lipgloss

__all__ = [
    "WhitespaceOption",
    "whitespace",
    "get_lines",
    "CalculateCenterCoordinates",
    "PlaceOverlay",
    "cut_left",
    "clamp",
]

# ---------------------------------------------------------------------------
# Functional-option pattern (Go: ``type WhitespaceOption func(*whitespace)``)
# ---------------------------------------------------------------------------

# A ``WhitespaceOption`` is a callable that mutates a ``whitespace`` in place,
# mirroring Go's ``func(*whitespace)`` functional option.
WhitespaceOption = Callable[["whitespace"], None]


# ---------------------------------------------------------------------------
# Fade-effect regexes (must match the Go source byte-for-byte)
# ---------------------------------------------------------------------------

# Background colour codes like ``\x1b[48;2;R;G;Bm`` or ``\x1b[48;5;Nm``.
_BG_COLOR_RE = re.compile(r"\x1b\[48;[25];[0-9;]+m")
# Foreground colour codes like ``\x1b[38;2;R;G;Bm`` or ``\x1b[38;5;Nm``.
_FG_COLOR_RE = re.compile(r"\x1b\[38;[25];[0-9;]+m")
# Simple colour codes like ``\x1b[31m``.
_SIMPLE_COLOR_RE = re.compile(r"\x1b\[[0-9]+m")


def get_lines(s: str) -> tuple[list[str], int]:
    """Split ``s`` on ``\\n`` and return ``(lines, widest)``.

    Faithful port of ``overlay.getLines``: the widest line width is measured
    with :func:`ansi.printable_width` (ignores SGR, wide glyphs count 2).  An
    empty string yields ``([""], 0)`` (one empty element), matching Go's
    ``strings.Split``.
    """
    return ansi.get_lines(s)


def CalculateCenterCoordinates(
    foreground_lines: list[str],
    background_lines: list[str],
    foreground_width: int,
    background_width: int,
) -> tuple[int, int]:
    """Return ``(x, y)`` to center the foreground within the background.

    Faithful port of ``overlay.CalculateCenterCoordinates``::

        x = (backgroundWidth - foregroundWidth) / 2
        y = (len(backgroundLines) - len(foregroundLines)) / 2

    Uses Go integer division (truncate toward zero, matching Go's ``int`` ``/``
    on values that may be negative).  Results can be negative; PlaceOverlay
    clamps them later.
    """
    x = _go_div(background_width - foreground_width, 2)
    y = _go_div(len(background_lines) - len(foreground_lines), 2)
    return x, y


def PlaceOverlay(
    x: int,
    y: int,
    fg: str,
    bg: str,
    shadow: bool,
    center: bool,
    *opts: WhitespaceOption,
) -> str:
    """Place ``fg`` on top of ``bg`` with an optional shadow effect.

    If ``center`` is true the foreground is centered on the background;
    otherwise the provided ``x``/``y`` (top-left of the foreground) are used.
    Coordinates may be negative -- they are clamped so the foreground fits
    inside the background.  Returns the merged string.

    Faithful port of ``overlay.PlaceOverlay``.
    """
    fg_lines, fg_width = get_lines(fg)
    bg_lines, bg_width = get_lines(bg)
    bg_height = len(bg_lines)
    fg_height = len(fg_lines)

    # --- fade the background by rewriting every colour SGR to dim grey -------
    faded_bg_lines: list[str] = [""] * len(bg_lines)
    for i, line in enumerate(bg_lines):
        # Background colour codes -> dark grey background (palette 236).
        content = _BG_COLOR_RE.sub("\x1b[48;5;236m", line)
        # Foreground colour codes -> medium grey foreground (palette 240).
        content = _FG_COLOR_RE.sub("\x1b[38;5;240m", content)
        # Simple colour codes -> medium grey, but leave reset (``\x1b[0m``).
        content = _SIMPLE_COLOR_RE.sub(_dim_simple, content)
        faded_bg_lines[i] = content
    bg_lines = faded_bg_lines

    # --- determine placement coordinates -------------------------------------
    place_x, place_y = x, y
    if center:
        place_x, place_y = CalculateCenterCoordinates(
            fg_lines, bg_lines, fg_width, bg_width
        )

    # --- shadow (side-effect-free in the Go source; the result is discarded) -
    if shadow:
        shadow_style = lipgloss.Style().foreground(lipgloss.Color("#333333"))
        shadow_char = shadow_style.render("░")  # "░"
        shadow_lines = [shadow_char * fg_width for _ in range(fg_height)]
        shadow_str = "\n".join(shadow_lines)
        shadow_offset_x, shadow_offset_y = 1, 1
        # Discarded -- matches Go's ``_ = PlaceOverlay(...)``.
        PlaceOverlay(
            place_x + shadow_offset_x,
            place_y + shadow_offset_y,
            shadow_str,
            bg,
            False,
            False,
            *opts,
        )

    # --- foreground larger than background in both dimensions: return fg -----
    if fg_width >= bg_width and fg_height >= bg_height:
        return fg

    # --- clamp coordinates so the foreground fits ----------------------------
    place_x = clamp(place_x, 0, bg_width - fg_width)
    place_y = clamp(place_y, 0, bg_height - fg_height)

    # --- apply whitespace options --------------------------------------------
    ws = whitespace()
    for opt in opts:
        opt(ws)

    # --- composite line by line ----------------------------------------------
    parts: list[str] = []
    for i, bg_line in enumerate(bg_lines):
        if i > 0:
            parts.append("\n")
        if i < place_y or i >= place_y + fg_height:
            parts.append(bg_line)
            continue

        pos = 0
        if place_x > 0:
            left = ansi.truncate(bg_line, place_x)
            pos = ansi.printable_width(left)
            parts.append(left)
            if pos < place_x:
                parts.append(ws.render(place_x - pos))
                pos = place_x

        fg_line = fg_lines[i - place_y]
        parts.append(fg_line)
        pos += ansi.printable_width(fg_line)

        right = cut_left(bg_line, pos)
        bg_line_width = ansi.printable_width(bg_line)
        right_width = ansi.printable_width(right)
        if right_width <= bg_line_width - pos:
            parts.append(ws.render(bg_line_width - right_width - pos))
        parts.append(right)

    return "".join(parts)


def cut_left(s: str, cut_width: int) -> str:
    """Drop the leftmost ``cut_width`` visible columns, preserving SGR state.

    Faithful port of ``overlay.cutLeft`` -- delegated to :func:`ansi.cut_left`,
    which carries active (non-reset) SGR sequences across the cut, drops reset
    codes (``\\x1b[0m``), and injects a space when a wide glyph straddles the
    boundary.
    """
    return ansi.cut_left(s, cut_width)


# ---------------------------------------------------------------------------
# Integer helpers (Go: clamp/max/min)
# ---------------------------------------------------------------------------

def clamp(v: int, lower: int, upper: int) -> int:
    """Constrain ``v`` to ``[lower, upper]``: ``min(max(v, lower), upper)``."""
    return _min(_max(v, lower), upper)


def _max(a: int, b: int) -> int:
    return a if a > b else b


def _min(a: int, b: int) -> int:
    return a if a < b else b


def _go_div(a: int, b: int) -> int:
    """Integer division truncating toward zero, like Go's ``int`` ``/``.

    Python's ``//`` floors toward negative infinity, which differs from Go for
    negative dividends; ``CalculateCenterCoordinates`` can pass negatives.
    """
    q = abs(a) // abs(b)
    if (a < 0) != (b < 0):
        q = -q
    return q


def _dim_simple(m: "re.Match[str]") -> str:
    """Replacement for the simple-colour regex: dim everything but reset.

    Mirrors the Go ``ReplaceAllStringFunc`` callback -- reset codes
    (``\\x1b[0m``) pass through unchanged, every other simple code becomes the
    medium grey ``\\x1b[38;5;240m``.
    """
    match = m.group(0)
    if match == "\x1b[0m":
        return match
    return "\x1b[38;5;240m"


# ---------------------------------------------------------------------------
# whitespace (Go: ``type whitespace struct { style termenv.Style; chars string }``)
# ---------------------------------------------------------------------------

class whitespace:
    """Configuration + renderer for padding/gap fill.

    ``chars`` is the character(s) cycled to fill a gap (defaults to a single
    space).  ``style`` is an optional callable ``str -> str`` mirroring
    ``termenv.Style.Styled`` -- when unset (the only case the claude-squad
    overlays exercise) the rendered whitespace passes through unstyled.
    """

    def __init__(
        self,
        style: Optional[Callable[[str], str]] = None,
        chars: str = "",
    ) -> None:
        self.style = style
        self.chars = chars

    def render(self, width: int) -> str:
        """Generate styled whitespace of exactly ``width`` display columns.

        Faithful port of ``(w whitespace).render``: cycle through ``w.chars``
        (defaulting to ``" "``), measuring each rune with
        :func:`ansi.printable_width`, then top up any shortfall with plain
        spaces so the result is exactly ``width`` cells wide.  The result is
        passed through ``self.style`` if one is configured.
        """
        chars = self.chars if self.chars != "" else " "

        r = list(chars)
        j = 0
        b: list[str] = []

        # Cycle through runes, printing into the whitespace.  Note the Go loop
        # advances ``j`` *before* measuring the *next* rune's width -- replicate
        # that ordering exactly.
        i = 0
        while i < width:
            b.append(r[j])
            j += 1
            if j >= len(r):
                j = 0
            i += ansi.printable_width(r[j])

        # Fill any leftover gap (possible when a rune is wider than one cell).
        short = width - ansi.printable_width("".join(b))
        if short > 0:
            b.append(" " * short)

        out = "".join(b)
        if self.style is not None:
            return self.style(out)
        return out
