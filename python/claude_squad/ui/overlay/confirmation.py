"""Confirmation dialog overlay (faithful port of ``ui/overlay/confirmationOverlay.go``).

``ConfirmationOverlay`` is a Bubbletea-style modal that renders a yes/no
confirmation dialog with customisable key bindings and styling.  It captures a
single confirm/cancel decision from the user, fires the matching callback, and
flips its :pyattr:`Dismissed` flag so the parent component knows to tear it down.

The public surface mirrors the Go struct exactly:

* fields ``Dismissed``, ``OnConfirm``, ``OnCancel``, ``ConfirmKey``,
  ``CancelKey`` (exported in Go -> public attributes here) and the private
  ``_message`` / ``_width`` / ``_border_color`` (unexported in Go).
* :func:`NewConfirmationOverlay` -- the ``New*`` constructor.
* :meth:`handle_key_press` -- ``HandleKeyPress``: matches ``msg.string()``
  against the confirm/cancel keys (``"esc"`` is *always* treated as cancel),
  sets ``Dismissed = True`` **before** invoking the (optional) callback, and
  returns whether the overlay should close.
* :meth:`render` -- ``Render``: a rounded-border box, border colour ``#de613e``,
  width 50, padding ``(1, 2)``, with the message and a bold-keyed instruction
  line.  Accepts (and ignores) variadic ``WhitespaceOption`` args for interface
  parity with the Go signature.
* :meth:`set_width`, :meth:`set_border_color`, :meth:`set_confirm_key`,
  :meth:`set_cancel_key` -- the four ``Set*`` mutators.

Contracts (design/contracts.md §i): border ``#de613e``, width **50**, padding
``(1, 2)``, rounded box, default keys ``y`` / ``n``, ``Dismissed`` set *before*
callbacks.

The component is not thread-safe (mirrors Go: assumes a single-threaded
Bubbletea event loop) and ``render`` is pure (no state mutation), so it may be
called any number of times.
"""

from __future__ import annotations

from typing import Callable, Optional

import lipgloss
import tea

from claude_squad.ui.overlay.overlay import WhitespaceOption

__all__ = ["ConfirmationOverlay", "NewConfirmationOverlay"]


