"""Tests for ``claude_squad.ui.overlay.profile_picker``.

No ``profilePicker_test.go`` exists upstream, so these are authored fresh to
exercise the same behaviour the Go ``ProfilePicker`` exhibits
(``ui/overlay/profilePicker.go``).

Per the porting ground rules, lipgloss renders ANSI via Rich, so byte-identical
SGR with Go is *not* the goal -- appearance parity is.  These tests therefore
assert observable properties:

* the ANSI-stripped visible content (label text, help text, profile row with the
  ``|`` dividers and the exact surrounding spaces),
* the line layout (label/help on the first line, a blank line, then the row),
* the presence of the contract colour/attribute SGR codes (label = bold + fg
  ``62``; selected = bg ``62`` / fg ``0``; dim = fg ``240``),
* and the cursor / selection / focus state machine.
"""

import re

import tea

from claude_squad.config import Profile
from claude_squad.ui.overlay.profile_picker import (
    NewProfilePicker,
    ProfilePicker,
)

_SGR = re.compile(r"\x1b\[[0-9;]*m")


def _strip(s: str) -> str:
    """ANSI-strip a styled string down to its visible text."""
    return _SGR.sub("", s)


def _profiles(*names: str) -> list:
    return [Profile(name=n, program=n.lower()) for n in names]


# ---------------------------------------------------------------------------
# Constructor / defaults
# ---------------------------------------------------------------------------
def test_new_defaults() -> None:
    pp = NewProfilePicker(_profiles("Claude", "Aider"))
    assert isinstance(pp, ProfilePicker)
    assert pp.cursor == 0  # first profile selected by default
    assert pp.focused is False  # starts unfocused
    assert pp.width == 0  # width must be set explicitly


def test_new_stores_reference_not_copy() -> None:
    profs = _profiles("A", "B")
    pp = NewProfilePicker(profs)
    assert pp.profiles is profs  # direct reference, no copy (matches Go)


# ---------------------------------------------------------------------------
# HasMultiple
# ---------------------------------------------------------------------------
def test_has_multiple() -> None:
    assert NewProfilePicker(_profiles("A", "B", "C")).HasMultiple() is True
    assert NewProfilePicker(_profiles("A")).HasMultiple() is False
    assert NewProfilePicker([]).HasMultiple() is False


# ---------------------------------------------------------------------------
# Focus / Blur
# ---------------------------------------------------------------------------
def test_focus_blur() -> None:
    pp = NewProfilePicker(_profiles("A", "B"))
    pp.Focus()
    assert pp.focused is True
    pp.Blur()
    assert pp.focused is False


# ---------------------------------------------------------------------------
# SetWidth
# ---------------------------------------------------------------------------
def test_set_width_persists() -> None:
    pp = NewProfilePicker(_profiles("A"))
    pp.SetWidth(42)
    assert pp.width == 42
    pp.SetWidth(-3)  # no validation; negatives accepted
    assert pp.width == -3


# ---------------------------------------------------------------------------
# HandleKeyPress navigation + clamping
# ---------------------------------------------------------------------------
def test_handle_key_right_advances_and_clamps() -> None:
    pp = NewProfilePicker(_profiles("A", "B", "C"))
    assert pp.HandleKeyPress(tea.KeyMsg(type=tea.KeyType.RIGHT)) is True
    assert pp.cursor == 1
    assert pp.HandleKeyPress(tea.KeyMsg(type=tea.KeyType.RIGHT)) is True
    assert pp.cursor == 2
    # clamp at the last index
    assert pp.HandleKeyPress(tea.KeyMsg(type=tea.KeyType.RIGHT)) is True
    assert pp.cursor == 2


def test_handle_key_left_retreats_and_clamps() -> None:
    pp = NewProfilePicker(_profiles("A", "B", "C"))
    pp.cursor = 2
    assert pp.HandleKeyPress(tea.KeyMsg(type=tea.KeyType.LEFT)) is True
    assert pp.cursor == 1
    assert pp.HandleKeyPress(tea.KeyMsg(type=tea.KeyType.LEFT)) is True
    assert pp.cursor == 0
    # clamp at zero
    assert pp.HandleKeyPress(tea.KeyMsg(type=tea.KeyType.LEFT)) is True
    assert pp.cursor == 0


def test_handle_key_other_not_consumed() -> None:
    pp = NewProfilePicker(_profiles("A", "B"))
    assert pp.HandleKeyPress(tea.KeyMsg(type=tea.KeyType.ENTER)) is False
    assert pp.HandleKeyPress(tea.KeyMsg(type=tea.KeyType.ESC)) is False
    assert pp.cursor == 0  # unchanged


