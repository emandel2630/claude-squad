"""Error box component (``ui/err.go`` port).

Faithful Python port of ``github.com/smtg-ai/claude-squad/ui/err.go``.  An
:class:`ErrBox` holds an optional error plus the box dimensions and renders the
error message centred (both axes) inside a ``width x height`` box, coloured pure
red (``#FF0000``).

Go source of record (``ui/err.go``)::

    type ErrBox struct {
        height, width int
        err           error
    }

    var errStyle = lipgloss.NewStyle().Foreground(lipgloss.AdaptiveColor{
        Light: "#FF0000",
        Dark:  "#FF0000",
    })

    func (e *ErrBox) String() string {
        var err string
        if e.err != nil {
            err = e.err.Error()
            lines := strings.Split(err, "\n")
            err = strings.Join(lines, "//")
            if runewidth.StringWidth(err) > e.width-3 && e.width-3 >= 0 {
                err = runewidth.Truncate(err, e.width-3, "...")
            }
        }
        return lipgloss.Place(e.width, e.height,
            lipgloss.Center, lipgloss.Center, errStyle.Render(err))
    }

Fidelity contract (design/contracts.md §i):

    Error box: red ``#FF0000``; multi-line joined with ``//``; truncate only if
    width > err+3 (with ``runewidth``).

Notes mirroring the Go behaviour exactly:

* Newlines in the error message are replaced with the literal two-slash
  separator ``//`` (``"a\nb"`` -> ``"a//b"``).
* Truncation is rune-width aware (``ansi.printable_width`` is backed by
  ``wcwidth``, mirroring ``go-runewidth.StringWidth``).  It happens only when
  the joined message is wider than ``width - 3`` **and** ``width - 3 >= 0``
  (the guard skips truncation for tiny boxes, ``width < 3``).  When it does, the
  body is cut to ``width - 3`` columns with ``"..."`` appended (3 cols), so the
  result is at most ``width`` columns wide.
* The (possibly truncated, possibly empty) message is styled red and then
  centred in the ``width x height`` box via ``lipgloss.place``.

A ``nil`` error renders the empty string centred in the box -- effectively blank
space padded to the box dimensions.

Not thread-safe (matches the Go pointer-receiver, lock-free original): callers
must synchronise concurrent mutation of the error / dimensions.
"""

from __future__ import annotations

from typing import Optional

import ansi
import lipgloss

__all__ = ["ErrBox", "NewErrBox", "err_style"]


# Module-level style: pure red (#FF0000) foreground in both light and dark
# terminal modes, no other attributes.  Mirrors the package-level ``errStyle``.
err_style = lipgloss.NewStyle().foreground(
    lipgloss.AdaptiveColor(light="#FF0000", dark="#FF0000")
)


class ErrBox:
    """A centred, red error-message box.

    Fields mirror the Go struct (``height, width int; err error``); all
    zero-initialised by :func:`NewErrBox` / the constructor.
    """

    __slots__ = ("height", "width", "err")

    def __init__(self) -> None:
        self.height: int = 0
        self.width: int = 0
        self.err: Optional[BaseException] = None

    # -- setters / state --------------------------------------------------
    def set_error(self, err: Optional[BaseException]) -> None:
        """Store ``err`` (or ``None``) as the current error.

        Mirrors ``(e *ErrBox) SetError``.  Passing ``None`` is equivalent to
        :meth:`clear`.
        """
        self.err = err

    def clear(self) -> None:
        """Clear the current error (``(e *ErrBox) Clear`` -> ``e.err = nil``)."""
        self.err = None

    def set_size(self, width: int, height: int) -> None:
        """Set the render box dimensions (width then height).

        Mirrors ``(e *ErrBox) SetSize(width, height int)``.  No validation:
        negative / zero values are stored as-is, and :meth:`__str__` /
        :meth:`view` handle the resulting truncation / placement behaviour.
        """
        self.width = width
        self.height = height

    # -- rendering --------------------------------------------------------
    def __str__(self) -> str:
        """Render the styled, centred, possibly-truncated error message.

        Faithful port of ``(e *ErrBox) String()``.
        """
        err = ""
        if self.err is not None:
            err = _error_text(self.err)
            # Join newline-separated lines with the literal "//" separator.
            err = "//".join(err.split("\n"))
            # Rune-width-aware truncation: only when the message exceeds
            # width-3 AND width-3 is non-negative (guard for tiny boxes).
            limit = self.width - 3
            if limit >= 0 and ansi.printable_width(err) > limit:
                err = ansi.truncate(err, limit, "...")
        return lipgloss.place(
            self.width,
            self.height,
            lipgloss.Center,
            lipgloss.Center,
            err_style.render(err),
        )

    def view(self) -> str:
        """Alias for :meth:`__str__` -- the rendered box string.

        The Go component exposes ``String()`` (it is consumed directly as a
        string in ``app.go``); ``view`` is provided for parity with the other
        UI components' ``View`` method so callers can treat panes uniformly.
        """
        return self.__str__()


def NewErrBox() -> ErrBox:  # noqa: N802  (Go-name constructor alias)
    """``NewErrBox()`` -> a fresh zero-initialised :class:`ErrBox`."""
    return ErrBox()


def _error_text(err: BaseException) -> str:
    """Return the message string for an error object.

    Mirrors Go's ``err.Error()``.  For a Python exception ``str(err)`` is the
    closest analog (the message text); this keeps the port working with plain
    ``Exception`` instances as the spec's ``Optional[Exception]`` contract
    expects.
    """
    return str(err)
