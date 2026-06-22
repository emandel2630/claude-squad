"""ANSI- and wide-char-aware width math primitives.

This is a faithful port of the width/cut/truncate helpers the claude-squad Go
app reaches for through ``github.com/muesli/ansi``,
``github.com/muesli/reflow/truncate``, and the manual ANSI surgery in
``ui/overlay/overlay.go``.  Everything in the Python port that needs to measure
or slice styled terminal text (lipgloss Place/Join, the overlay compositor, the
viewport, the list renderer) goes through this module instead of ``len()`` so
that SGR escape sequences are ignored and CJK / wide glyphs count as 2 columns.

Public surface (names are load-bearing -- other modules import these exactly):

    printable_width(s) -> int      # ansi.PrintableRuneWidth
    is_terminator(ch)  -> bool     # ansi.IsTerminator
    get_lines(s)       -> (lines, widest)
    truncate(s, width, tail="")    # reflow/truncate.String (ANSI-safe)
    cut_left(s, cut_width)         # overlay.cutLeft (preserves SGR state)

Helpers:

    strip_ansi(s)  -> str          # drop SGR + OSC sequences
    rune_width(ch) -> int          # go-runewidth.RuneWidth (single char)

Implementation notes mirroring the Go source of truth:

* ``ansi.Marker`` is ``\\x1b`` (ESC, 0x1b).
* ``ansi.IsTerminator(c)`` in muesli/ansi is
  ``(c >= 0x40 && c <= 0x5a) || (c >= 0x61 && c <= 0x7a)`` -- the ASCII letter
  ranges ``@`` .. ``Z`` and ``a`` .. ``z`` that end a CSI sequence.  This
  *excludes* ``[`` (0x5b), which is the CSI introducer, so the parser does not
  prematurely terminate on ``\\x1b[``; it *includes* ``m`` (the SGR
  terminator) and the arrow finals ``A`` .. ``D``/``Z``.  We replicate this
  exactly -- the spec prose loosely says "0x40-0x7e" but the real muesli source
  (the source of truth) uses the two letter ranges, and ``cut_left`` is only
  correct with ``[`` excluded.
* ``runewidth.RuneWidth`` returns ``-1`` for control characters; lipgloss/ansi
  width math treats those (and combining marks, which ``wcwidth`` reports as 0)
  as contributing 0 columns.  ``rune_width`` therefore clamps negatives to 0,
  matching ``ansi.PrintableRuneWidth`` accumulation (which only ever adds
  non-negative cell widths).
"""

from __future__ import annotations

import re

from wcwidth import wcwidth

__all__ = [
    "ESC_MARKER",
    "MARKER",
    "is_terminator",
    "rune_width",
    "strip_ansi",
    "printable_width",
    "get_lines",
    "truncate",
    "cut_left",
]

# The escape marker rune: ESC (0x1b).  Mirrors ``ansi.Marker``.
ESC_MARKER = "\x1b"
MARKER = ESC_MARKER  # convenience alias

# Regex that strips the ANSI sequences that carry no printable width.
#
# We need to remove (a) CSI sequences -- ``\x1b[`` ... <final byte 0x40-0x7e>,
# which covers all SGR colour/attribute codes and cursor moves, and (b) OSC
# sequences -- ``\x1b]`` ... terminated by BEL (``\x07``) or ST (``\x1b\\``).
# Anything left after this strip is printable text whose width we sum with
# wcwidth.
#
# CSI: ESC [ , then params (0x30-0x3f), then intermediates (0x20-0x2f), then a
#      final byte in 0x40-0x7e.
# OSC: ESC ] , then anything up to BEL or ST.
_ANSI_STRIP_RE = re.compile(
    r"""
    \x1b\[ [0-?]* [ -/]* [@-~]      # CSI ... final byte
  | \x1b\] .*? (?: \x07 | \x1b\\ )  # OSC ... BEL or ST
  | \x1b [@-Z\\-_]                  # two-char escapes (e.g. ESC c, ESC M)
    """,
    re.VERBOSE | re.DOTALL,
)


def is_terminator(ch: str) -> bool:
    """Return True if ``ch`` terminates a CSI/ANSI escape sequence.

    Faithful port of ``ansi.IsTerminator`` (muesli/ansi buffer.go):
    ``(c >= 0x40 && c <= 0x5a) || (c >= 0x61 && c <= 0x7a)`` -- the ASCII
    letter ranges ``@`` .. ``Z`` and ``a`` .. ``z``.  This deliberately
    excludes ``[`` (0x5b, the CSI introducer) so the escape-sequence parser
    does not terminate on ``\\x1b[``, and includes ``m`` (SGR) and the arrow
    finals ``A`` .. ``D`` / ``Z`` (shift+tab).
    """
    if not ch:
        return False
    c = ord(ch[0])
    return (0x40 <= c <= 0x5A) or (0x61 <= c <= 0x7A)


def rune_width(ch: str) -> int:
    """Display width of a single character, mirroring ``runewidth.RuneWidth``.

    ASCII printables -> 1, wide CJK -> 2.  Control characters and anything
    ``wcwidth`` reports as ``-1`` are treated as 0 (the width math in
    ``ansi.PrintableRuneWidth`` never subtracts, so control/combining chars
    contribute nothing).
    """
    if not ch:
        return 0
    w = wcwidth(ch[0])
    if w < 0:
        return 0
    return w


def strip_ansi(s: str) -> str:
    """Return ``s`` with SGR and OSC escape sequences removed."""
    if "\x1b" not in s:
        return s
    return _ANSI_STRIP_RE.sub("", s)


