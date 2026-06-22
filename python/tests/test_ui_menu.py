"""Tests for ``claude_squad.ui.menu`` (port of ``ui/menu.go``).

There is no ``ui/menu_test.go`` in the Go tree (the spec notes the menu is
tested indirectly via ``app_test.go``).  These tests therefore implement the
spec's "Recommended Test Cases" list and lock in *appearance parity* with the
Go oracle rather than byte-identical ANSI: assertions are on ANSI-stripped
visible content, group/separator placement, ``lipgloss`` dimensions, and the
state/option transitions.

The expected per-state content strings were captured directly from the Go
oracle (``ui/menu.go`` ``Menu.String()`` ANSI-stripped) -- e.g. the DEFAULT
line ``"n new • D kill │ ↵/o open • p push branch • c checkout │ tab switch
tab • ? help • q quit"`` and the deliberately quirky DIFFTAB separator
placement (``"... • ? help │ q quit"``), which the faithful port of the
hardcoded group boundaries reproduces exactly.
"""

from __future__ import annotations

import re
import time

import lipgloss
import pytest

from claude_squad import keys
from claude_squad.session import Instance, Status
from claude_squad.ui import menu


_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _strip(s: str) -> str:
    """Strip SGR escape sequences (appearance-parity helper)."""
    return _ANSI_RE.sub("", s)


def _content(m: menu.Menu) -> str:
    """The menu's single-line visible content, ANSI-stripped and trimmed."""
    return _strip(m.view()).strip()


def _make_instance(status: Status) -> Instance:
    """A bare Instance with just ``.Status`` set (the only field the menu reads)."""
    inst = Instance.__new__(Instance)
    inst.Status = status
    return inst


# ---------------------------------------------------------------------------
# Constructor / defaults
# ---------------------------------------------------------------------------


def test_new_menu_defaults():
    """NewMenu creates a menu with the correct defaults (StateEmpty, no key)."""
    m = menu.NewMenu()
    assert m.state == menu.StateEmpty
    assert int(m.state) == 1  # contract value
    assert m.options is menu.default_menu_options
    assert [int(o) for o in m.options] == [
        int(keys.KeyNew),
        int(keys.KeyPrompt),
        int(keys.KeyHelp),
        int(keys.KeyQuit),
    ]
    assert m.active_tab == 0
    assert m.key_down == -1
    assert m.width == 0 and m.height == 0
    assert m.instance is None


def test_state_enum_contract_values():
    """Menu state enum integers are the exact wire contract."""
    assert int(menu.StateDefault) == 0
    assert int(menu.StateEmpty) == 1
    assert int(menu.StateNewInstance) == 2
    assert int(menu.StatePrompt) == 3


def test_tab_index_contract_values():
    """Tab index constants match the contract (Preview=0, Diff=1, Terminal=2)."""
    assert menu.PreviewTab == 0
    assert menu.DiffTab == 1
    assert menu.TerminalTab == 2


# ---------------------------------------------------------------------------
# SetState / updateOptions per state
# ---------------------------------------------------------------------------


def test_set_state_new_instance_and_prompt_options():
    """SetState(NewInstance/Prompt) -> only KeySubmitName."""
    m = menu.NewMenu()
    m.set_state(menu.StateNewInstance)
    assert m.options == [keys.KeySubmitName]
    m.set_state(menu.StatePrompt)
    assert m.options == [keys.KeySubmitName]


def test_set_state_empty_options():
    """SetState(Empty) -> the default menu options."""
    m = menu.NewMenu()
    m.set_state(menu.StateEmpty)
    assert m.options is menu.default_menu_options


def test_default_state_without_instance_uses_default_options():
    """StateDefault with no instance falls back to the default options."""
    m = menu.NewMenu()
    m.set_state(menu.StateDefault)  # instance is None
    assert m.options is menu.default_menu_options


# ---------------------------------------------------------------------------
# SetInstance state transitions
# ---------------------------------------------------------------------------


