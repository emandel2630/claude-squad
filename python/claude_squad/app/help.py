"""Help screen system for the Claude Squad TUI (faithful port of ``app/help.go``).

This module manages the application's help screens: their content rendering, the
visibility-tracking bitmask flags (the 4 bits persisted in
``state.help_screens_seen``), and the display lifecycle that the ``home`` model
(``app.go`` / ``app.py``) drives through the Bubble Tea event loop.

Structure mirrors the Go file exactly:

* the ``helpText`` protocol (``to_content() -> str``, ``mask() -> int``);
* four concrete help types -- :class:`helpTypeGeneral`,
  :class:`helpTypeInstanceStart`, :class:`helpTypeInstanceAttach`,
  :class:`helpTypeInstanceCheckout` -- each reproducing the exact text/layout of
  its Go counterpart;
* the :func:`help_start` factory (Go ``helpStart``);
* the four lipgloss styling vars (``title_style``, ``header_style``,
  ``key_style``, ``desc_style``);
* :func:`show_help_screen` and :func:`handle_help_state`, the two methods Go
  defines on ``*home`` in this file.

Because ``home`` is defined in ``app.py`` (ported separately), the two
``*home`` methods are provided here as **module-level functions taking the home
model ``m`` as their first argument**, exactly mirroring the Go split where
these methods on ``home`` happen to live in ``help.go``.  ``app.py`` binds them
onto ``home`` (``home.show_help_screen = show_help_screen`` etc.).

Bitmask layout (bit values are PERSISTED -- do not change)::

    bit 0 (value 1):  helpTypeGeneral
    bit 1 (value 2):  helpTypeInstanceStart
    bit 2 (value 4):  helpTypeInstanceAttach
    bit 3 (value 8):  helpTypeInstanceCheckout
"""

from __future__ import annotations

from enum import IntEnum
from typing import Callable, Optional, Protocol, runtime_checkable

import lipgloss
import tea

import claude_squad.log as log
from claude_squad import session
from claude_squad import ui
from claude_squad.ui import overlay

__all__ = [
    "helpText",
    "helpTypeGeneral",
    "helpTypeInstanceStart",
    "helpTypeInstanceAttach",
    "helpTypeInstanceCheckout",
    "help_start",
    "helpStart",
    "title_style",
    "header_style",
    "key_style",
    "desc_style",
    "show_help_screen",
    "handle_help_state",
    "State",
    "stateDefault",
    "stateNew",
    "statePrompt",
    "stateHelp",
    "stateConfirm",
]


# ---------------------------------------------------------------------------
# Application state enum (Go ``state`` iota in app.go)
#
# Defined here so the help functions are self-contained and importable before
# ``app.py`` exists.  The integer values are exact (iota 0..4); ``app.py`` may
# re-export these.
# ---------------------------------------------------------------------------


class State(IntEnum):
    """Discrete state of the application (Go ``state`` iota, app.go lines 39-49)."""

    # stateDefault is the default state.
    stateDefault = 0
    # stateNew is the state when the user is creating a new instance.
    stateNew = 1
    # statePrompt is the state when the user is entering a prompt.
    statePrompt = 2
    # stateHelp is the state when a help screen is displayed.
    stateHelp = 3
    # stateConfirm is the state when a confirmation modal is displayed.
    stateConfirm = 4


# Module-level aliases so call sites read like the Go identifiers.
stateDefault = State.stateDefault
stateNew = State.stateNew
statePrompt = State.statePrompt
stateHelp = State.stateHelp
stateConfirm = State.stateConfirm


# ---------------------------------------------------------------------------
# helpText protocol
# ---------------------------------------------------------------------------


@runtime_checkable
class helpText(Protocol):
    """Protocol for all help screen implementations (Go ``helpText`` interface).

    Acts as a discriminated union over the four concrete help types.
    """

    def to_content(self) -> str:
        """Return the help UI content as a fully-styled ANSI string."""
        ...

    def mask(self) -> int:
        """Return the bit mask for this help text.

        These are used to track which help screens have been seen in the config
        and app state.
        """