def printable_width(s: str) -> int:
    """Display width of ``s`` ignoring ANSI escape sequences.

    Faithful port of ``ansi.PrintableRuneWidth``: strip the escape sequences,
    then sum the per-character cell widths (wide CJK = 2, control/combining =
    0).
    """
    if not s:
        return 0
    stripped = strip_ansi(s)
    width = 0
    for ch in stripped:
        w = wcwidth(ch)
        if w > 0:
            width += w
    return width


def get_lines(s: str) -> tuple[list[str], int]:
    """Split ``s`` on ``\\n`` and return ``(lines, widest_printable_width)``.

    Faithful port of ``overlay.getLines``.  Note the Go contract: an empty
    string yields ``([""], 0)`` (one empty element), matching
    ``strings.Split(s, "\\n")``.  Only ``\\n`` is a delimiter -- a trailing
    ``\\r`` (Windows CRLF) is left on the line.
    """
    lines = s.split("\n")
    widest = 0
    for line in lines:
        w = printable_width(line)
        if widest < w:
            widest = w
    return lines, widest


def truncate(s: str, width: int, tail: str = "") -> str:
    """ANSI-safe truncation to ``width`` visible columns, appending ``tail``.

    Faithful port of ``muesli/reflow/truncate.String`` (with the ``WithTail``
    option used by ErrBox / the list renderer):

    * Escape sequences are never split and never count toward width; they are
      copied through verbatim so styling survives the cut.
    * ``tail`` reserves its own visible width: the body is truncated so that
      ``body + tail`` fits within ``width``.
    * If the string already fits within ``width`` it is returned unchanged
      (including any active styling -- reflow does not append a reset).
    * A wide (2-cell) glyph that would straddle the limit is dropped rather
      than half-rendered.

    ``go-runewidth.Truncate`` (used directly in list.go / err.go) has the same
    observable behaviour for the call sites in this codebase, so this single
    helper backs both.
    """
    if width < 0:
        width = 0

    # Fast path: already short enough.
    if printable_width(s) <= width:
        return s

    tail_width = printable_width(tail)
    # Budget for the body once we have reserved room for the tail.
    limit = width - tail_width
    if limit < 0:
        limit = 0

    out: list[str] = []
    cur = 0
    i = 0
    n = len(s)
    truncated = False

    while i < n:
        ch = s[i]
        if ch == ESC_MARKER:
            # Copy the whole escape sequence verbatim (no width cost).
            seq, i = _consume_escape(s, i)
            out.append(seq)
            continue

        w = rune_width(ch)
        if cur + w > limit:
            truncated = True
            break
        out.append(ch)
        cur += w
        i += 1

    if truncated and tail:
        out.append(tail)

    return "".join(out)


def _consume_escape(s: str, i: int) -> tuple[str, int]:
    """Consume one escape sequence starting at ``s[i]`` (which is ESC).

    Returns ``(sequence_text, next_index)``.  Handles CSI (``ESC [`` ... final
    byte), OSC (``ESC ]`` ... BEL/ST), and short two-char escapes.  If the ESC
    is unterminated (truncated input) the remainder of the string is consumed.
    """
    n = len(s)
    start = i
    # i points at ESC.
    j = i + 1
    if j >= n:
        return s[start:], n

    nxt = s[j]
    if nxt == "[":
        # CSI: scan to a final byte in 0x40-0x7e.
        j += 1
        while j < n:
            c = s[j]
            if is_terminator(c):
                j += 1
                break
            j += 1
        return s[start:j], j
    if nxt == "]":
        # OSC: scan to BEL (0x07) or ST (ESC \).
        j += 1
        while j < n:
            c = s[j]
            if c == "\x07":
                j += 1
                break
            if c == ESC_MARKER and j + 1 < n and s[j + 1] == "\\":
                j += 2
                break
            j += 1
        return s[start:j], j
    # Two-character escape (e.g. ESC c, ESC M); consume the following byte.
    return s[start : j + 1], j + 1


def cut_left(s: str, cut_width: int) -> str:
    """Drop the leftmost ``cut_width`` visible columns, preserving SGR state.

    Faithful port of ``overlay.cutLeft``.  When characters are dropped from the
    left, any active (non-reset) SGR sequences seen so far must still be
    re-emitted so the surviving tail keeps its colour/attributes -- otherwise
    the overlay compositor would lose styling at the cut boundary.

    Algorithm (matching the Go byte-for-byte):

    * Walk the string rune by rune tracking ``pos`` (current display column).
    * Escape sequences are accumulated in a pending buffer ``ab`` and do not
      advance ``pos``.  When a sequence terminates, if it ended with ``[0m``
      (a reset) the pending buffer is cleared -- a reset cancels prior state,
      so there is nothing left to carry across the cut.
    * Once ``pos >= cut_width`` and we have not yet emitted anything, flush the
      pending escape buffer first (re-establishing active styling), then start
      copying runes.
    * Wide-glyph edge case: if the first kept rune lands more than one column
      past the cut boundary (a 2-cell glyph straddled the cut), emit a single
      space to fill the gap and skip that straddling rune.
    """
    pos = 0
    is_ansi = False
    ab: list[str] = []  # pending ANSI buffer
    b: list[str] = []   # output buffer

    for c in s:
        w = 0
        if c == ESC_MARKER or is_ansi:
            is_ansi = True
            ab.append(c)
            if is_terminator(c):
                is_ansi = False
                # If the accumulated sequence ended in "[0m", it is a reset:
                # drop the whole pending buffer (nothing to carry across).
                if "".join(ab).endswith("[0m"):
                    ab.clear()
        else:
            w = rune_width(c)

        if pos >= cut_width:
            # b.Len() == 0 in Go: nothing emitted to the output yet.
            if not b:
                if ab:
                    b.append("".join(ab))
                if pos - cut_width > 1:
                    b.append(" ")
                    pos += w
                    continue
            b.append(c)

        pos += w

    return "".join(b)