def test_set_instance_sets_default_state():
    """SetInstance(non-nil) from a non-special state -> StateDefault."""
    m = menu.NewMenu()
    m.set_instance(_make_instance(Status.Running))
    assert m.state == menu.StateDefault


def test_set_instance_none_sets_empty_state():
    """SetInstance(None) from a non-special state -> StateEmpty."""
    m = menu.NewMenu()
    m.set_instance(_make_instance(Status.Running))
    m.set_instance(None)
    assert m.state == menu.StateEmpty


def test_set_instance_preserves_special_states():
    """SetInstance must NOT overwrite StateNewInstance / StatePrompt."""
    for special in (menu.StateNewInstance, menu.StatePrompt):
        m = menu.NewMenu()
        m.set_state(special)
        m.set_instance(_make_instance(Status.Running))
        assert m.state == special  # unchanged
        m.set_instance(None)
        assert m.state == special  # still unchanged


# ---------------------------------------------------------------------------
# addInstanceOptions: status- and tab-dependent options
# ---------------------------------------------------------------------------


def test_loading_instance_minimal_options():
    """A Loading instance gets only [New, Help, Quit]."""
    m = menu.NewMenu()
    m.set_instance(_make_instance(Status.Loading))
    assert [int(o) for o in m.options] == [
        int(keys.KeyNew),
        int(keys.KeyHelp),
        int(keys.KeyQuit),
    ]


def test_running_instance_includes_checkout():
    """A running instance's action group uses KeyCheckout (not Resume)."""
    m = menu.NewMenu()
    m.set_instance(_make_instance(Status.Running))
    assert keys.KeyCheckout in m.options
    assert keys.KeyResume not in m.options


def test_paused_instance_includes_resume():
    """A paused instance's action group uses KeyResume (not Checkout)."""
    m = menu.NewMenu()
    m.set_instance(_make_instance(Status.Paused))
    assert keys.KeyResume in m.options
    assert keys.KeyCheckout not in m.options


@pytest.mark.parametrize("tab", [menu.DiffTab, menu.TerminalTab])
def test_shift_up_present_on_diff_and_terminal_tabs(tab):
    """SetActiveTab(Diff|Terminal) adds KeyShiftUp to the action group."""
    m = menu.NewMenu()
    m.set_instance(_make_instance(Status.Running))
    m.set_active_tab(tab)
    assert keys.KeyShiftUp in m.options


def test_shift_up_absent_on_preview_tab():
    """SetActiveTab(Preview) does not add KeyShiftUp."""
    m = menu.NewMenu()
    m.set_instance(_make_instance(Status.Running))
    m.set_active_tab(menu.PreviewTab)
    assert keys.KeyShiftUp not in m.options


# ---------------------------------------------------------------------------
# Rendered content parity with the Go oracle (ANSI-stripped)
# ---------------------------------------------------------------------------


def test_render_empty_state_content():
    """StateEmpty renders the default 4 options with a group break at '?'."""
    m = menu.NewMenu()
    m.set_size(120, 1)
    assert _content(m) == "n new • N new with prompt │ ? help • q quit"


def test_render_default_state_content():
    """StateDefault (running) content matches the Go oracle exactly."""
    m = menu.NewMenu()
    m.set_size(120, 1)
    m.set_instance(_make_instance(Status.Running))
    assert _content(m) == (
        "n new • D kill │ ↵/o open • p push branch • c checkout "
        "│ tab switch tab • ? help • q quit"
    )


def test_render_paused_state_content():
    """Paused content swaps checkout->resume; matches the Go oracle."""
    m = menu.NewMenu()
    m.set_size(120, 1)
    m.set_instance(_make_instance(Status.Paused))
    assert _content(m) == (
        "n new • D kill │ ↵/o open • p push branch • r resume "
        "│ tab switch tab • ? help • q quit"
    )