# ---------------------------------------------------------------------------
# Concrete help types
# ---------------------------------------------------------------------------


class helpTypeGeneral:
    """Help screen for the main/home state with general application usage.

    Zero-sized struct (no fields), matching Go ``helpTypeGeneral struct{}``.
    """

    def to_content(self) -> str:
        """Return the general help screen content (Go lines 36-62)."""
        content = lipgloss.JoinVertical(
            lipgloss.Left,
            title_style.render("Claude Squad"),
            "",
            "A terminal UI that manages multiple Claude Code (and other local agents) in separate workspaces.",
            "",
            header_style.render("Managing:"),
            key_style.render("n") + desc_style.render("         - Create a new session"),
            key_style.render("N") + desc_style.render("         - Create a new session with a prompt"),
            key_style.render("D") + desc_style.render("         - Kill (delete) the selected session"),
            key_style.render("↑/j, ↓/k") + desc_style.render("  - Navigate between sessions"),
            key_style.render("J/K") + desc_style.render("       - Reorder sessions"),
            key_style.render("↵/o") + desc_style.render("       - Attach to the selected session"),
            key_style.render("ctrl-q") + desc_style.render("    - Detach from session"),
            "",
            header_style.render("Handoff:"),
            key_style.render("p") + desc_style.render("         - Commit and push branch to github"),
            key_style.render("c") + desc_style.render("         - Checkout: commit changes and pause session"),
            key_style.render("r") + desc_style.render("         - Resume a paused session"),
            "",
            header_style.render("Other:"),
            key_style.render("tab") + desc_style.render("       - Switch between preview, diff, and terminal tabs"),
            key_style.render("shift-↓/↑") + desc_style.render(" - Scroll in preview/diff/terminal view"),
            key_style.render("q") + desc_style.render("         - Quit the application"),
        )
        return content

    def mask(self) -> int:
        """Bit 0 set (value 1)."""
        return 1


class helpTypeInstanceStart:
    """Help screen shown when a new instance has been created.

    Holds the just-created ``instance`` so its ``Branch`` / ``Program`` can be
    interpolated into the body.
    """

    def __init__(self, instance: "session.Instance") -> None:
        self.instance = instance

    def to_content(self) -> str:
        """Return help content for a newly-created instance (Go lines 64-84)."""
        content = lipgloss.JoinVertical(
            lipgloss.Left,
            title_style.render("Instance Created"),
            "",
            desc_style.render("New session created:"),
            desc_style.render(
                "• Git branch: %s (isolated worktree)"
                % lipgloss.NewStyle().bold(True).render(self.instance.Branch)
            ),
            desc_style.render(
                "• %s running in background tmux session"
                % lipgloss.NewStyle().bold(True).render(self.instance.Program)
            ),
            "",
            header_style.render("Managing:"),
            key_style.render("↵/o") + desc_style.render("   - Attach to the session to interact with it directly"),
            key_style.render("tab") + desc_style.render("   - Switch preview panes to view session diff"),
            key_style.render("D") + desc_style.render("     - Kill (delete) the selected session"),
            "",
            header_style.render("Handoff:"),
            key_style.render("c") + desc_style.render("     - Checkout this instance's branch"),
            key_style.render("p") + desc_style.render("     - Push branch to GitHub to create a PR"),
        )
        return content

    def mask(self) -> int:
        """Bit 1 set (value 2)."""
        return 1 << 1


class helpTypeInstanceAttach:
    """Help screen shown when attaching to an instance session.

    Zero-sized struct (no fields).
    """

    def to_content(self) -> str:
        """Return brief help content for attaching (Go lines 86-93)."""
        content = lipgloss.JoinVertical(
            lipgloss.Left,
            title_style.render("Attaching to Instance"),
            "",
            desc_style.render("To detach from a session, press ") + key_style.render("ctrl-q"),
        )
        return content

    def mask(self) -> int:
        """Bit 2 set (value 4)."""
        return 1 << 2


