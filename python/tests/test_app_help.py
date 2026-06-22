"""Tests for ``claude_squad.app.help`` (port of ``app/help.go``).

Covers the bitmask flag values (persisted -- must be exact), the rendered
content of each help screen (exact strings/layout matching the Go oracle), the
``help_start`` factory, the ``helpText`` protocol, and the
``show_help_screen`` / ``handle_help_state`` lifecycle (always-show vs
already-seen, callback timing, state transitions).
"""

import re

import pytest

import tea
from claude_squad import session
from claude_squad.app import help as helpmod
from claude_squad.config.state import State as AppState

_ANSI = re.compile("\x1b\\[[0-9;]*m")


def _strip(s: str) -> str:
    return _ANSI.sub("", s)


def _make_instance(branch: str = "feature/x", program: str = "claude") -> "session.Instance":
    inst = session.Instance()
    inst.Branch = branch
    inst.Program = program
    return inst


# ---------------------------------------------------------------------------
# Bitmask flag values (persisted -- exact bit positions)
# ---------------------------------------------------------------------------


def test_masks_are_exact_and_unique():
    assert helpmod.helpTypeGeneral().mask() == 1
    assert helpmod.helpTypeInstanceStart(_make_instance()).mask() == 2
    assert helpmod.helpTypeInstanceAttach().mask() == 4
    assert helpmod.helpTypeInstanceCheckout().mask() == 8

    masks = {
        helpmod.helpTypeGeneral().mask(),
        helpmod.helpTypeInstanceStart(_make_instance()).mask(),
        helpmod.helpTypeInstanceAttach().mask(),
        helpmod.helpTypeInstanceCheckout().mask(),
    }
    assert masks == {1, 2, 4, 8}


def test_mask_bit_positions():
    assert helpmod.helpTypeGeneral().mask() == 1
    assert helpmod.helpTypeInstanceStart(_make_instance()).mask() == 1 << 1
    assert helpmod.helpTypeInstanceAttach().mask() == 1 << 2
    assert helpmod.helpTypeInstanceCheckout().mask() == 1 << 3


# ---------------------------------------------------------------------------
# State enum (Go iota values -- exact)
# ---------------------------------------------------------------------------


def test_state_enum_values():
    assert int(helpmod.stateDefault) == 0
    assert int(helpmod.stateNew) == 1
    assert int(helpmod.statePrompt) == 2
    assert int(helpmod.stateHelp) == 3
    assert int(helpmod.stateConfirm) == 4


# ---------------------------------------------------------------------------
# Rendered content (exact strings / layout)
# ---------------------------------------------------------------------------


def test_general_content():
    out = _strip(helpmod.helpTypeGeneral().to_content())
    lines = out.split("\n")
    assert lines[0].startswith("Claude Squad")
    assert (
        "A terminal UI that manages multiple Claude Code (and other local agents) in separate workspaces."
        in out
    )
    assert "Managing:" in out
    assert "Handoff:" in out
    assert "Other:" in out
    # A few exact key/desc rows (note the fixed padding from the Go literals).
    assert "n         - Create a new session" in out
    assert "N         - Create a new session with a prompt" in out
    assert "D         - Kill (delete) the selected session" in out
    assert "↑/j, ↓/k  - Navigate between sessions" in out
    assert "J/K       - Reorder sessions" in out
    assert "↵/o       - Attach to the selected session" in out
    assert "ctrl-q    - Detach from session" in out
    assert "p         - Commit and push branch to github" in out
    assert "c         - Checkout: commit changes and pause session" in out
    assert "r         - Resume a paused session" in out
    assert "tab       - Switch between preview, diff, and terminal tabs" in out
    assert "shift-↓/↑ - Scroll in preview/diff/terminal view" in out
    assert "q         - Quit the application" in out


def test_instance_start_content_interpolates_branch_and_program():
    out = _strip(helpmod.helpTypeInstanceStart(_make_instance("br1", "aider")).to_content())
    assert "Instance Created" in out
    assert "New session created:" in out
    assert "• Git branch: br1 (isolated worktree)" in out
    assert "• aider running in background tmux session" in out
    assert "Managing:" in out
    assert "↵/o   - Attach to the session to interact with it directly" in out
    assert "tab   - Switch preview panes to view session diff" in out
    assert "D     - Kill (delete) the selected session" in out
    assert "Handoff:" in out
    assert "c     - Checkout this instance's branch" in out
    assert "p     - Push branch to GitHub to create a PR" in out


def test_instance_attach_content():
    out = _strip(helpmod.helpTypeInstanceAttach().to_content())
    assert "Attaching to Instance" in out
    # No trailing period after the key (matches Go).
    assert "To detach from a session, press ctrl-q" in out


def test_instance_checkout_content():
    out = _strip(helpmod.helpTypeInstanceCheckout().to_content())
    assert "Checkout Instance" in out
    assert (
        "Changes will be committed locally. The branch name has been copied to your clipboard for you to checkout."
        in out
    )
    assert (
        "Feel free to make changes to the branch and commit them. When resuming, the session will continue from where you left off."
        in out
    )
    assert "Commands:" in out
    assert "c - Checkout: commit changes locally and pause session" in out
    assert "r - Resume a paused session" in out


