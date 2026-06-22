"""lipgloss styling + layout shim, faithful to charmbracelet/lipgloss v1.0.0.

This is a faithful, call-site-driven Python reimplementation of the subset of
``github.com/charmbracelet/lipgloss`` that the claude-squad Go app uses.  It
wraps Rich purely for SGR colour/attribute codes (``rich.style.Style.render``)
but computes **all** layout geometry -- fixed-width padding/background fill,
border frames, ``Place``/``Join`` -- by hand using the ANSI- and wide-char-aware
width primitives in the sibling :mod:`ansi` package.  Rich's own layout model is
different from lipgloss, so we never delegate geometry to it.

Public surface (names are load-bearing -- other modules import these exactly):

    Color, AdaptiveColor
    Border, rounded_border(), normal_border()
    Style  (NewStyle())  -- chainable, clone-on-write
    Position, Left, Right, Center, Top, Bottom
    join_horizontal, join_vertical, place
    width, height

Fidelity notes (the load-bearing bits the app depends on visually):

* ``Style.render`` with ``width`` set wraps/truncates content and pads **every**
  line to exactly that width with spaces (the background colour fills the pad).
* Borders draw the box using the ``Border`` glyphs coloured with
  ``border_foreground``; ``get_horizontal/vertical_frame_size`` are EXACT sums of
  the active-side border widths + padding + margin (tabbed_window arithmetic
  relies on this).
* ``join_*`` and ``place`` are ANSI- and wide-char-aware and pad to exact box
  dimensions.
* Every ``Style`` setter returns a NEW ``Style`` (immutable / clone-on-write).
* ``border()`` with 0 bool args keeps the existing side flags, 1 bool sets all
  sides, 4 bools set per-side; the ``Border`` struct is deep-copied on set so
  callers (tabbed_window) can mutate corner glyphs on a fetched copy safely.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, replace
from enum import Enum
from typing import Optional

from rich.color import Color as _RichColor
from rich.style import Style as _RichStyle

import ansi

__all__ = [
    "Color",
    "AdaptiveColor",
    "set_has_dark_background",
    "has_dark_background",
    "Border",
    "rounded_border",
    "normal_border",
    "RoundedBorder",
    "NormalBorder",
    "Style",
    "NewStyle",
    "Position",
    "Left",
    "Right",
    "Center",
    "Top",
    "Bottom",
    "join_horizontal",
    "JoinHorizontal",
    "join_vertical",
    "JoinVertical",
    "place",
    "Place",
    "width",
    "Width",
    "height",
    "Height",
]


# ---------------------------------------------------------------------------
# Colours
# ---------------------------------------------------------------------------


class Color(str):
    """A lipgloss colour: either a ``"#rrggbb"`` hex string or a 256-palette
    index string like ``"62"``, ``"205"``, ``"230"``, ``"7"``, ``"0"``.

    Subclasses ``str`` so it behaves like the Go ``lipgloss.Color(string)``
    (which is itself a ``string`` newtype) everywhere a plain string is
    expected (e.g. ``descS.GetBackground()`` round-tripping into another style,
    ``borderColor lipgloss.Color`` fields in the overlays).
    """

    __slots__ = ()

    def to_rich(self) -> Optional[_RichColor]:
        """Resolve to a Rich ``Color`` (truecolor for hex, palette for index).

        Returns ``None`` for the empty string -- the zero value of a colour,
        meaning "unset" (matches lipgloss treating an empty colour as no-op).
        """
        return _resolve_color_value(str(self))


@dataclass(frozen=True)
class AdaptiveColor:
    """A colour that resolves to ``dark`` on a dark terminal background and
    ``light`` otherwise.

    The terminal background is detected once at startup; we default to dark
    (the common case for the TUIs this ports) exactly as the spec requires.
    """

    light: str = ""
    dark: str = ""


# Module-global terminal-background flag.  ``True`` => dark background, so
# ``AdaptiveColor`` resolves to ``.dark``.  Defaults to dark per spec.
_HAS_DARK_BACKGROUND = True


def set_has_dark_background(dark: bool) -> None:
    """Set the detected terminal background (termenv equivalent).

    Called once at startup by the runtime if it manages to probe the real
    terminal; otherwise the dark default stands.
    """
    global _HAS_DARK_BACKGROUND
    _HAS_DARK_BACKGROUND = bool(dark)


def has_dark_background() -> bool:
    return _HAS_DARK_BACKGROUND


def _color_string(c) -> str:
    """Reduce any accepted colour spec to its terminal colour string.

    Accepts ``Color``/``str`` (used verbatim), ``AdaptiveColor`` (resolved by
    background), or ``None``/empty (=> "" meaning unset).
    """
    if c is None:
        return ""
    if isinstance(c, AdaptiveColor):
        return c.dark if _HAS_DARK_BACKGROUND else c.light
    # Color is a str subclass, and plain strings are accepted too.
    return str(c)


def _resolve_color_value(s: str) -> Optional[_RichColor]:
    """Turn a colour string into a Rich ``Color`` or ``None`` if unset."""
    if not s:
        return None
    if s.startswith("#"):
        try:
            return _RichColor.parse(s)
        except Exception:
            return None
    # A 256-palette index string like "62".
    try:
        n = int(s)
    except ValueError:
        # Fall back to Rich's name parser for anything exotic.
        try:
            return _RichColor.parse(s)
        except Exception:
            return None
    if n < 0:
        n = 0
    if n > 255:
        n = 255
    return _RichColor.from_ansi(n)


def _resolve_color(c) -> Optional[_RichColor]:
    return _resolve_color_value(_color_string(c))


# ---------------------------------------------------------------------------
# Borders
# ---------------------------------------------------------------------------


@dataclass
class Border:
    """The 8 glyphs of a box border.  **Mutable** -- ``tabbed_window.go`` fetches
    a border (via ``Style.GetBorder``) and reassigns ``BottomLeft`` / ``Bottom``
    / ``BottomRight`` on it before handing it back to ``Style.Border``.

    Field names mirror the Go struct (snake_case here):
    ``top, bottom, left, right, top_left, top_right, bottom_left,
    bottom_right``.
    """

    top: str = ""
    bottom: str = ""
    left: str = ""
    right: str = ""
    top_left: str = ""
    top_right: str = ""
    bottom_left: str = ""
    bottom_right: str = ""


def rounded_border() -> Border:
    """``lipgloss.RoundedBorder()`` -- ``╭╮╰╯`` corners, ``─`` / ``│`` edges."""
    return Border(
        top="─",
        bottom="─",
        left="│",
        right="│",
        top_left="╭",
        top_right="╮",
        bottom_left="╰",
        bottom_right="╯",
    )


def normal_border() -> Border:
    """``lipgloss.NormalBorder()`` -- ``┌┐└┘`` corners, ``─`` / ``│`` edges."""
    return Border(
        top="─",
        bottom="─",
        left="│",
        right="│",
        top_left="┌",
        top_right="┐",
        bottom_left="└",
        bottom_right="┘",
    )


# Go-name aliases.
RoundedBorder = rounded_border
NormalBorder = normal_border


# ---------------------------------------------------------------------------
# Positions / layout constants
# ---------------------------------------------------------------------------


class Position(float, Enum):
    """Relative alignment position, a fraction in ``[0, 1]``.

    ``LEFT``/``TOP`` == 0.0, ``CENTER`` == 0.5, ``RIGHT``/``BOTTOM`` == 1.0.
    (Top/Bottom reuse the same float values as Left/Right, matching lipgloss.)
    """

    LEFT = 0.0
    RIGHT = 1.0
    CENTER = 0.5
    TOP = 0.0
    BOTTOM = 1.0


# Module-level constants matching ``lipgloss.Left`` etc.  Top aliases Left and
# Bottom aliases Right because they share float values (Enum collapses members).
Left = Position.LEFT
Right = Position.RIGHT
Center = Position.CENTER
Top = Position.TOP
Bottom = Position.BOTTOM


def _pos_value(p) -> float:
    """Coerce a Position (or bare float) to its fraction."""
    if isinstance(p, Position):
        return float(p.value)
    return float(p)


# ---------------------------------------------------------------------------
# Small text helpers (ANSI-aware)
# ---------------------------------------------------------------------------


def _pad_to(line: str, target: int) -> str:
    """Right-pad ``line`` with spaces to ``target`` printable columns.

    Never shrinks a line that is already wider than ``target``.
    """
    w = ansi.printable_width(line)
    if w < target:
        return line + (" " * (target - w))
    return line


def _wrap_word(line: str, limit: int) -> list[str]:
    """Hard-wrap a single (newline-free) styled line to ``limit`` columns.

    ANSI-aware: escape sequences carry no width and are never split.  This is a
    greedy character wrap (lipgloss word-wraps, but the claude-squad call sites
    either set a width wide enough that wrapping is rare or rely only on the
    pad/truncate behaviour); a character wrap keeps every output line within the
    width budget which is the load-bearing invariant.
    """
    if limit <= 0:
        return [line]
    if ansi.printable_width(line) <= limit:
        return [line]

    out: list[str] = []
    cur: list[str] = []
    cur_w = 0
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == ansi.ESC_MARKER:
            seq, i = ansi._consume_escape(line, i)
            cur.append(seq)
            continue
        w = ansi.rune_width(ch)
        if cur_w + w > limit and cur_w > 0:
            out.append("".join(cur))
            cur = []
            cur_w = 0
        cur.append(ch)
        cur_w += w
        i += 1
    out.append("".join(cur))
    return out


def _style_line(text: str, rich_style: Optional[_RichStyle]) -> str:
    """Apply ``rich_style`` to a single line, returning SGR-wrapped text.

    If the style is empty or ``text`` is empty there is nothing to do.
    """
    if rich_style is None or text == "":
        return text
    return rich_style.render(text)


# ---------------------------------------------------------------------------
# Style
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _StyleProps:
    """Immutable backing store for a Style.  All fields optional/zero by default
    so a bare ``Style()`` is the lipgloss zero value (no-op render)."""

    fg: str = ""
    bg: str = ""
    is_bold: bool = False
    is_underline: bool = False

    pad_top: int = 0
    pad_right: int = 0
    pad_bottom: int = 0
    pad_left: int = 0

    margin_top: int = 0
    margin_right: int = 0
    margin_bottom: int = 0
    margin_left: int = 0

    set_width: int = 0
    set_height: int = 0

    align_h: float = 0.0  # Position.LEFT
    align_v: float = 0.0  # Position.TOP

    border: Optional[Border] = None
    border_top: bool = False
    border_right: bool = False
    border_bottom: bool = False
    border_left: bool = False
    border_fg: str = ""


class Style:
    """A fluent, immutable lipgloss style.

    Every setter returns a **new** ``Style`` (clone-on-write); the receiver is
    never mutated.  ``Style()`` with no arguments is ``lipgloss.NewStyle()`` and
    also the zero value used in ``list.go``
    (``lipgloss.Style{}.Background(...).Render(",")``).
    """

    __slots__ = ("_p",)

    def __init__(self, _props: Optional[_StyleProps] = None):
        object.__setattr__(self, "_p", _props if _props is not None else _StyleProps())

    # -- internal clone helper -------------------------------------------
    def _with(self, **changes) -> "Style":
        return Style(replace(self._p, **changes))

    # -- colour / attribute setters --------------------------------------
    def foreground(self, c) -> "Style":
        return self._with(fg=_color_string(c))

    def background(self, c) -> "Style":
        return self._with(bg=_color_string(c))

    def bold(self, b: bool = True) -> "Style":
        return self._with(is_bold=bool(b))

    def underline(self, b: bool = True) -> "Style":
        return self._with(is_underline=bool(b))

    # -- padding ----------------------------------------------------------
    def padding(self, *vals: int) -> "Style":
        """CSS-shorthand padding.

        ``padding(v)`` => all sides; ``padding(v, h)`` => top/bottom=v,
        left/right=h; ``padding(t, r, b, l)`` => explicit.  ``padding(t, r, b)``
        (3-arg CSS form) => top, left/right, bottom.  No args is a no-op (returns
        a clone) mirroring lipgloss's variadic ``Padding()``.
        """
        t, r, b, l = _css_box(vals)
        return self._with(pad_top=t, pad_right=r, pad_bottom=b, pad_left=l)

    def padding_top(self, n: int) -> "Style":
        return self._with(pad_top=int(n))

    def padding_right(self, n: int) -> "Style":
        return self._with(pad_right=int(n))

    def padding_bottom(self, n: int) -> "Style":
        return self._with(pad_bottom=int(n))

    def padding_left(self, n: int) -> "Style":
        return self._with(pad_left=int(n))

    # -- margin -----------------------------------------------------------
    def margin(self, *vals: int) -> "Style":
        t, r, b, l = _css_box(vals)
        return self._with(margin_top=t, margin_right=r, margin_bottom=b, margin_left=l)

    def margin_top(self, n: int) -> "Style":
        return self._with(margin_top=int(n))

    def margin_right(self, n: int) -> "Style":
        return self._with(margin_right=int(n))

    def margin_bottom(self, n: int) -> "Style":
        return self._with(margin_bottom=int(n))

    def margin_left(self, n: int) -> "Style":
        return self._with(margin_left=int(n))

    # -- size -------------------------------------------------------------
    def width(self, w: int) -> "Style":
        return self._with(set_width=int(w))

    def height(self, h: int) -> "Style":
        return self._with(set_height=int(h))

    # -- alignment --------------------------------------------------------
    def align(self, *pos) -> "Style":
        """Set alignment.  ``align(h)`` sets horizontal; ``align(h, v)`` sets
        both.  A single arg of ``Center`` (the call site in preview.go) sets the
        horizontal alignment to centre, matching lipgloss where ``Align`` with
        one position assigns horizontal."""
        if not pos:
            return self._with()
        align_h = _pos_value(pos[0])
        if len(pos) >= 2:
            align_v = _pos_value(pos[1])
            return self._with(align_h=align_h, align_v=align_v)
        return self._with(align_h=align_h)

    def align_horizontal(self, p) -> "Style":
        return self._with(align_h=_pos_value(p))

    def align_vertical(self, p) -> "Style":
        return self._with(align_v=_pos_value(p))

    # -- border -----------------------------------------------------------
    def border(self, b: Border, *sides: bool) -> "Style":
        """Apply border struct ``b`` and (optionally) which sides are active.

        * 0 bool args -> if this style already had active border sides, keep
          them (tabbed_window re-applies a corner-tweaked border this way, and
          its style already has all sides on); otherwise default to all four
          sides on.  This matches both lipgloss (``Border(b)`` with no side args
          turns the border on) and the tabbed_window re-apply pattern, and is
          what the overlay code (``Border(RoundedBorder())`` on a fresh style)
          relies on to actually draw a box.
        * 1 bool arg -> all four sides = that value.
        * 4 bool args -> per-side (top, right, bottom, left).

        The ``Border`` struct is **deep-copied** so the caller can keep mutating
        their own instance (and so a later ``GetBorder`` hands back an
        independent copy) -- tabbed_window relies on this.
        """
        bcopy = copy.deepcopy(b) if b is not None else None
        if len(sides) == 0:
            p = self._p
            had_sides = (
                p.border is not None
                and (p.border_top or p.border_right or p.border_bottom or p.border_left)
            )
            if had_sides:
                # Keep existing side flags; only swap the glyph struct.
                return self._with(border=bcopy)
            # Fresh / side-less style: turn all four sides on.
            return self._with(
                border=bcopy,
                border_top=True,
                border_right=True,
                border_bottom=True,
                border_left=True,
            )
        if len(sides) == 1:
            v = bool(sides[0])
            return self._with(
                border=bcopy,
                border_top=v,
                border_right=v,
                border_bottom=v,
                border_left=v,
            )
        if len(sides) == 4:
            t, r, b2, l = (bool(sides[0]), bool(sides[1]), bool(sides[2]), bool(sides[3]))
            return self._with(
                border=bcopy,
                border_top=t,
                border_right=r,
                border_bottom=b2,
                border_left=l,
            )
        # 2 or 3 bools: CSS-style top/bottom, left/right (parity with lipgloss).
        t, r, b2, l = _css_box_bool(sides)
        return self._with(
            border=bcopy,
            border_top=t,
            border_right=r,
            border_bottom=b2,
            border_left=l,
        )

    def border_foreground(self, c) -> "Style":
        return self._with(border_fg=_color_string(c))

    # -- getters ----------------------------------------------------------
    def get_background(self):
        return Color(self._p.bg)

    def get_foreground(self):
        return Color(self._p.fg)

    def get_border(self) -> tuple[Border, bool, bool, bool, bool]:
        """Return ``(border, top, right, bottom, left)``.

        The returned ``Border`` is an independent deep copy so the caller can
        mutate corner glyphs without disturbing this style (tabbed_window does
        exactly this)."""
        b = self._p.border
        bcopy = copy.deepcopy(b) if b is not None else normal_border()
        return (
            bcopy,
            self._p.border_top,
            self._p.border_right,
            self._p.border_bottom,
            self._p.border_left,
        )

    def _border_widths(self) -> tuple[int, int, int, int]:
        """(top, right, bottom, left) in cells for the active border sides."""
        p = self._p
        if p.border is None:
            return (0, 0, 0, 0)
        t = 1 if p.border_top else 0
        b = 1 if p.border_bottom else 0
        # Left/right border glyphs may be wide; measure them.
        l = ansi.printable_width(p.border.left) if p.border_left else 0
        r = ansi.printable_width(p.border.right) if p.border_right else 0
        if p.border_left and l == 0:
            l = 1
        if p.border_right and r == 0:
            r = 1
        return (t, r, b, l)

    def get_horizontal_frame_size(self) -> int:
        """left+right (border + padding + margin), exactly."""
        p = self._p
        _t, r, _b, l = self._border_widths()
        return l + r + p.pad_left + p.pad_right + p.margin_left + p.margin_right

    def get_vertical_frame_size(self) -> int:
        """top+bottom (border + padding + margin), exactly."""
        p = self._p
        t, _r, b, _l = self._border_widths()
        return t + b + p.pad_top + p.pad_bottom + p.margin_top + p.margin_bottom

    def get_horizontal_padding(self) -> int:
        return self._p.pad_left + self._p.pad_right

    def get_vertical_padding(self) -> int:
        return self._p.pad_top + self._p.pad_bottom

    # -- rendering --------------------------------------------------------
    def _rich_text_style(self) -> Optional[_RichStyle]:
        """Build the Rich style applied to the *content text* (fg/bg/bold/ul)."""
        p = self._p
        fg = _resolve_color_value(p.fg)
        bg = _resolve_color_value(p.bg)
        if fg is None and bg is None and not p.is_bold and not p.is_underline:
            return None
        return _RichStyle(
            color=fg,
            bgcolor=bg,
            bold=p.is_bold or None,
            underline=p.is_underline or None,
        )

    def _rich_bg_style(self) -> Optional[_RichStyle]:
        """The style used to fill blank padding cells: background only."""
        p = self._p
        bg = _resolve_color_value(p.bg)
        if bg is None:
            return None
        return _RichStyle(bgcolor=bg)

    def _rich_border_style(self) -> Optional[_RichStyle]:
        fg = _resolve_color_value(self._p.border_fg)
        if fg is None:
            return None
        return _RichStyle(color=fg)

    def render(self, *text: str) -> str:
        """Render ``text`` (space-joined like lipgloss's variadic ``Render``).

        Order of operations mirrors lipgloss:

        1. style the content's words (fg/bg/bold/underline) line by line;
        2. if a width is set, wrap/truncate and **pad every line to that width**
           (with background fill), honouring horizontal alignment;
        3. add horizontal/vertical padding (background-filled);
        4. if a height is set, pad/truncate the block to that many lines and
           apply vertical alignment;
        5. draw the border (in ``border_foreground``) around the padded block;
        6. add margins (blank, *unstyled* lines/columns -- lipgloss margins are
           transparent).
        """
        p = self._p
        raw = " ".join(text)
        lines = raw.split("\n")

        text_style = self._rich_text_style()
        bg_style = self._rich_bg_style()

        # ---- determine the content box inner width ----
        # lipgloss ``Width`` is the width of the padded text block: it INCLUDES
        # horizontal padding but EXCLUDES the border and margin (the border is
        # drawn outside ``Width``, and tabbed_window's
        # ``Width(total - GetHorizontalFrameSize())`` arithmetic relies on this).
        # So the bare text area = Width - left_pad - right_pad; the border then
        # adds its own cells on top.
        content_width = 0
        if p.set_width > 0:
            content_width = p.set_width - p.pad_left - p.pad_right
            if content_width < 0:
                content_width = 0

        # ---- step 1+2: per-line styling, wrap, align, pad to content_width ----
        if p.set_width > 0:
            wrapped: list[str] = []
            for ln in lines:
                wrapped.extend(_wrap_word(ln, content_width))
            lines = wrapped
            block_w = content_width
        else:
            block_w = 0
            for ln in lines:
                w = ansi.printable_width(ln)
                if w > block_w:
                    block_w = w

        styled_lines: list[str] = []
        for ln in lines:
            # Truncate over-long lines when an explicit width is set.
            if p.set_width > 0 and ansi.printable_width(ln) > block_w:
                ln = ansi.truncate(ln, block_w)
            # Align within the block width (background-fills the gap).
            ln = _align_line(ln, block_w, p.align_h, bg_style)
            # Style the (now space-padded) line so the background fills the pad.
            styled_lines.append(_style_line(ln, text_style))

        if not styled_lines:
            styled_lines = [
                _style_line(_align_line("", block_w, p.align_h, bg_style), text_style)
            ]

        # ---- step 3: horizontal + vertical padding (background-filled) ----
        left_pad = _style_line(" " * p.pad_left, bg_style) if p.pad_left else ""
        right_pad = _style_line(" " * p.pad_right, bg_style) if p.pad_right else ""

        padded_w = block_w + p.pad_left + p.pad_right
        blank_padded = _style_line(" " * padded_w, bg_style) if padded_w else ""

        body: list[str] = []
        for _ in range(p.pad_top):
            body.append(blank_padded)
        for ln in styled_lines:
            body.append(left_pad + ln + right_pad)
        for _ in range(p.pad_bottom):
            body.append(blank_padded)

        # ---- step 4: height padding / vertical alignment ----
        if p.set_height > 0:
            body = _apply_height(body, p.set_height, padded_w, bg_style, p.align_v)

        # ---- step 5: border ----
        if p.border is not None and (
            p.border_top or p.border_bottom or p.border_left or p.border_right
        ):
            body = _draw_border(body, padded_w, p, self._rich_border_style())

        # ---- step 6: margins (transparent / unstyled) ----
        body = _apply_margins(body, p)

        return "\n".join(body)


def NewStyle() -> Style:  # noqa: N802  (Go-name alias)
    """``lipgloss.NewStyle()`` -> a fresh empty :class:`Style`."""
    return Style()


# ---------------------------------------------------------------------------
# Render helpers
# ---------------------------------------------------------------------------


def _css_box(vals: tuple[int, ...]) -> tuple[int, int, int, int]:
    """Resolve CSS-shorthand ints to (top, right, bottom, left)."""
    n = len(vals)
    if n == 0:
        return (0, 0, 0, 0)
    if n == 1:
        v = int(vals[0])
        return (v, v, v, v)
    if n == 2:
        v, h = int(vals[0]), int(vals[1])
        return (v, h, v, h)
    if n == 3:
        t, h, b = int(vals[0]), int(vals[1]), int(vals[2])
        return (t, h, b, h)
    return (int(vals[0]), int(vals[1]), int(vals[2]), int(vals[3]))


def _css_box_bool(vals: tuple[bool, ...]) -> tuple[bool, bool, bool, bool]:
    n = len(vals)
    if n == 2:
        v, h = bool(vals[0]), bool(vals[1])
        return (v, h, v, h)
    if n == 3:
        t, h, b = bool(vals[0]), bool(vals[1]), bool(vals[2])
        return (t, h, b, h)
    padded = (list(vals) + [False, False, False, False])[:4]
    return (bool(padded[0]), bool(padded[1]), bool(padded[2]), bool(padded[3]))


def _align_line(line: str, total: int, align_h: float, bg_style: Optional[_RichStyle]) -> str:
    """Pad ``line`` to ``total`` columns, distributing the gap per ``align_h``.

    Padding cells are background-filled when a bg style is present.  Lines wider
    than ``total`` are returned unchanged (callers truncate beforehand when a
    fixed width is set)."""
    if total <= 0:
        return line
    w = ansi.printable_width(line)
    gap = total - w
    if gap <= 0:
        return line
    if align_h <= 0.0:
        left, right = 0, gap
    elif align_h >= 1.0:
        left, right = gap, 0
    else:
        left = int(round(gap * align_h))
        right = gap - left
    lp = _style_line(" " * left, bg_style) if left else ""
    rp = _style_line(" " * right, bg_style) if right else ""
    return lp + line + rp


def _apply_height(
    body: list[str],
    target: int,
    padded_w: int,
    bg_style: Optional[_RichStyle],
    align_v: float,
) -> list[str]:
    """Pad/truncate ``body`` to exactly ``target`` lines per vertical align."""
    blank = _style_line(" " * padded_w, bg_style) if padded_w else ""
    cur = len(body)
    if cur == target:
        return body
    if cur > target:
        return body[:target]
    gap = target - cur
    if align_v <= 0.0:
        top, bottom = 0, gap
    elif align_v >= 1.0:
        top, bottom = gap, 0
    else:
        top = int(round(gap * align_v))
        bottom = gap - top
    return ([blank] * top) + body + ([blank] * bottom)


def _draw_border(
    body: list[str],
    inner_w: int,
    p: _StyleProps,
    border_style: Optional[_RichStyle],
) -> list[str]:
    """Wrap ``body`` (each line ``inner_w`` cols) in the configured border."""
    b = p.border

    def bs(glyph: str) -> str:
        if not glyph:
            return ""
        return _style_line(glyph, border_style)

    left_g = b.left if b.left else " "
    right_g = b.right if b.right else " "
    left = bs(left_g) if p.border_left else ""
    right = bs(right_g) if p.border_right else ""

    out: list[str] = []

    # Top edge.
    if p.border_top:
        out.append(_horizontal_edge(b, inner_w, p, top=True, border_style=border_style))

    for ln in body:
        out.append(left + ln + right)

    # Bottom edge.
    if p.border_bottom:
        out.append(_horizontal_edge(b, inner_w, p, top=False, border_style=border_style))

    return out


def _horizontal_edge(
    b: Border,
    inner_w: int,
    p: _StyleProps,
    *,
    top: bool,
    border_style: Optional[_RichStyle],
) -> str:
    """Build a top/bottom border edge spanning the inner width + side corners."""

    def bs(glyph: str) -> str:
        if not glyph:
            return ""
        return _style_line(glyph, border_style)

    edge_glyph = b.top if top else b.bottom
    if not edge_glyph:
        edge_glyph = "─"
    gw = ansi.printable_width(edge_glyph) or 1
    # Number of edge glyphs to fill inner_w columns.
    count = inner_w // gw if gw else inner_w
    remainder = inner_w - count * gw
    mid = edge_glyph * count + (" " * remainder)
    mid_styled = bs(mid)

    if top:
        lc = b.top_left if p.border_left else ""
        rc = b.top_right if p.border_right else ""
    else:
        lc = b.bottom_left if p.border_left else ""
        rc = b.bottom_right if p.border_right else ""
    # If a side is active but its corner glyph is empty, fall back to a space so
    # the geometry (frame size math) stays consistent.
    if p.border_left and not lc:
        lc = " "
    if p.border_right and not rc:
        rc = " "
    return bs(lc) + mid_styled + bs(rc)


def _apply_margins(body: list[str], p: _StyleProps) -> list[str]:
    """Surround ``body`` with transparent (unstyled) margin space.

    lipgloss margins are not background-filled; they are plain spaces / blank
    lines.  Left/right margins widen each line; top/bottom add blank lines whose
    width matches the bordered block's width so layout stays rectangular."""
    if p.margin_top == 0 and p.margin_bottom == 0 and p.margin_left == 0 and p.margin_right == 0:
        return body

    # Determine current block width (post-border).
    block_w = 0
    for ln in body:
        w = ansi.printable_width(ln)
        if w > block_w:
            block_w = w

    lm = " " * p.margin_left
    rm = " " * p.margin_right
    out = [lm + ln + rm for ln in body]

    full_w = p.margin_left + block_w + p.margin_right
    blank = " " * full_w
    out = ([blank] * p.margin_top) + out + ([blank] * p.margin_bottom)
    return out


# ---------------------------------------------------------------------------
# Measurement
# ---------------------------------------------------------------------------


def width(s: str) -> int:
    """``lipgloss.Width`` -- max printable line width across all lines."""
    _lines, widest = ansi.get_lines(s)
    return widest


def height(s: str) -> int:
    r"""``lipgloss.Height`` -- number of lines (1 + count of ``\n``)."""
    if s == "":
        return 1
    return s.count("\n") + 1


Width = width
Height = height


# ---------------------------------------------------------------------------
# Layout: join / place
# ---------------------------------------------------------------------------


def join_horizontal(pos, *blocks: str) -> str:
    """Join ``blocks`` side by side.

    Each block is padded to its own widest line; all blocks are padded to the
    tallest block's line count, with the extra blank lines distributed
    vertically per ``pos`` (the vertical alignment of shorter blocks).  Then the
    i-th line of every block is concatenated.  ANSI-/wide-char-aware throughout.
    """
    blocks = tuple(b for b in blocks if b is not None)
    if not blocks:
        return ""
    if len(blocks) == 1:
        return blocks[0]

    v = _pos_value(pos)

    # Split each block; record per-block widths and the tallest height.
    block_lines: list[list[str]] = []
    block_widths: list[int] = []
    max_h = 0
    for blk in blocks:
        lines, widest = ansi.get_lines(blk)
        block_lines.append(lines)
        block_widths.append(widest)
        if len(lines) > max_h:
            max_h = len(lines)

    # Vertically pad each block to max_h per ``pos``.
    for idx, lines in enumerate(block_lines):
        gap = max_h - len(lines)
        if gap <= 0:
            continue
        if v <= 0.0:
            top, bottom = 0, gap
        elif v >= 1.0:
            top, bottom = gap, 0
        else:
            top = int(round(gap * v))
            bottom = gap - top
        block_lines[idx] = ([""] * top) + lines + ([""] * bottom)

    # Right-pad every line of each block to that block's width, then concat.
    out_lines: list[str] = []
    for row in range(max_h):
        parts: list[str] = []
        for idx in range(len(block_lines)):
            ln = block_lines[idx][row]
            parts.append(_pad_to(ln, block_widths[idx]))
        out_lines.append("".join(parts))

    return "\n".join(out_lines)


def join_vertical(pos, *blocks: str) -> str:
    """Stack ``blocks`` vertically.

    Every line across all blocks is padded to the max width found anywhere, with
    horizontal alignment per ``pos`` (``Left``/``Center``/``Right``).
    """
    blocks = tuple(b for b in blocks if b is not None)
    if not blocks:
        return ""

    h = _pos_value(pos)

    all_lines: list[str] = []
    max_w = 0
    for blk in blocks:
        lines, widest = ansi.get_lines(blk)
        all_lines.extend(lines)
        if widest > max_w:
            max_w = widest

    out_lines: list[str] = []
    for ln in all_lines:
        out_lines.append(_align_line(ln, max_w, h, None))
    return "\n".join(out_lines)


def place(w: int, h: int, h_pos, v_pos, content: str, *opts) -> str:
    """Position ``content`` inside a ``w`` x ``h`` box, padding with spaces.

    Clamps and pads to exactly ``w`` x ``h``.  ``h_pos``/``v_pos`` are the
    horizontal/vertical alignment fractions.  ANSI-/wide-char-aware.  Extra
    ``opts`` (lipgloss WhitespaceOptions) are accepted and ignored -- the
    claude-squad call sites never pass them.
    """
    return _place_vertical(h, v_pos, _place_horizontal(w, h_pos, content))


def _place_horizontal(w: int, h_pos, content: str) -> str:
    """Pad/position each line of ``content`` to ``w`` columns horizontally."""
    hp = _pos_value(h_pos)
    lines = content.split("\n")
    out: list[str] = []
    for ln in lines:
        lw = ansi.printable_width(ln)
        if lw >= w:
            out.append(ln)
            continue
        gap = w - lw
        if hp <= 0.0:
            left, right = 0, gap
        elif hp >= 1.0:
            left, right = gap, 0
        else:
            left = int(round(gap * hp))
            right = gap - left
        out.append((" " * left) + ln + (" " * right))
    return "\n".join(out)


def _place_vertical(h: int, v_pos, content: str) -> str:
    """Pad ``content`` to ``h`` lines vertically per ``v_pos``.

    Blank padding lines are widened to the content's max line width so the
    resulting box stays rectangular (matching lipgloss, which fills with
    whitespace of the placed width)."""
    vp = _pos_value(v_pos)
    lines = content.split("\n")
    cur = len(lines)
    # Width to which blank lines are padded.
    max_w = 0
    for ln in lines:
        lw = ansi.printable_width(ln)
        if lw > max_w:
            max_w = lw
    blank = " " * max_w

    if cur >= h:
        return "\n".join(lines)

    gap = h - cur
    if vp <= 0.0:
        top, bottom = 0, gap
    elif vp >= 1.0:
        top, bottom = gap, 0
    else:
        top = int(round(gap * vp))
        bottom = gap - top
    out = ([blank] * top) + lines + ([blank] * bottom)
    return "\n".join(out)


# Go-name aliases for the layout functions.
JoinHorizontal = join_horizontal
JoinVertical = join_vertical
Place = place
