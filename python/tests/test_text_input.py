"""Tests for ``claude_squad.ui.overlay.text_input`` (TextInputOverlay).

No ``textInput_test.go`` exists upstream, so these are authored fresh.  The
render-dimension and stripped-content expectations below were captured from the
Go reference implementation (``ui/overlay/textInput.go``) via an oracle harness
run against the live oracle (a temporary ``TestTIOracle`` in
``ui/overlay/``):

    source .../goenv.sh && cd claude-squad
    go test ./ui/overlay/ -run TestTIOracle -v

For ``NewTextInputOverlay("My Title", "init")`` with ``SetSize(60, 5)`` the Go
``View()`` produces a 15-line rounded box, every line ``lipgloss.Width == 60``,
with (among others) these exact stripped lines::

    ╭──────────────────────────────────────────────────────────╮
    │  My Title                                                │
    │  init                                                    │
    │   Enter                                                  │
    ╰──────────────────────────────────────────────────────────╯

For ``NewTextInputOverlayWithBranchPicker("T", "", [a, b])`` (two profiles) with
``SetSize(60, 4)`` the Go ``View()`` produces a 26-line box, every line width
60, ordered profile picker -> divider -> title -> textarea -> divider -> branch
picker -> divider -> enter button.

Per the porting ground rules, byte-identical SGR with Go is *not* the goal --
appearance parity is.  These tests therefore assert observable properties:
ANSI-stripped visible content, ``ansi.printable_width`` per line, line counts,
element ordering, and the (pure-Python) state-machine behaviour of
``HandleKeyPress`` (focus cycling, return values, ``Submitted`` / ``Canceled``
flags, callback firing, branch-filter propagation).
"""

import ansi
import tea

