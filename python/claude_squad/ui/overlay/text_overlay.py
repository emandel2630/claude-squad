"""Modal text-screen overlay (faithful port of ``ui/overlay/textOverlay.go``).

:class:`TextOverlay` is the simplest overlay in claude-squad: it displays a
block of read-only ``content`` inside a rounded border and dismisses on *any*
key press, optionally invoking an :attr:`~TextOverlay.OnDismiss` callback.

The Go component pattern is mirrored exactly:

* constructor :func:`NewTextOverlay` (``content``) -> a fresh, not-dismissed
  overlay with ``width == 0`` and no callback;
* :meth:`TextOverlay.HandleKeyPress` -- ignores the key, sets ``Dismissed``,
  fires ``OnDismiss`` (if set), and always returns ``True``;
* :meth:`TextOverlay.Render` -- styles ``content`` with a rounded border in
  colour ``62`` and ``Padding(1, 2)`` at the configured width (the variadic
  ``opts`` are accepted-but-ignored, exactly like the Go source);
* :meth:`TextOverlay.SetWidth` -- stores the render width unconditionally.

Contract (``contracts.md`` §i): overlay border colour ``62``, rounded chars
``╭ ╮ ╰ ╯ ─ │``, padding ``(1, 2)``.

Field visibility mirrors Go: ``Dismissed`` and ``OnDismiss`` are public
(read/settable by the consumer in ``app/help.go``); ``content`` and ``width``
are private (set at construction / via :meth:`SetWidth`).
"""

from __future__ import annotations

from typing import Callable, Optional

import lipgloss
import tea

from claude_squad.ui.overlay.overlay import WhitespaceOption

__all__ = ["TextOverlay", "NewTextOverlay"]


class TextOverlay:
    """A text screen overlay.

    Public fields (mirror the exported Go fields):

    * ``Dismissed`` (``bool``) -- ``False`` at construction, set ``True`` by
      :meth:`HandleKeyPress`.  Not reset by the struct; the consumer removes the
      overlay once it sees ``Dismissed``.
    * ``OnDismiss`` (``Callable[[], None] | None``) -- optional callback invoked
      once per :meth:`HandleKeyPress` call when non-``None``.

    Private fields:

    * ``_content`` (``str``) -- the text to display; set only at construction.
    * ``_width`` (``int``) -- render width; ``0`` until :meth:`SetWidth`.
    """

    def __init__(self, content: str) -> None:
        # Whether the overlay has been dismissed.
        self.Dismissed: bool = False
        # Callback function to be called when the overlay is dismissed.
        self.OnDismiss: Optional[Callable[[], None]] = None
        # Content to display in the overlay (private).
        self._content: str = content
        # Width of the overlay (private).
        self._width: int = 0

    def HandleKeyPress(self, msg: "tea.KeyMsg") -> bool:
        """Process a key press; return ``True`` if the overlay should close.

        Faithful port of ``(*TextOverlay).HandleKeyPress``: the ``msg`` is
        accepted but ignored -- *any* key closes the overlay.  Sets
        ``Dismissed`` to ``True``, invokes ``OnDismiss`` if it is not ``None``,
        and always returns ``True``.  Not idempotent: each call sets
        ``Dismissed`` and re-invokes ``OnDismiss``.
        """
        # Close on any key.
        self.Dismissed = True
        # Call the OnDismiss callback if it exists.
        if self.OnDismiss is not None:
            self.OnDismiss()
        return True

    def Render(self, *opts: WhitespaceOption) -> str:
        """Render the text overlay.

        Faithful port of ``(*TextOverlay).Render``.  The ``opts`` are accepted
        but completely ignored (vestigial in the Go source).  The style is a
        rounded border in colour ``62`` with ``Padding(1, 2)`` constrained to
        the configured width::

            lipgloss.NewStyle().
                Border(lipgloss.RoundedBorder()).
                BorderForeground(lipgloss.Color("62")).
                Padding(1, 2).
                Width(t.width)
        """
        # Create styles.
        style = (
            lipgloss.Style()
            .border(lipgloss.RoundedBorder())
            .border_foreground(lipgloss.Color("62"))
            .padding(1, 2)
            .width(self._width)
        )

        # Apply the border style and return.
        return style.render(self._content)

    def SetWidth(self, width: int) -> None:
        """Set the render width.

        Faithful port of ``(*TextOverlay).SetWidth``: stores ``width`` with no
        validation (negative or zero values are accepted as-is).
        """
        self._width = width


def NewTextOverlay(content: str) -> TextOverlay:
    """Create a new text screen overlay with the given ``content``.

    Faithful port of ``NewTextOverlay``.  Returns a :class:`TextOverlay` with
    ``Dismissed == False``, ``OnDismiss is None``, ``content`` set, and
    ``width == 0`` (its default).  No validation -- empty content is allowed.
    """
    return TextOverlay(content)