def test_handle_key_single_profile_no_movement() -> None:
    pp = NewProfilePicker(_profiles("Only"))
    # Both arrows are consumed but the cursor cannot move.
    assert pp.HandleKeyPress(tea.KeyMsg(type=tea.KeyType.RIGHT)) is True
    assert pp.cursor == 0
    assert pp.HandleKeyPress(tea.KeyMsg(type=tea.KeyType.LEFT)) is True
    assert pp.cursor == 0


def test_handle_key_empty_profiles() -> None:
    pp = NewProfilePicker([])
    assert pp.HandleKeyPress(tea.KeyMsg(type=tea.KeyType.RIGHT)) is True
    assert pp.cursor == 0
    assert pp.HandleKeyPress(tea.KeyMsg(type=tea.KeyType.LEFT)) is True
    assert pp.cursor == 0


# ---------------------------------------------------------------------------
# GetSelectedProfile (incl. bounds fallback)
# ---------------------------------------------------------------------------
def test_get_selected_profile_tracks_cursor() -> None:
    pp = NewProfilePicker(_profiles("A", "B", "C"))
    assert pp.GetSelectedProfile().name == "A"
    pp.HandleKeyPress(tea.KeyMsg(type=tea.KeyType.RIGHT))
    assert pp.GetSelectedProfile().name == "B"


def test_get_selected_profile_out_of_bounds_falls_back_to_first() -> None:
    pp = NewProfilePicker(_profiles("A", "B"))
    pp.cursor = -1
    assert pp.GetSelectedProfile().name == "A"
    pp.cursor = 99
    assert pp.GetSelectedProfile().name == "A"


# ---------------------------------------------------------------------------
# Render -- visible content (ANSI-stripped) and layout
# ---------------------------------------------------------------------------
def test_render_unfocused_visible_content() -> None:
    pp = NewProfilePicker(_profiles("Claude", "Aider", "Codex"))
    visible = _strip(pp.Render())
    # No help text when unfocused; profiles separated by " | " with each name
    # padded by a single space on either side.
    assert visible == "Profile\n\n Claude  |  Aider  |  Codex "


def test_render_focused_shows_help_text() -> None:
    pp = NewProfilePicker(_profiles("Claude", "Aider", "Codex"))
    pp.Focus()
    visible = _strip(pp.Render())
    assert visible == "Profile  ←/→ to change\n\n Claude  |  Aider  |  Codex "


def test_render_single_profile_no_help_even_when_focused() -> None:
    pp = NewProfilePicker(_profiles("Only"))
    pp.Focus()
    visible = _strip(pp.Render())
    # HasMultiple() is False, so help text is suppressed; lone profile, no divider.
    assert visible == "Profile\n\n Only "


def test_render_layout_three_lines() -> None:
    pp = NewProfilePicker(_profiles("A", "B"))
    lines = pp.Render().split("\n")
    assert len(lines) == 3  # label line, blank line, profile row
    assert _strip(lines[0]) == "Profile"
    assert _strip(lines[1]) == ""
    assert _strip(lines[2]) == " A  |  B "


# ---------------------------------------------------------------------------
# Render -- contract colours / attributes (SGR presence)
# ---------------------------------------------------------------------------
def test_render_label_is_bold_color_62() -> None:
    pp = NewProfilePicker(_profiles("A"))
    out = pp.Render()
    # The bold "Profile" label carries both the bold attribute and fg 62.
    m = re.match(r"\x1b\[([0-9;]*)mProfile\x1b\[0m", out)
    assert m is not None, "label is not the first styled run"
    codes = m.group(1).split(";")
    assert "1" in codes  # bold
    assert "38" in codes and "5" in codes and "62" in codes  # fg palette 62


def test_render_selected_profile_inverted_when_focused() -> None:
    pp = NewProfilePicker(_profiles("Sel", "Other"))
    pp.Focus()
    out = pp.Render()
    # Selected entry uses background 62 (and foreground 0 -> SGR 30).
    assert "48;5;62" in out
    # The currently-selected " Sel " run sits on the bg-62 escape.
    assert re.search(r"\x1b\[[0-9;]*48;5;62[0-9;]*m Sel \x1b\[0m", out) is not None


def test_render_selected_profile_plain_when_blurred() -> None:
    pp = NewProfilePicker(_profiles("Sel", "Other"))
    # Unfocused: the selected profile is plain text (no bg highlight).
    out = pp.Render()
    assert "48;5;62" not in out  # no inverted highlight anywhere
    # The selected " Sel " appears as unstyled text between styled runs.
    assert " Sel " in _strip(out)


def test_render_dim_dividers_and_unselected() -> None:
    pp = NewProfilePicker(_profiles("A", "B"))
    out = pp.Render()
    # Dim style (fg 240) is used for unselected profiles and the " | " divider.
    assert "38;5;240" in out
    assert re.search(r"\x1b\[[0-9;]*38;5;240[0-9;]*m \| \x1b\[0m", out) is not None
