"""Faithful Python port of ``ui/overlay/profilePicker.go``.

:class:`ProfilePicker` is an embeddable terminal-UI component for selecting from
a horizontal list of :class:`~claude_squad.config.Profile` values using left /
right arrow navigation.  It displays a static bold ``Profile`` label, optional
help text (``  ←/→ to change``) when focused with multiple profiles,
and a single row of profile names separated by dimmed ``|`` dividers.  The
currently-selected profile is highlighted with inverted colours when the
component has focus.

The public surface mirrors the Go component exactly (the Go method names are
preserved as the canonical API; idiomatic ``snake_case`` aliases are also
provided):

* :func:`NewProfilePicker` -- constructor; first profile selected by default.
* :meth:`ProfilePicker.Focus` / :meth:`ProfilePicker.Blur` -- focus management.
* :meth:`ProfilePicker.SetWidth` -- store the rendering width.
* :meth:`ProfilePicker.HandleKeyPress` -- left/right cursor navigation.
* :meth:`ProfilePicker.GetSelectedProfile` -- bounds-checked current profile.
* :meth:`ProfilePicker.HasMultiple` -- ``len(profiles) > 1``.
* :meth:`ProfilePicker.Render` -- the rendered string.

Style / colour contract (contracts §i, overlay accent colour ``62``):

* ``ppLabelStyle``    -- foreground palette index ``62``, bold (the label).
* ``ppSelectedStyle`` -- background ``62`` / foreground ``0`` (inverted accent).
* ``ppDimStyle``      -- foreground palette index ``240`` (dimmed text/dividers).
"""

from __future__ import annotations

from typing import List

import lipgloss
import tea

from claude_squad.config import Profile

__all__ = ["ProfilePicker", "NewProfilePicker"]


# ---------------------------------------------------------------------------
# Global styles (package-level, immutable -- mirror the Go ``var`` block).
# ---------------------------------------------------------------------------
# var ppLabelStyle = lipgloss.NewStyle().Foreground(lipgloss.Color("62")).Bold(true)
ppLabelStyle = lipgloss.NewStyle().foreground(lipgloss.Color("62")).bold(True)

# var ppSelectedStyle = lipgloss.NewStyle().
#     Background(lipgloss.Color("62")).Foreground(lipgloss.Color("0"))
ppSelectedStyle = (
    lipgloss.NewStyle()
    .background(lipgloss.Color("62"))
    .foreground(lipgloss.Color("0"))
)

# var ppDimStyle = lipgloss.NewStyle().Foreground(lipgloss.Color("240"))
ppDimStyle = lipgloss.NewStyle().foreground(lipgloss.Color("240"))


class ProfilePicker:
    """An embeddable component for selecting a profile.

    It displays a horizontal selector with left/right arrow navigation.

    Fields (mirroring the Go struct):

    * ``profiles`` -- ordered list of selectable :class:`Profile` values.
    * ``cursor``   -- 0-based selection index into ``profiles``.
    * ``focused``  -- whether the component currently has keyboard focus.
    * ``width``    -- allocated rendering width (stored, not enforced in Render).
    """

    def __init__(self, profiles: List[Profile]) -> None:
        # NewProfilePicker stores a direct reference to the slice (no copy);
        # cursor=0, focused=False, width=0 are the Go zero-values.
        self.profiles: List[Profile] = profiles
        self.cursor: int = 0
        self.focused: bool = False
        self.width: int = 0

    # ------------------------------------------------------------------
    # Focus management
    # ------------------------------------------------------------------
    def Focus(self) -> None:
        """Give the profile picker focus."""
        self.focused = True

    def Blur(self) -> None:
        """Remove focus from the profile picker."""
        self.focused = False

    # ------------------------------------------------------------------
    # Width management
    # ------------------------------------------------------------------
    def SetWidth(self, w: int) -> None:
        """Set the rendering width."""
        self.width = w

    # ------------------------------------------------------------------
    # Keyboard event handling
    # ------------------------------------------------------------------
    def HandleKeyPress(self, msg: "tea.KeyMsg") -> bool:
        """Process a key event.  Returns ``True`` if the key was consumed.

        Only ``KeyLeft`` / ``KeyRight`` are handled; the cursor clamps at the
        bounds of ``profiles``.  All other keys return ``False`` so they
        propagate to the parent handler.
        """
        if msg.type == tea.KeyType.LEFT:
            if self.cursor > 0:
                self.cursor -= 1
            return True
        elif msg.type == tea.KeyType.RIGHT:
            if self.cursor < len(self.profiles) - 1:
                self.cursor += 1
            return True
        return False

    # ------------------------------------------------------------------
    # Profile retrieval
    # ------------------------------------------------------------------
    def GetSelectedProfile(self) -> Profile:
        """Return the currently selected profile.

        Bounds-checked: if the cursor is out of range it falls back to the
        first profile (matching Go).  As in Go, this indexes ``profiles[0]``
        on the fallback path, so calling it on an empty picker raises
        ``IndexError`` (the Go analogue is a runtime panic).
        """
        if self.cursor < 0 or self.cursor >= len(self.profiles):
            return self.profiles[0]
        return self.profiles[self.cursor]

    # ------------------------------------------------------------------
    # Query
    # ------------------------------------------------------------------
    def HasMultiple(self) -> bool:
        """Return ``True`` if there is more than one profile to choose from."""
        return len(self.profiles) > 1

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------
    def Render(self) -> str:
        """Render the profile picker to a styled string."""
        parts: List[str] = []
        parts.append(ppLabelStyle.render("Profile"))

        if self.HasMultiple() and self.focused:
            parts.append(ppDimStyle.render("  ←/→ to change"))
        parts.append("\n\n")

        n = len(self.profiles)
        for i, p in enumerate(self.profiles):
            if i == self.cursor and self.focused:
                parts.append(ppSelectedStyle.render(" " + p.name + " "))
            elif i == self.cursor:
                parts.append(" " + p.name + " ")
            else:
                parts.append(ppDimStyle.render(" " + p.name + " "))
            if i < n - 1:
                parts.append(ppDimStyle.render(" | "))

        return "".join(parts)

    # ------------------------------------------------------------------
    # snake_case aliases (idiomatic Python; same behaviour as the Go names).
    # ------------------------------------------------------------------
    focus = Focus
    blur = Blur
    set_width = SetWidth
    handle_key_press = HandleKeyPress
    get_selected_profile = GetSelectedProfile
    has_multiple = HasMultiple
    render = Render


def NewProfilePicker(profiles: List[Profile]) -> ProfilePicker:
    """Create a new profile picker with the given profiles.

    The first profile is selected by default.
    """
    return ProfilePicker(profiles)


# snake_case alias for the constructor.
new_profile_picker = NewProfilePicker