def test_render_diff_tab_content_quirky_separators():
    """DiffTab adds shift+↑; the hardcoded group boundaries shift the bars.

    The Go oracle yields a group bar before 'q quit' (``? help │ q quit``)
    rather than a bullet, because ``addInstanceOptions`` grew the action group
    but ``String()`` keeps the static {6,8} system-group boundary.  The
    faithful port reproduces this exactly.
    """
    m = menu.NewMenu()
    m.set_size(120, 1)
    m.set_instance(_make_instance(Status.Running))
    m.set_active_tab(menu.DiffTab)
    assert _content(m) == (
        "n new • D kill │ ↵/o open • p push branch • c checkout "
        "│ shift+↑ scroll • tab switch tab • ? help │ q quit"
    )


def test_render_loading_state_content():
    """Loading content is the minimal three-item line."""
    m = menu.NewMenu()
    m.set_size(120, 1)
    m.set_instance(_make_instance(Status.Loading))
    assert _content(m) == "n new • ? help │ q quit"


def test_render_dimensions_match_set_size():
    """View() is padded/centred to exactly width x height (lipgloss.Place)."""
    m = menu.NewMenu()
    m.set_size(100, 3)
    out = m.view()
    assert lipgloss.height(out) == 3
    assert lipgloss.width(out) == 100


# ---------------------------------------------------------------------------
# Keydown highlight (the 500ms machinery)
# ---------------------------------------------------------------------------


def test_keydown_underlines_pressed_key():
    """A pressed key is rendered with an underline SGR; others are not."""
    m = menu.NewMenu()
    m.set_size(120, 1)
    plain = m.view()
    m.keydown(keys.KeyNew)
    underlined = m.view()
    # The pressed-key render must differ (underline added), and at least one
    # SGR sequence must carry the underline attribute (code 4).
    assert underlined != plain
    assert re.search(r"\x1b\[(?:[0-9;]*;)?4(?:[;m])", underlined)
    # Visible content is unchanged by the underline styling.
    assert _strip(underlined).strip() == _strip(plain).strip()


def test_clear_keydown_removes_highlight():
    """ClearKeydown resets key_down to the -1 sentinel and removes underline."""
    m = menu.NewMenu()
    m.set_size(120, 1)
    plain = m.view()
    m.keydown(keys.KeyNew)
    m.clear_keydown()
    assert m.key_down == -1
    assert m.view() == plain


def test_update_clears_highlight_on_keyup_msg():
    """update(MenuKeyupMsg) clears the highlight; returns (self, None)."""
    m = menu.NewMenu()
    m.keydown(keys.KeyNew)
    assert m.key_down == int(keys.KeyNew)
    returned, cmd = m.update(menu.MenuKeyupMsg())
    assert returned is m
    assert cmd is None
    assert m.key_down == -1


def test_update_ignores_other_messages():
    """update() leaves the highlight alone for non-keyup messages."""
    m = menu.NewMenu()
    m.keydown(keys.KeyNew)
    returned, cmd = m.update(object())
    assert returned is m
    assert cmd is None
    assert m.key_down == int(keys.KeyNew)  # unchanged


def test_keydown_callback_sets_highlight_and_returns_keyup_after_delay():
    """keydown_callback sets the highlight and its Cmd sleeps then emits keyup."""
    m = menu.NewMenu()
    cmd = m.keydown_callback(keys.KeyQuit)
    # Highlight is applied immediately (before the Cmd runs).
    assert m.key_down == int(keys.KeyQuit)
    assert callable(cmd)
    start = time.monotonic()
    msg = cmd()
    elapsed = time.monotonic() - start
    assert isinstance(msg, menu.MenuKeyupMsg)
    # Slept ~HIGHLIGHT_DURATION (500ms); allow scheduling slop.
    assert elapsed >= menu.HIGHLIGHT_DURATION - 0.05


def test_highlight_duration_is_500ms():
    """The highlight duration constant is 0.5s (500ms), per the contract."""
    assert menu.HIGHLIGHT_DURATION == 0.5