from claude_squad.config import Profile
from claude_squad.ui.overlay.text_input import (
    NewTextInputOverlay,
    NewTextInputOverlayWithBranchPicker,
    TextInputOverlay,
    newTextarea,
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _key(kt: "tea.KeyType") -> "tea.KeyMsg":
    return tea.KeyMsg(type=kt, _str="")


def _runes(s: str) -> "tea.KeyMsg":
    return tea.KeyMsg(type=tea.KeyType.RUNES, runes=list(s), _str=s)


def _stripped_lines(out: str) -> list[str]:
    return [ansi.strip_ansi(line) for line in out.split("\n")]


def _widths(out: str) -> list[int]:
    return [ansi.printable_width(line) for line in out.split("\n")]


def _two_profiles() -> list[Profile]:
    return [Profile(name="a", program="pa"), Profile(name="b", program="pb")]


# ---------------------------------------------------------------------------
# newTextarea config
# ---------------------------------------------------------------------------


def test_new_textarea_config():
    ti = newTextarea("hello")
    assert ti.show_line_numbers is False
    assert ti.prompt == ""
    assert ti.char_limit == 0
    assert ti.max_height == 0
    assert ti.value() == "hello"
    # CursorLine replaced with a blank lipgloss style (no highlight); the
    # important observable is that it exists and is a Style.
    assert ti.focused_style.cursor_line is not None


def test_new_textarea_empty_value():
    ti = newTextarea("")
    assert ti.value() == ""


# ---------------------------------------------------------------------------
# construction / numStops
# ---------------------------------------------------------------------------


def test_basic_overlay_num_stops_two():
    o = NewTextInputOverlay("My Title", "init")
    assert o.numStops == 2
    assert o.profilePicker is None
    assert o.branchPicker is None
    assert o.Title == "My Title"
    assert o.GetValue() == "init"
    assert o.FocusIndex == 0
    assert o.Submitted is False
    assert o.Canceled is False
    assert o.isTextarea() is True
    assert o.isEnterButton() is False


def test_branch_picker_zero_profiles_num_stops_three():
    o = NewTextInputOverlayWithBranchPicker("T", "", [])
    assert o.numStops == 3
    assert o.profilePicker is None
    assert o.branchPicker is not None
    # focus index 0 -> textarea (no profile picker)
    assert o.isTextarea() is True
    assert o.isBranchPicker() is False


def test_branch_picker_single_profile_num_stops_three():
    # A single profile means HasMultiple() is False, so the profile picker is
    # effectively hidden as a focus stop: numStops stays 3 and index 0 is the
    # textarea.
    o = NewTextInputOverlayWithBranchPicker(
        "T", "", [Profile(name="solo", program="claude")]
    )
    assert o.numStops == 3
    assert o.profilePicker is not None
    assert o.isProfilePicker() is False
    assert o.isTextarea() is True


def test_branch_picker_multiple_profiles_num_stops_four():
    o = NewTextInputOverlayWithBranchPicker("T", "", _two_profiles())
    assert o.numStops == 4
    assert o.profilePicker is not None
    assert o.branchPicker is not None
    # focus index 0 -> profile picker
    assert o.isProfilePicker() is True
    assert o.isTextarea() is False
    assert o.GetSelectedProgram() == "pa"


# ---------------------------------------------------------------------------
# focus-stop predicates across the index range
# ---------------------------------------------------------------------------


def test_focus_predicates_num_stops_four():
    o = NewTextInputOverlayWithBranchPicker("T", "", _two_profiles())
    # 0 = profile picker, 1 = textarea, 2 = branch picker, 3 = enter button
    o.setFocusIndex(0)
    assert (o.isProfilePicker(), o.isTextarea(), o.isBranchPicker(), o.isEnterButton()) == (
        True,
        False,
        False,
        False,
    )
    o.setFocusIndex(1)
    assert (o.isProfilePicker(), o.isTextarea(), o.isBranchPicker(), o.isEnterButton()) == (
        False,
        True,
        False,
        False,
    )
    o.setFocusIndex(2)
    assert (o.isProfilePicker(), o.isTextarea(), o.isBranchPicker(), o.isEnterButton()) == (
        False,
        False,
        True,
        False,
    )
    o.setFocusIndex(3)
    assert (o.isProfilePicker(), o.isTextarea(), o.isBranchPicker(), o.isEnterButton()) == (
        False,
        False,
        False,
        True,
    )


def test_focus_predicates_num_stops_three():
    o = NewTextInputOverlayWithBranchPicker("T", "", [])
    # 0 = textarea, 1 = branch picker, 2 = enter button
    o.setFocusIndex(0)
    assert o.isTextarea() and not o.isBranchPicker() and not o.isEnterButton()
    o.setFocusIndex(1)
    assert o.isBranchPicker() and not o.isTextarea() and not o.isEnterButton()
    o.setFocusIndex(2)
    assert o.isEnterButton() and not o.isBranchPicker()


# ---------------------------------------------------------------------------
# focus state synchronisation
# ---------------------------------------------------------------------------


def test_update_focus_state_syncs_components():
    o = NewTextInputOverlayWithBranchPicker("T", "", _two_profiles())
    # index 0 -> profile picker focused, textarea + branch blurred
    o.setFocusIndex(0)
    assert o.profilePicker.focused is True
    assert o.branchPicker.is_focused() is False
    # index 1 -> textarea focused
    o.setFocusIndex(1)
    assert o.profilePicker.focused is False
    assert o.branchPicker.is_focused() is False
    # index 2 -> branch picker focused
    o.setFocusIndex(2)
    assert o.branchPicker.is_focused() is True
    assert o.profilePicker.focused is False


# ---------------------------------------------------------------------------
# Tab / Shift-Tab cycling
# ---------------------------------------------------------------------------


def test_tab_cycles_forward():
    o = NewTextInputOverlayWithBranchPicker("T", "", _two_profiles())
    seen = []
    for _ in range(5):
        seen.append(o.FocusIndex)
        close, fc = o.HandleKeyPress(_key(tea.KeyType.TAB))
        assert close is False and fc is False
    assert seen == [0, 1, 2, 3, 0]


def test_shift_tab_cycles_backward_with_wrap():
    o = NewTextInputOverlayWithBranchPicker("T", "", _two_profiles())
    assert o.FocusIndex == 0
    o.HandleKeyPress(_key(tea.KeyType.SHIFT_TAB))
    assert o.FocusIndex == 3  # wrap-around (negative mod handled)
    o.HandleKeyPress(_key(tea.KeyType.SHIFT_TAB))
    assert o.FocusIndex == 2


def test_tab_cycle_basic_overlay():
    o = NewTextInputOverlay("x", "")
    assert o.FocusIndex == 0
    o.HandleKeyPress(_key(tea.KeyType.TAB))
    assert o.FocusIndex == 1  # enter button
    o.HandleKeyPress(_key(tea.KeyType.TAB))
    assert o.FocusIndex == 0  # wrap to textarea


# ---------------------------------------------------------------------------
# Esc / Enter behaviours
# ---------------------------------------------------------------------------


def test_esc_cancels_and_closes():
    o = NewTextInputOverlay("x", "")
    close, fc = o.HandleKeyPress(_key(tea.KeyType.ESC))
    assert close is True
    assert fc is False
    assert o.Canceled is True
    assert o.IsCanceled() is True
    assert o.Submitted is False


def test_enter_on_button_submits_and_fires_callback():
    fired = []
    o = NewTextInputOverlay("x", "")
    o.SetOnSubmit(lambda: fired.append(True))
    o.setFocusIndex(1)  # enter button
    close, fc = o.HandleKeyPress(_key(tea.KeyType.ENTER))
    assert close is True
    assert fc is False
    assert o.Submitted is True
    assert o.IsSubmitted() is True
    assert fired == [True]


def test_enter_on_button_without_callback_is_safe():
    o = NewTextInputOverlay("x", "")
    o.setFocusIndex(1)
    close, _ = o.HandleKeyPress(_key(tea.KeyType.ENTER))
    assert close is True
    assert o.Submitted is True


def test_enter_on_branch_picker_advances_to_enter_button():
    o = NewTextInputOverlayWithBranchPicker("x", "", [])
    o.setFocusIndex(1)  # branch picker (numStops 3)
    assert o.isBranchPicker()
    close, fc = o.HandleKeyPress(_key(tea.KeyType.ENTER))
    assert close is False and fc is False
    assert o.FocusIndex == 2  # enter button = numStops - 1


def test_enter_on_profile_picker_advances():
    o = NewTextInputOverlayWithBranchPicker("x", "", _two_profiles())
    assert o.isProfilePicker()
    close, fc = o.HandleKeyPress(_key(tea.KeyType.ENTER))
    assert close is False and fc is False
    assert o.FocusIndex == 1  # textarea


def test_enter_on_textarea_passes_through():
    o = NewTextInputOverlay("x", "")
    assert o.isTextarea()
    close, fc = o.HandleKeyPress(_key(tea.KeyType.ENTER))
    assert close is False and fc is False
    # textarea should now contain a newline
    assert "\n" in o.GetValue()


# ---------------------------------------------------------------------------
# textarea / profile / branch delegation (default case)
# ---------------------------------------------------------------------------


def test_textarea_captures_typed_runes():
    o = NewTextInputOverlay("x", "")
    o.HandleKeyPress(_runes("hi"))
    assert o.GetValue() == "hi"


def test_profile_picker_left_right_changes_selection():
    o = NewTextInputOverlayWithBranchPicker("x", "", _two_profiles())
    assert o.isProfilePicker()
    assert o.GetSelectedProgram() == "pa"
    o.HandleKeyPress(_key(tea.KeyType.RIGHT))
    assert o.GetSelectedProgram() == "pb"
    o.HandleKeyPress(_key(tea.KeyType.LEFT))
    assert o.GetSelectedProgram() == "pa"


def test_profile_picker_ignores_non_arrow_keys():
    o = NewTextInputOverlayWithBranchPicker("x", "", _two_profiles())
    o.HandleKeyPress(_runes("z"))  # ignored when on profile picker
    assert o.GetSelectedProgram() == "pa"
    assert o.GetValue() == ""  # not sent to textarea


def test_branch_filter_propagation():
    o = NewTextInputOverlayWithBranchPicker("x", "", [])
    o.setFocusIndex(1)  # branch picker
    v0 = o.BranchFilterVersion()
    close, fc = o.HandleKeyPress(_runes("m"))
    assert close is False
    assert fc is True
    assert o.BranchFilterVersion() == v0 + 1
    assert o.BranchFilter() == "m"


# ---------------------------------------------------------------------------
# branch results / selection
# ---------------------------------------------------------------------------


def test_set_branch_results_accepts_matching_version():
    o = NewTextInputOverlayWithBranchPicker("x", "", [])
    o.setFocusIndex(1)
    o.HandleKeyPress(_runes("m"))
    version = o.BranchFilterVersion()
    o.SetBranchResults(["main", "master"], version)
    # cursor 0 is the "New branch" option -> empty string
    assert o.GetSelectedBranch() == ""


def test_set_branch_results_rejects_stale_version():
    o = NewTextInputOverlayWithBranchPicker("x", "", [])
    o.setFocusIndex(1)
    o.HandleKeyPress(_runes("m"))
    stale = o.BranchFilterVersion() - 1
    o.SetBranchResults(["should-not-apply"], stale)
    assert o.GetSelectedBranch() == ""  # nothing applied; still on New branch


def test_branch_getters_default_when_no_branch_picker():
    o = NewTextInputOverlay("x", "")
    assert o.GetSelectedBranch() == ""
    assert o.BranchFilterVersion() == 0
    assert o.BranchFilter() == ""
    o.SetBranchResults(["x"], 0)  # no-op, must not raise


def test_program_default_when_no_profile_picker():
    o = NewTextInputOverlay("x", "")
    assert o.GetSelectedProgram() == ""


# ---------------------------------------------------------------------------
# rendering (dimensions / content / element order; oracle-anchored)
# ---------------------------------------------------------------------------


def test_render_basic_dimensions_and_content():
    o = NewTextInputOverlay("My Title", "init")
    o.SetSize(60, 5)
    out = o.View()
    lines = _stripped_lines(out)
    widths = _widths(out)
    # Oracle: 15 lines, every line width 60.
    assert len(lines) == 15
    assert all(w == 60 for w in widths), widths
    # rounded border corners
    assert lines[0].startswith("╭") and lines[0].endswith("╮")
    assert lines[-1].startswith("╰") and lines[-1].endswith("╯")
    # title, value, and the Enter button label are visible
    assert any("My Title" in line for line in lines)
    assert any("init" in line for line in lines)
    assert any("Enter" in line for line in lines)


def test_render_full_composition_order():
    o = NewTextInputOverlayWithBranchPicker("T", "", _two_profiles())
    o.SetSize(60, 4)
    out = o.View()
    lines = _stripped_lines(out)
    widths = _widths(out)
    # Oracle: 26 lines, every line width 60.
    assert len(lines) == 26
    assert all(w == 60 for w in widths), widths

    # Element order: Profile -> Title -> Branch -> Enter (top to bottom).
    def first_index(token: str) -> int:
        for i, line in enumerate(lines):
            if token in line:
                return i
        raise AssertionError(f"token {token!r} not found in {lines}")

    i_profile = first_index("Profile")
    i_title = first_index("T ")  # title "T" rendered with trailing pad
    i_branch = first_index("Branch")
    i_enter = first_index("Enter")
    assert i_profile < i_title < i_branch < i_enter
    # profiles row and the "New branch" default option are visible
    assert any("a  |  b" in line for line in lines)
    assert any("New branch (from HEAD)" in line for line in lines)


def test_render_divider_count():
    # With both pickers there are three dividers (after profile, after
    # textarea, before enter button).
    o = NewTextInputOverlayWithBranchPicker("T", "", _two_profiles())
    o.SetSize(60, 4)
    lines = _stripped_lines(o.View())
    divider_lines = [line for line in lines if "─" in line and "╭" not in line and "╰" not in line]
    assert len(divider_lines) == 3


def test_render_inner_width_clamped_min_one():
    # width - 6 would be negative; clamp to 1 and still render without error.
    o = NewTextInputOverlay("x", "y")
    o.SetSize(3, 2)
    out = o.View()
    assert out  # non-empty; no exception


def test_render_button_focus_changes_output():
    # The Enter button changes styling when focused; the visible text is the
    # same but the SGR differs, so the raw bytes must differ.
    o = NewTextInputOverlay("x", "")
    o.SetSize(60, 3)
    o.setFocusIndex(0)  # textarea focused, button unfocused
    unfocused = o.View()
    o.setFocusIndex(1)  # enter button focused
    focused = o.View()
    assert unfocused != focused
    # both still contain the literal " Enter " label content
    assert any("Enter" in line for line in _stripped_lines(focused))


# ---------------------------------------------------------------------------
# bubbletea model interface bits
# ---------------------------------------------------------------------------


def test_init_returns_blink_cmd():
    o = NewTextInputOverlay("x", "")
    cmd = o.Init()
    assert cmd is not None


def test_view_delegates_to_render():
    o = NewTextInputOverlay("x", "y")
    o.SetSize(40, 3)
    assert o.View() == o.Render()


# ---------------------------------------------------------------------------
# snake_case aliases parity
# ---------------------------------------------------------------------------


def test_snake_case_aliases_present():
    o = NewTextInputOverlay("x", "y")
    o.SetSize(40, 3)
    assert o.get_value() == o.GetValue()
    assert o.is_textarea() == o.isTextarea()
    assert o.is_enter_button() == o.isEnterButton()
    assert o.render() == o.Render()
    assert o.view() == o.View()
    assert o.is_submitted() == o.IsSubmitted()
    assert o.is_canceled() == o.IsCanceled()
