"""Tests for ``claude_squad.ui.overlay.branch_picker``.

No ``branchPicker_test.go`` exists upstream, so these are authored fresh from
the Go reference (``ui/overlay/branchPicker.go``) and the component spec.

Per the porting ground rules, byte-identical SGR with Go is *not* the goal --
appearance parity is.  These tests therefore assert observable properties:
internal state transitions, ``(consumed, filter_changed)`` return tuples,
``visible_items``/``get_selected_branch`` semantics, and ANSI-stripped visible
render content (prefixes, the filter line, the block cursor, the windowing of
at most 5 items, and the no-trailing-newline contract).
"""

import ansi
import tea
from claude_squad.ui.overlay.branch_picker import (
    NEW_BRANCH_OPTION,
    BranchPicker,
    new_branch_picker,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _runes(s: str) -> tea.KeyMsg:
    return tea.KeyMsg(type=tea.KeyType.RUNES, runes=list(s), _str=s)


def _key(t: tea.KeyType, s: str) -> tea.KeyMsg:
    return tea.KeyMsg(type=t, _str=s)


def _stripped(out: str) -> str:
    return ansi.strip_ansi(out)


def _stripped_lines(out: str) -> list[str]:
    return _stripped(out).split("\n")


# ---------------------------------------------------------------------------
# Constants / constructor
# ---------------------------------------------------------------------------

def test_new_branch_option_constant():
    assert NEW_BRANCH_OPTION == "New branch (from HEAD)"


def test_constructor_defaults():
    bp = new_branch_picker()
    assert isinstance(bp, BranchPicker)
    assert bp.is_focused() is False
    assert bp.get_filter() == ""
    assert bp.get_filter_version() == 0
    # show_new_branch defaults to True -> the option is always visible.
    assert bp.visible_items() == [NEW_BRANCH_OPTION]
    # cursor 0 selects "New branch" -> empty string.
    assert bp.get_selected_branch() == ""


# ---------------------------------------------------------------------------
# Focus / blur
# ---------------------------------------------------------------------------

def test_focus_blur():
    bp = new_branch_picker()
    bp.focus()
    assert bp.is_focused() is True
    bp.blur()
    assert bp.is_focused() is False


def test_set_width_no_render_effect():
    bp = new_branch_picker()
    before = bp.render()
    bp.set_width(120)
    assert bp.render() == before


# ---------------------------------------------------------------------------
# Key handling -- arrows
# ---------------------------------------------------------------------------

def test_arrow_navigation_and_clamping():
    bp = new_branch_picker()
    bp.set_results(["a", "b"], 0)  # version 0 matches initial
    # items: [New branch, a, b]; cursor starts at 0.
    assert bp.visible_items() == [NEW_BRANCH_OPTION, "a", "b"]

    consumed, changed = bp.handle_key_press(_key(tea.KeyType.UP, "up"))
    assert (consumed, changed) == (True, False)
    assert bp.get_selected_branch() == ""  # still at 0, no wrap

    consumed, changed = bp.handle_key_press(_key(tea.KeyType.DOWN, "down"))
    assert (consumed, changed) == (True, False)
    assert bp.get_selected_branch() == "a"

    bp.handle_key_press(_key(tea.KeyType.DOWN, "down"))
    assert bp.get_selected_branch() == "b"

    # Down at end -> no movement (no wrap).
    bp.handle_key_press(_key(tea.KeyType.DOWN, "down"))
    assert bp.get_selected_branch() == "b"

    bp.handle_key_press(_key(tea.KeyType.UP, "up"))
    assert bp.get_selected_branch() == "a"


# ---------------------------------------------------------------------------
# Key handling -- text input / backspace / space
# ---------------------------------------------------------------------------

def test_rune_input_increments_version_and_changes_filter():
    bp = new_branch_picker()
    consumed, changed = bp.handle_key_press(_runes("fe"))
    assert (consumed, changed) == (True, True)
    assert bp.get_filter() == "fe"
    assert bp.get_filter_version() == 1


def test_space_appends_space():
    bp = new_branch_picker()
    consumed, changed = bp.handle_key_press(_key(tea.KeyType.SPACE, " "))
    assert (consumed, changed) == (True, True)
    assert bp.get_filter() == " "
    assert bp.get_filter_version() == 1


def test_backspace_on_nonempty():
    bp = new_branch_picker()
    bp.handle_key_press(_runes("abc"))
    assert bp.get_filter_version() == 1
    consumed, changed = bp.handle_key_press(_key(tea.KeyType.BACKSPACE, "backspace"))
    assert (consumed, changed) == (True, True)
    assert bp.get_filter() == "ab"
    assert bp.get_filter_version() == 2


def test_backspace_on_empty():
    bp = new_branch_picker()
    consumed, changed = bp.handle_key_press(_key(tea.KeyType.BACKSPACE, "backspace"))
    assert (consumed, changed) == (True, False)
    assert bp.get_filter() == ""
    assert bp.get_filter_version() == 0  # unchanged


def test_backspace_is_unicode_aware():
    bp = new_branch_picker()
    bp.handle_key_press(_runes("fé)"))  # 3 code points incl. accented char
    bp.handle_key_press(_key(tea.KeyType.BACKSPACE, "backspace"))
    assert bp.get_filter() == "fé"


def test_unknown_key_not_consumed():
    bp = new_branch_picker()
    consumed, changed = bp.handle_key_press(_key(tea.KeyType.ENTER, "enter"))
    assert (consumed, changed) == (False, False)


# ---------------------------------------------------------------------------
# set_results -- staleness, new-branch logic, cursor clamp
# ---------------------------------------------------------------------------

def test_set_results_stale_ignored():
    bp = new_branch_picker()
    bp.handle_key_press(_runes("x"))  # version -> 1
    bp.set_results(["x-branch"], 0)  # stale (0 != 1)
    assert bp.visible_items() == [NEW_BRANCH_OPTION]  # results not stored


def test_set_results_accepted():
    bp = new_branch_picker()
    bp.handle_key_press(_runes("x"))  # version -> 1
    bp.set_results(["x-branch", "x-other"], 1)
    assert bp.visible_items() == [NEW_BRANCH_OPTION, "x-branch", "x-other"]


def test_new_branch_hidden_on_empty_filter_stays_shown():
    bp = new_branch_picker()
    bp.set_results(["main", "dev"], 0)  # empty filter, version 0
    # Empty filter never hides the option.
    assert bp.visible_items() == [NEW_BRANCH_OPTION, "main", "dev"]


def test_new_branch_shown_when_no_exact_match():
    bp = new_branch_picker()
    bp.handle_key_press(_runes("feat"))  # version 1
    bp.set_results(["feature", "feat-x"], 1)
    assert bp.visible_items()[0] == NEW_BRANCH_OPTION


def test_new_branch_hidden_on_exact_match():
    bp = new_branch_picker()
    for ch in "feature":
        bp.handle_key_press(_runes(ch))
    bp.set_results(["feature", "feature-2"], bp.get_filter_version())
    assert bp.visible_items() == ["feature", "feature-2"]


def test_new_branch_hidden_on_case_insensitive_match():
    bp = new_branch_picker()
    for ch in "Feature":
        bp.handle_key_press(_runes(ch))
    bp.set_results(["feature"], bp.get_filter_version())
    assert bp.visible_items() == ["feature"]


def test_cursor_clamped_down_on_shrunk_results():
    bp = new_branch_picker()
    bp.set_results(["a", "b", "c", "d", "e"], 0)
    bp._cursor = 5  # last item index
    # New (matching-version) results with fewer items.
    bp.handle_key_press(_runes("z"))  # version 1
    bp.set_results(["only"], 1)
    # items: [New branch, only] -> len 2 -> clamp to 1.
    assert bp._cursor == 1


def test_cursor_stays_zero_when_no_items():
    bp = new_branch_picker()
    bp._cursor = 3
    bp._show_new_branch = False  # force possibility of empty
    bp.handle_key_press(_runes("nomatch"))  # version 1
    bp.set_results([], 1)  # empty results, and exact-match logic re-enables option
    # Empty filter? no -> filter is "nomatch", no branches -> show_new_branch True again
    # items -> [New branch] -> len 1 -> cursor clamps to 0.
    assert bp._cursor == 0


# ---------------------------------------------------------------------------
# visible_items / get_selected_branch
# ---------------------------------------------------------------------------

def test_visible_items_with_new_branch():
    bp = new_branch_picker()
    bp.set_results(["a", "b"], 0)
    assert bp.visible_items() == [NEW_BRANCH_OPTION, "a", "b"]


def test_visible_items_without_new_branch():
    bp = new_branch_picker()
    bp._show_new_branch = False
    bp._results = ["a", "b"]
    assert bp.visible_items() == ["a", "b"]


def test_visible_items_empty():
    bp = new_branch_picker()
    bp._show_new_branch = False
    bp._results = []
    assert bp.visible_items() == []


def test_get_selected_branch_new_branch():
    bp = new_branch_picker()
    bp.set_results(["main"], 0)
    bp._cursor = 0
    assert bp.get_selected_branch() == ""


def test_get_selected_branch_actual():
    bp = new_branch_picker()
    bp.set_results(["main"], 0)
    bp._cursor = 1
    assert bp.get_selected_branch() == "main"


def test_get_selected_branch_out_of_bounds():
    bp = new_branch_picker()
    bp._cursor = 99
    assert bp.get_selected_branch() == ""
    bp._cursor = -1
    assert bp.get_selected_branch() == ""


# ---------------------------------------------------------------------------
# Render -- header
# ---------------------------------------------------------------------------

def test_render_header_focused_shows_block_cursor():
    bp = new_branch_picker()
    bp.focus()
    bp.handle_key_press(_runes("feat"))
    out = bp.render()
    first = _stripped_lines(out)[0]
    assert first == "Branch (filter: feat█)"


def test_render_header_blurred_with_filter_dim():
    bp = new_branch_picker()
    bp.handle_key_press(_runes("feat"))  # not focused
    out = bp.render()
    first = _stripped_lines(out)[0]
    # Blurred + non-empty filter: shown with closing paren, no block cursor.
    assert first == "Branch (filter: feat)"
    assert "█" not in first


def test_render_header_blurred_empty_filter_no_filter_text():
    bp = new_branch_picker()
    out = bp.render()
    first = _stripped_lines(out)[0]
    assert first == "Branch"


def test_render_has_blank_line_after_header():
    bp = new_branch_picker()
    lines = _stripped_lines(bp.render())
    # "Branch", "", then items -> second line is blank (the "\n\n").
    assert lines[0] == "Branch"
    assert lines[1] == ""


# ---------------------------------------------------------------------------
# Render -- list body
# ---------------------------------------------------------------------------

def test_render_no_matching_branches():
    bp = new_branch_picker()
    bp._show_new_branch = False
    bp._results = []
    out = bp.render()
    assert _stripped_lines(out)[-1] == "  No matching branches"


def test_render_focused_selected_prefix_and_unselected():
    bp = new_branch_picker()
    bp.focus()
    bp.set_results(["a", "b"], 0)
    # cursor 0 selects "New branch (from HEAD)".
    lines = _stripped_lines(bp.render())
    # Body lines after the header + blank line.
    body = lines[2:]
    assert body[0] == "> " + NEW_BRANCH_OPTION  # focused selected -> "> "
    assert body[1] == "  a"
    assert body[2] == "  b"


def test_render_unfocused_selected_no_arrow_prefix():
    bp = new_branch_picker()
    bp.set_results(["a", "b"], 0)  # not focused
    lines = _stripped_lines(bp.render())
    body = lines[2:]
    # Unfocused selected item: "  " prefix, no "> ".
    assert body[0] == "  " + NEW_BRANCH_OPTION
    assert body[1] == "  a"


def test_render_windows_at_most_five_items():
    bp = new_branch_picker()
    bp.focus()
    bp.set_results([f"b{i}" for i in range(10)], 0)  # 10 + New branch = 11 items
    out = bp.render()
    body = [ln for ln in _stripped_lines(out)[2:] if ln != ""]
    assert len(body) == 5  # windowed to max 5


def test_render_window_slides_to_keep_cursor_visible():
    bp = new_branch_picker()
    bp.focus()
    bp.set_results([f"b{i}" for i in range(10)], 0)
    # Move cursor to index 8 (a "b" item). With maxVisible=5 and cursor>=5,
    # start = cursor-4 = 4, end = 9 -> the selected line is the last shown.
    bp._cursor = 8
    body = [ln for ln in _stripped_lines(bp.render())[2:] if ln != ""]
    assert len(body) == 5
    assert body[-1].startswith("> ")  # the selected item is visible (last)


def test_render_no_trailing_newline():
    bp = new_branch_picker()
    bp.set_results(["a"], 0)
    out = bp.render()
    assert not out.endswith("\n")


def test_render_newlines_between_items_only():
    bp = new_branch_picker()
    bp.set_results(["a", "b"], 0)
    out = bp.render()
    # Single trailing item must not have a following "\n".
    assert not out.endswith("\n")
    # The body should contain newlines separating the 3 items.
    assert _stripped(out).count("\n") >= 3  # 2 header newlines + 2 between 3 items