def test_all_screens_render_to_nonempty_strings():
    inst = _make_instance()
    for screen in (
        helpmod.helpTypeGeneral(),
        helpmod.helpTypeInstanceStart(inst),
        helpmod.helpTypeInstanceAttach(),
        helpmod.helpTypeInstanceCheckout(),
    ):
        content = screen.to_content()
        assert isinstance(content, str)
        assert content != ""


# ---------------------------------------------------------------------------
# Factory + protocol
# ---------------------------------------------------------------------------


def test_help_start_factory():
    inst = _make_instance("bx", "px")
    ht = helpmod.help_start(inst)
    assert isinstance(ht, helpmod.helpTypeInstanceStart)
    assert ht.instance is inst
    assert helpmod.helpStart is helpmod.help_start


def test_helptext_protocol_membership():
    assert isinstance(helpmod.helpTypeGeneral(), helpmod.helpText)
    assert isinstance(helpmod.helpTypeInstanceStart(_make_instance()), helpmod.helpText)
    assert isinstance(helpmod.helpTypeInstanceAttach(), helpmod.helpText)
    assert isinstance(helpmod.helpTypeInstanceCheckout(), helpmod.helpText)


# ---------------------------------------------------------------------------
# Lifecycle helpers (show_help_screen / handle_help_state)
# ---------------------------------------------------------------------------


class _FakeMenu:
    def __init__(self):
        self.state = None

    def set_state(self, st):
        self.state = st


class _FakeHome:
    def __init__(self):
        self.appState = AppState()
        self.state = helpmod.stateDefault
        self.textOverlay = None
        self.menu = _FakeMenu()


def test_general_help_always_shows_even_when_bit_set():
    m = _FakeHome()
    m.appState.SetHelpScreensSeen(1)  # general bit already set
    calls = []
    rm, cmd = helpmod.show_help_screen(
        m, helpmod.helpTypeGeneral(), lambda: calls.append(1)
    )
    assert rm is m
    assert cmd is None
    assert m.state == helpmod.stateHelp
    assert m.textOverlay is not None
    # Shown path never calls on_dismiss.
    assert calls == []


def test_already_seen_skips_and_calls_dismiss_immediately():
    m = _FakeHome()
    m.appState.SetHelpScreensSeen(4)  # attach bit set
    calls = []
    rm, cmd = helpmod.show_help_screen(
        m, helpmod.helpTypeInstanceAttach(), lambda: calls.append(1)
    )
    assert rm is m
    assert cmd is None
    # State unchanged, no overlay created.
    assert m.state == helpmod.stateDefault
    assert m.textOverlay is None
    # Callback fired exactly once on the skip path.
    assert calls == [1]


def test_already_seen_skip_with_none_dismiss_is_noop():
    m = _FakeHome()
    m.appState.SetHelpScreensSeen(8)  # checkout bit set
    rm, cmd = helpmod.show_help_screen(m, helpmod.helpTypeInstanceCheckout(), None)
    assert rm is m
    assert cmd is None
    assert m.state == helpmod.stateDefault
    assert m.textOverlay is None


def test_first_show_sets_bit_and_creates_overlay():
    m = _FakeHome()
    assert m.appState.GetHelpScreensSeen() == 0
    rm, cmd = helpmod.show_help_screen(m, helpmod.helpTypeInstanceCheckout(), None)
    assert m.state == helpmod.stateHelp
    assert m.textOverlay is not None
    assert m.appState.GetHelpScreensSeen() & 8 == 8


def test_show_preserves_other_seen_bits():
    m = _FakeHome()
    m.appState.SetHelpScreensSeen(2)  # instance-start seen
    helpmod.show_help_screen(m, helpmod.helpTypeInstanceAttach(), None)
    # OR-in the attach bit; the instance-start bit must survive.
    assert m.appState.GetHelpScreensSeen() == (2 | 4)


def test_overlay_on_dismiss_assigned_on_show():
    m = _FakeHome()
    cb = lambda: None  # noqa: E731
    helpmod.show_help_screen(m, helpmod.helpTypeGeneral(), cb)
    assert m.textOverlay.OnDismiss is cb


def test_handle_help_state_closes_overlay_and_transitions():
    m = _FakeHome()
    helpmod.show_help_screen(m, helpmod.helpTypeGeneral(), None)
    assert m.state == helpmod.stateHelp
    key = tea.KeyMsg(type=tea.KeyType.RUNES, runes=["x"], _str="x")
    rm, cmd = helpmod.handle_help_state(m, key)
    assert rm is m
    assert m.state == helpmod.stateDefault
    # A sequence Cmd (window_size + menu reset) is returned.
    assert cmd is not None


def test_handle_help_state_menu_reset_closure_runs():
    m = _FakeHome()
    helpmod.show_help_screen(m, helpmod.helpTypeGeneral(), None)
    key = tea.KeyMsg(type=tea.KeyType.RUNES, runes=["q"], _str="q")
    _rm, cmd = helpmod.handle_help_state(m, key)
    # The returned Cmd is a SequenceCmd carrying [window_size, reset_menu].
    assert isinstance(cmd, tea.SequenceCmd)
    reset_menu = cmd.cmds[-1]
    assert reset_menu() is None
    from claude_squad import ui

    assert m.menu.state == ui.StateDefault


def test_styles_are_lipgloss_styles():
    import lipgloss

    for st in (helpmod.title_style, helpmod.header_style, helpmod.key_style, helpmod.desc_style):
        assert isinstance(st, lipgloss.Style)
        # Each must render without error.
        assert isinstance(st.render("x"), str)
