"""Overlay subpackage for claude-squad's UI.

Python port of the Go ``ui/overlay`` package.  Re-exports the public symbols of
every overlay submodule so callers can use a single namespace, mirroring the Go
package which exposes :func:`PlaceOverlay`, :class:`TextOverlay`,
:class:`ConfirmationOverlay`, :class:`BranchPicker`, :class:`ProfilePicker` and
:class:`TextInputOverlay`.

Each submodule declares its own ``__all__``; this package re-exports the union.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# overlay -- low-level placement primitives and whitespace helpers.
# ---------------------------------------------------------------------------
from .overlay import (
    CalculateCenterCoordinates,
    PlaceOverlay,
    WhitespaceOption,
    clamp,
    cut_left,
    get_lines,
    whitespace,
)

# ---------------------------------------------------------------------------
# text_overlay -- the dismiss-on-any-key text screen overlay.
# ---------------------------------------------------------------------------
from .text_overlay import NewTextOverlay, TextOverlay

# ---------------------------------------------------------------------------
# confirmation -- the y/n confirmation dialog overlay.
# ---------------------------------------------------------------------------
from .confirmation import ConfirmationOverlay, NewConfirmationOverlay

# ---------------------------------------------------------------------------
# branch_picker -- the git branch selection overlay.
# ---------------------------------------------------------------------------
from .branch_picker import NEW_BRANCH_OPTION, BranchPicker, new_branch_picker

# ---------------------------------------------------------------------------
# profile_picker -- the horizontal profile selector.
# ---------------------------------------------------------------------------
from .profile_picker import (
    NewProfilePicker,
    ProfilePicker,
    new_profile_picker,
    ppDimStyle,
    ppLabelStyle,
    ppSelectedStyle,
)

# ---------------------------------------------------------------------------
# text_input -- the text-input overlay (optionally with a branch picker).
# ---------------------------------------------------------------------------
from .text_input import (
    NewTextInputOverlay,
    NewTextInputOverlayWithBranchPicker,
    TextInputOverlay,
    new_text_input_overlay,
    new_text_input_overlay_with_branch_picker,
)

__all__ = [
    # overlay
    "WhitespaceOption",
    "whitespace",
    "get_lines",
    "CalculateCenterCoordinates",
    "PlaceOverlay",
    "cut_left",
    "clamp",
    # text_overlay
    "TextOverlay",
    "NewTextOverlay",
    # confirmation
    "ConfirmationOverlay",
    "NewConfirmationOverlay",
    # branch_picker
    "NEW_BRANCH_OPTION",
    "BranchPicker",
    "new_branch_picker",
    # profile_picker
    "ProfilePicker",
    "NewProfilePicker",
    "new_profile_picker",
    "ppLabelStyle",
    "ppSelectedStyle",
    "ppDimStyle",
    # text_input
    "TextInputOverlay",
    "NewTextInputOverlay",
    "NewTextInputOverlayWithBranchPicker",
    "new_text_input_overlay",
    "new_text_input_overlay_with_branch_picker",
]