class ConfirmationOverlay:
    """A confirmation dialog overlay.

    Mirrors the Go ``ConfirmationOverlay`` struct field-for-field:

    ===================  ==============================================
    Go field             Python attribute
    ===================  ==============================================
    ``Dismissed``        ``Dismissed`` (public)
    ``message``          ``_message`` (private)
    ``width``            ``_width`` (private)
    ``OnConfirm``        ``OnConfirm`` (public, may be ``None``)
    ``OnCancel``         ``OnCancel`` (public, may be ``None``)
    ``ConfirmKey``       ``ConfirmKey`` (public)
    ``CancelKey``        ``CancelKey`` (public)
    ``borderColor``      ``_border_color`` (private)
    ===================  ==============================================

    Prefer the :func:`NewConfirmationOverlay` constructor (the ``New*`` factory
    matching the Go source); ``__init__`` applies the same defaults.
    """

    def __init__(self, message: str) -> None:
        # Whether the overlay has been dismissed.
        self.Dismissed: bool = False
        # Message to display in the overlay (private; no setter in Go).
        self._message: str = message
        # Width of the overlay (private; default 50, see SetWidth).
        self._width: int = 50  # Default width
        # Callback invoked when the user confirms (presses ConfirmKey).
        self.OnConfirm: Optional[Callable[[], None]] = None
        # Callback invoked when the user cancels (presses CancelKey or "esc").
        self.OnCancel: Optional[Callable[[], None]] = None
        # Custom confirm key (defaults to 'y').
        self.ConfirmKey: str = "y"
        # Custom cancel key (defaults to 'n').
        self.CancelKey: str = "n"
        # Custom styling options: red-orange border for confirmations.
        self._border_color: lipgloss.Color = lipgloss.Color("#de613e")

    # -- key handling -----------------------------------------------------

    def handle_key_press(self, msg: tea.KeyMsg) -> bool:
        """Process a key press and update state.

        Faithful port of ``HandleKeyPress``.  Matches ``msg.string()`` against
        the confirm/cancel keys:

        * ``ConfirmKey`` (default ``"y"``) -> set ``Dismissed = True``, then run
          ``OnConfirm`` (if non-``None``), return ``True``.
        * ``CancelKey`` (default ``"n"``) *or* the literal ``"esc"`` -> set
          ``Dismissed = True``, then run ``OnCancel`` (if non-``None``), return
          ``True``.
        * anything else -> return ``False`` (ignored, state unchanged).

        Returns ``True`` when the overlay should be closed.  Note ``Dismissed``
        is set to ``True`` **before** the callback fires, and ``"esc"`` is
        always treated as cancel regardless of ``CancelKey``.  Key matching is
        case-sensitive (``"Y"`` != ``"y"``).
        """
        s = msg.string()
        if s == self.ConfirmKey:
            self.Dismissed = True
            if self.OnConfirm is not None:
                self.OnConfirm()
            return True
        if s == self.CancelKey or s == "esc":
            self.Dismissed = True
            if self.OnCancel is not None:
                self.OnCancel()
            return True
        # Ignore other keys in confirmation state.
        return False

    # -- rendering --------------------------------------------------------

    def render(self, *opts: WhitespaceOption) -> str:
        """Render the confirmation overlay as a styled box string.

        Faithful port of ``Render``.  Builds a rounded-border box of width
        ``self._width`` with border colour ``self._border_color`` and padding
        ``(1, 2)``, containing the message followed by a blank line and a bold-
        keyed instruction line::

            <message>

            Press <ConfirmKey> to confirm, <CancelKey> or esc to cancel

        ``ConfirmKey``, ``CancelKey`` and the literal ``"esc"`` are each rendered
        bold via ``lipgloss.Style().bold().render(...)``.  The variadic ``opts``
        are accepted for parity with the Go signature
        (``Render(opts ...WhitespaceOption)``) but, exactly as in Go, are
        **not used**.  This method does not mutate state.
        """
        style = (
            lipgloss.Style()
            .border(lipgloss.rounded_border())
            .border_foreground(self._border_color)
            .padding(1, 2)
            .width(self._width)
        )

        # Add the confirmation instructions.
        content = (
            self._message
            + "\n\n"
            + "Press "
            + lipgloss.Style().bold(True).render(self.ConfirmKey)
            + " to confirm, "
            + lipgloss.Style().bold(True).render(self.CancelKey)
            + " or "
            + lipgloss.Style().bold(True).render("esc")
            + " to cancel"
        )

        # Apply the border style and return.
        return style.render(content)

    # -- mutators ---------------------------------------------------------

    def set_width(self, width: int) -> None:
        """Set the width of the confirmation overlay (``SetWidth``)."""
        self._width = width

    def set_border_color(self, color: lipgloss.Color) -> None:
        """Set the border color of the confirmation overlay (``SetBorderColor``)."""
        self._border_color = color

    def set_confirm_key(self, key: str) -> None:
        """Set the key used to confirm the action (``SetConfirmKey``)."""
        self.ConfirmKey = key

    def set_cancel_key(self, key: str) -> None:
        """Set the key used to cancel the action (``SetCancelKey``)."""
        self.CancelKey = key


def NewConfirmationOverlay(message: str) -> ConfirmationOverlay:
    """Create a new confirmation dialog overlay with the given message.

    Faithful port of ``NewConfirmationOverlay``: returns a
    :class:`ConfirmationOverlay` with ``Dismissed = False``, ``width = 50``,
    ``ConfirmKey = "y"``, ``CancelKey = "n"``, ``OnConfirm``/``OnCancel`` unset,
    and border colour ``#de613e``.
    """
    return ConfirmationOverlay(message)