class helpTypeInstanceCheckout:
    """Help screen shown when checking out an instance branch.

    Zero-sized struct (no fields).
    """

    def to_content(self) -> str:
        """Return help content for the checkout workflow (Go lines 95-108)."""
        content = lipgloss.JoinVertical(
            lipgloss.Left,
            title_style.render("Checkout Instance"),
            "",
            "Changes will be committed locally. The branch name has been copied to your clipboard for you to checkout.",
            "",
            "Feel free to make changes to the branch and commit them. When resuming, the session will continue from where you left off.",
            "",
            header_style.render("Commands:"),
            key_style.render("c") + desc_style.render(" - Checkout: commit changes locally and pause session"),
            key_style.render("r") + desc_style.render(" - Resume a paused session"),
        )
        return content

    def mask(self) -> int:
        """Bit 3 set (value 8)."""
        return 1 << 3


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------


def help_start(instance: "session.Instance") -> helpText:
    """Wrap ``instance`` in a :class:`helpTypeInstanceStart` (Go ``helpStart``)."""
    return helpTypeInstanceStart(instance=instance)


# Go-name alias.
helpStart = help_start


# ---------------------------------------------------------------------------
# Styling vars (Go lines 123-128)
# ---------------------------------------------------------------------------

title_style = lipgloss.NewStyle().bold(True).underline(True).foreground(lipgloss.Color("#7D56F4"))
header_style = lipgloss.NewStyle().bold(True).foreground(lipgloss.Color("#36CFC9"))
key_style = lipgloss.NewStyle().bold(True).foreground(lipgloss.Color("#FFCC00"))
desc_style = lipgloss.NewStyle().foreground(lipgloss.Color("#FFFFFF"))


# ---------------------------------------------------------------------------
# ``*home`` methods (defined on home in Go; module-level functions here)
# ---------------------------------------------------------------------------


def show_help_screen(
    m,
    help_type: helpText,
    on_dismiss: Optional[Callable[[], None]],
):
    """Display the help screen overlay if it hasn't been shown before.

    Faithful port of ``(m *home) showHelpScreen(helpType helpText, onDismiss
    func()) (tea.Model, tea.Cmd)``.

    :param m: the ``home`` model (the Bubble Tea model).
    :param help_type: one of the four concrete help types.
    :param on_dismiss: optional callback invoked when the overlay is dismissed.
    :returns: ``(m, cmd)`` -- the (unchanged) model and ``None`` command.
    """
    # Get the flag for this help type.
    always_show = False
    if isinstance(help_type, helpTypeGeneral):
        always_show = True

    flag = help_type.mask()

    # Check if this help screen has been seen before.
    # Only show if we're showing the general help screen or the corresponding
    # flag is not set in the seen bitmask.
    if always_show or (m.appState.GetHelpScreensSeen() & flag) == 0:
        # Mark this help screen as seen and save state.
        try:
            m.appState.SetHelpScreensSeen(m.appState.GetHelpScreensSeen() | flag)
        except Exception as err:  # noqa: BLE001 - mirror Go's `if err != nil`
            if log.WarningLog is not None:
                log.WarningLog.Printf("Failed to save help screen state: %v", err)

        content = help_type.to_content()

        m.textOverlay = overlay.NewTextOverlay(content)
        m.textOverlay.OnDismiss = on_dismiss
        m.state = stateHelp
        return m, None

    # Skip displaying the help screen.
    if on_dismiss is not None:
        on_dismiss()
    return m, None


def handle_help_state(m, msg: "tea.KeyMsg"):
    """Handle key events when in the help state.

    Faithful port of ``(m *home) handleHelpState(msg tea.KeyMsg) (tea.Model,
    tea.Cmd)``.  Any key press closes the overlay; on close, transition back to
    ``stateDefault`` and return a :func:`tea.sequence` of a window-size refresh
    followed by a closure that resets the menu to ``StateDefault``.
    """
    # Any key press will close the help overlay.
    should_close = m.textOverlay.HandleKeyPress(msg)
    if should_close:
        m.state = stateDefault

        def _reset_menu() -> "tea.Msg":
            m.menu.set_state(ui.StateDefault)
            return None

        return m, tea.sequence(
            tea.window_size(),
            _reset_menu,
        )

    return m, None
