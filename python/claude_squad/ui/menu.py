"""Menu component (``ui/menu.go`` port).

Faithful Python port of ``github.com/smtg-ai/claude-squad/ui/menu.go``.  A
:class:`Menu` renders a context-sensitive help footer that lists the active
keybindings and their descriptions.  The set of bindings shown adapts to the
current :class:`MenuState` (Empty / Default / NewInstance / Prompt), the active
tab, and the selected instance's status.  The rendered text is colour-styled and
centred horizontally and vertically inside the menu box.

Go source of record (``ui/menu.go``)::

    type MenuState int
    const (
        StateDefault MenuState = iota   // 0
        StateEmpty                      // 1
        StateNewInstance                // 2
        StatePrompt                     // 3
    )

    type Menu struct {
        options       []keys.KeyName
        height, width int
        state         MenuState
        instance      *session.Instance
        activeTab     int
        keyDown       keys.KeyName        // pressed key; default -1
    }

Fidelity contract (design/contracts.md §i):

    Menu state enum: StateDefault=0, StateEmpty=1, StateNewInstance=2,
    StatePrompt=3; separators ``" • "`` (items), ``" │ "`` (groups);
    menu highlight 500ms.

Styling (exact colours, from the Go package-level styles):

* ``keyStyle``        -- regular key labels: adaptive ``#655F5F`` / ``#7F7A7A``.
* ``descStyle``       -- regular descriptions: adaptive ``#7A7474`` / ``#9C9494``.
* ``sepStyle``        -- separators: adaptive ``#DDDADA`` / ``#3C3C3C``.
* ``actionGroupStyle``-- action-group items: palette colour ``"99"``.
* ``menuStyle``       -- whole-menu wrapper: palette colour ``"205"``.

Separators are ``" • "`` between items inside a group and ``" │ "`` at group
boundaries.

Menu-highlight 500ms behaviour
------------------------------
In Go the highlight lifecycle lives in ``app.go``: when a global key is pressed
the app calls ``menu.Keydown(name)`` (which underlines that key during the next
render) and schedules ``keydownCallback`` -- a ``tea.Cmd`` that sleeps 500ms then
emits ``keyupMsg{}``; the app responds by calling ``menu.ClearKeydown()``.

This port keeps :meth:`Menu.keydown` / :meth:`Menu.clear_keydown` exactly as in
the Go ``Menu`` and additionally co-locates that 500ms machinery here for parity
with the requested ``New/SetSize/SetState/Update/View`` surface:

* :data:`MenuKeyupMsg` -- the sentinel message (the port's ``keyupMsg``).
* :meth:`Menu.keydown_callback` -- records the keydown then returns a
  ``tea.Cmd`` that sleeps ``HIGHLIGHT_DURATION`` (500ms) and returns a
  :class:`MenuKeyupMsg` (mirroring ``home.keydownCallback``).
* :meth:`Menu.update` -- on a :class:`MenuKeyupMsg`, clears the keydown
  highlight; otherwise a no-op.  Returns ``(self, None)`` like a tea ``Update``.

The Go component is consumed via ``String()`` (``m.menu.String()`` in app.go);
:meth:`Menu.view` is provided as an alias for parity with the other UI panes.

Not thread-safe (matches the Go pointer-receiver, lock-free original).
"""

from __future__ import annotations

import time
from enum import IntEnum
from io import StringIO
from typing import List, Optional

import lipgloss
import tea
from bubbles import key
from claude_squad import keys
from claude_squad.session import Instance, Loading, Paused

__all__ = [
    "MenuState",
    "StateDefault",
    "StateEmpty",
    "StateNewInstance",
    "StatePrompt",
    "Menu",
    "NewMenu",
    "MenuKeyupMsg",
    "HIGHLIGHT_DURATION",
    "PreviewTab",
    "DiffTab",
    "TerminalTab",
]


# ---------------------------------------------------------------------------
# Styling (package-level lipgloss styles -- mirror menu.go vars exactly)
# ---------------------------------------------------------------------------

key_style = lipgloss.NewStyle().foreground(
    lipgloss.AdaptiveColor(light="#655F5F", dark="#7F7A7A")
)

desc_style = lipgloss.NewStyle().foreground(
    lipgloss.AdaptiveColor(light="#7A7474", dark="#9C9494")
)

sep_style = lipgloss.NewStyle().foreground(
    lipgloss.AdaptiveColor(light="#DDDADA", dark="#3C3C3C")
)

action_group_style = lipgloss.NewStyle().foreground(lipgloss.Color("99"))

menu_style = lipgloss.NewStyle().foreground(lipgloss.Color("205"))

# Separator used between most menu items (space-bullet-space).
separator = " • "
# Separator used at group boundaries (space-pipe-space).
vertical_separator = " │ "


# ---------------------------------------------------------------------------
# Tab index constants.
#
# These are defined in ``ui/tabbed_window.go`` (not yet ported) and referenced
# unqualified by the Go ``menu.go``.  The contract integer values are exact:
# PreviewTab=0, DiffTab=1, TerminalTab=2.  Defined locally here so the menu does
# not depend on the (later) tabbed_window port.
# ---------------------------------------------------------------------------

PreviewTab: int = 0
DiffTab: int = 1
TerminalTab: int = 2


# ---------------------------------------------------------------------------
# MenuState enum.
#
# CONTRACT (must be exact): StateDefault=0, StateEmpty=1, StateNewInstance=2,
# StatePrompt=3.  Mirrors the Go ``iota`` ordering.
# ---------------------------------------------------------------------------


class MenuState(IntEnum):
    """The current state of the menu -- drives which keybindings are shown.

    Integer values are a wire contract (compared directly), mirroring Go's
    ``MenuState int`` with ``iota``::

        StateDefault     = 0   # Menu with instance loaded
        StateEmpty       = 1   # Menu with no instance
        StateNewInstance = 2   # Creating a new instance
        StatePrompt      = 3   # Entering a prompt
    """

    StateDefault = 0
    StateEmpty = 1
    StateNewInstance = 2
    StatePrompt = 3


# Module-level aliases so call sites can use ``menu.StateDefault`` directly,
# mirroring the Go package-level constants.
StateDefault = MenuState.StateDefault
StateEmpty = MenuState.StateEmpty
StateNewInstance = MenuState.StateNewInstance
StatePrompt = MenuState.StatePrompt


# ---------------------------------------------------------------------------
# Module-level option lists (mirror menu.go package-level vars).
#
# Stored as the canonical lists; ``NewMenu``/``update_options`` reference them
# by identity (matching Go's slice-by-reference assignment).
# ---------------------------------------------------------------------------

default_menu_options: List[keys.KeyName] = [
    keys.KeyNew,
    keys.KeyPrompt,
    keys.KeyHelp,
    keys.KeyQuit,
]
new_instance_menu_options: List[keys.KeyName] = [keys.KeySubmitName]
prompt_menu_options: List[keys.KeyName] = [keys.KeySubmitName]


# ---------------------------------------------------------------------------
# Highlight timing + keyup message (the 500ms highlight machinery).
# ---------------------------------------------------------------------------

# Duration (seconds) the pressed-key underline stays lit before being cleared.
# Mirrors ``500 * time.Millisecond`` in ``home.keydownCallback``.
HIGHLIGHT_DURATION: float = 0.5


class MenuKeyupMsg:
    """Sentinel ``tea.Msg`` signalling the highlight should be cleared.

    Port of ``app.keyupMsg{}`` (an empty struct).  Delivered ~500ms after a
    keydown by the :meth:`Menu.keydown_callback` Cmd; :meth:`Menu.update`
    handles it by clearing the highlight.
    """

    __slots__ = ()

    def __eq__(self, other: object) -> bool:
        return isinstance(other, MenuKeyupMsg)

    def __hash__(self) -> int:
        return hash(MenuKeyupMsg)

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return "MenuKeyupMsg()"


class Menu:
    """Context-sensitive keybinding help footer.

    Fields mirror the Go struct (``options, height, width, state, instance,
    activeTab, keyDown``).  ``keyDown`` defaults to ``keys.KeyName(-1)`` -- a
    sentinel "no key pressed" value that never matches a real binding.
    """

    __slots__ = (
        "options",
        "height",
        "width",
        "state",
        "instance",
        "active_tab",
        "key_down",
    )

    # Sentinel "no key pressed" value (Go uses ``keyDown keys.KeyName = -1``).
    NO_KEY: int = -1

    def __init__(self) -> None:
        self.options: List[keys.KeyName] = default_menu_options
        self.height: int = 0
        self.width: int = 0
        self.state: MenuState = StateEmpty
        self.instance: Optional[Instance] = None
        self.active_tab: int = 0
        # The pressed key; default -1.  Stored as a plain int so the sentinel
        # ``-1`` (not a valid KeyName) compares unequal to every binding key.
        self.key_down: int = self.NO_KEY

    # -- key-press tracking (highlight) -----------------------------------
    def keydown(self, name: keys.KeyName) -> None:
        """Record that ``name`` is pressed, to be underlined on next render.

        Mirrors ``(m *Menu) Keydown``.
        """
        self.key_down = int(name)

    def clear_keydown(self) -> None:
        """Clear the currently-pressed-key indicator.

        Mirrors ``(m *Menu) ClearKeydown`` (``m.keyDown = -1``).
        """
        self.key_down = self.NO_KEY

    def keydown_callback(self, name: keys.KeyName) -> tea.Cmd:
        """Record a keydown and return a Cmd that clears it after 500ms.

        Faithful port of ``home.keydownCallback``: sets the highlight
        immediately (:meth:`keydown`) and returns a ``tea.Cmd`` that sleeps
        :data:`HIGHLIGHT_DURATION` (500ms) then returns a :class:`MenuKeyupMsg`.
        Feed that message back into :meth:`update` to clear the highlight.
        """
        self.keydown(name)

        def cmd() -> tea.Msg:
            time.sleep(HIGHLIGHT_DURATION)
            return MenuKeyupMsg()

        return cmd

    # -- state / configuration --------------------------------------------
    def set_state(self, state: MenuState) -> None:
        """Update the menu state and recompute the option list.

        Mirrors ``(m *Menu) SetState``.
        """
        self.state = state
        self._update_options()

    def set_instance(self, instance: Optional[Instance]) -> None:
        """Update the active instance and (conditionally) the state.

        Mirrors ``(m *Menu) SetInstance``.  The state is only auto-adjusted
        when the menu is *not* in a special state (``StateNewInstance`` /
        ``StatePrompt``), which the state machine manages itself:

        * not special + instance present -> ``StateDefault``
        * not special + instance ``None`` -> ``StateEmpty``
        """
        self.instance = instance
        # Only change the state if we're not in a special state.
        if self.state != StateNewInstance and self.state != StatePrompt:
            if self.instance is not None:
                self.state = StateDefault
            else:
                self.state = StateEmpty
        self._update_options()

    def set_active_tab(self, tab: int) -> None:
        """Update the active tab index and recompute options.

        Mirrors ``(m *Menu) SetActiveTab``.  Some keys (``KeyShiftUp``) only
        appear when on the Diff or Terminal tab.
        """
        self.active_tab = tab
        self._update_options()

    def set_size(self, width: int, height: int) -> None:
        """Set the render dimensions (width then height) for centring.

        Mirrors ``(m *Menu) SetSize(width, height int)``.  Used by
        :meth:`__str__` when centring via :func:`lipgloss.place`.
        """
        self.width = width
        self.height = height

    # -- option computation -----------------------------------------------
    def _update_options(self) -> None:
        """Recompute ``self.options`` from the current state and instance.

        Private; mirrors ``(m *Menu) updateOptions``.
        """
        if self.state == StateEmpty:
            self.options = default_menu_options
        elif self.state == StateDefault:
            if self.instance is not None:
                # When there is an instance, show that instance's options.
                self._add_instance_options()
            else:
                # When there is no instance, show the empty state.
                self.options = default_menu_options
        elif self.state == StateNewInstance:
            self.options = new_instance_menu_options
        elif self.state == StatePrompt:
            self.options = prompt_menu_options

    def _add_instance_options(self) -> None:
        """Build the option list for ``StateDefault`` with a live instance.

        Private; mirrors ``(m *Menu) addInstanceOptions``.  Precondition:
        ``self.instance`` is non-``None`` (enforced by the caller).
        """
        # Loading instances only get minimal options.
        if self.instance is not None and self.instance.Status == Loading:
            self.options = [keys.KeyNew, keys.KeyHelp, keys.KeyQuit]
            return

        # Instance management group.
        options: List[keys.KeyName] = [keys.KeyNew, keys.KeyKill]

        # Action group.
        action_group: List[keys.KeyName] = [keys.KeyEnter, keys.KeySubmit]
        if self.instance.Status == Paused:
            action_group.append(keys.KeyResume)
        else:
            action_group.append(keys.KeyCheckout)

        # Navigation group (when in diff or terminal tab).
        if self.active_tab == DiffTab or self.active_tab == TerminalTab:
            action_group.append(keys.KeyShiftUp)

        # System group.
        system_group: List[keys.KeyName] = [keys.KeyTab, keys.KeyHelp, keys.KeyQuit]

        # Combine all groups (instance management + action + system).
        options = options + action_group + system_group
        self.options = options

    # -- tea Update -------------------------------------------------------
    def update(self, msg: tea.Msg):
        """Handle the 500ms keyup message; clear the highlight on it.

        Returns ``(self, None)`` to match the bubbletea ``Update`` shape.  The
        Go ``Menu`` has no ``Update`` (the app loop owns this); this co-locates
        the keyup handling here.  On a :class:`MenuKeyupMsg` it calls
        :meth:`clear_keydown`; any other message is a no-op.
        """
        if isinstance(msg, MenuKeyupMsg):
            self.clear_keydown()
        return self, None

    # -- rendering --------------------------------------------------------
    def __str__(self) -> str:
        """Render the menu as a styled, centred, single-line string.

        Faithful port of ``(m *Menu) String()``.  Items inside a logical group
        are joined with ``" • "`` and groups are separated with ``" │ "``.
        Action-group items use ``actionGroupStyle``; everything else uses
        ``keyStyle`` / ``descStyle``.  The pressed key (``self.key_down``) is
        underlined.  The whole line is then centred in ``width x height`` via
        :func:`lipgloss.place`.
        """
        s = StringIO()

        # Static group boundaries (mirror the hardcoded Go slice).  Indices are
        # based on a full StateDefault menu with shift keys.
        groups = [
            (0, 2),  # Instance management group (n, D)
            (2, 5),  # Action group (enter, submit, pause/resume)
            (6, 8),  # System group (tab, help, q)
        ]

        n = len(self.options)
        for i, k in enumerate(self.options):
            binding: key.Binding = keys.GlobalkeyBindings[k]

            # Fresh style copies each iteration (lipgloss styles are immutable;
            # ``.underline`` returns a new Style).
            local_action_style = action_group_style
            local_key_style = key_style
            local_desc_style = desc_style
            if self.key_down == int(k):
                local_action_style = local_action_style.underline(True)
                local_key_style = local_key_style.underline(True)
                local_desc_style = local_desc_style.underline(True)

            # Determine whether this item is in the action group.
            if self.state == StateEmpty:
                # For empty state, the action group is the first group.
                in_action_group = i <= 1
            else:
                # For other states, the action group is the second group.
                in_action_group = groups[1][0] <= i < groups[1][1]

            help_obj = binding.help()
            if in_action_group:
                s.write(local_action_style.render(help_obj.key))
                s.write(" ")
                s.write(local_action_style.render(help_obj.desc))
            else:
                s.write(local_key_style.render(help_obj.key))
                s.write(" ")
                s.write(local_desc_style.render(help_obj.desc))

            # Append the appropriate separator (unless this is the last item).
            if i != n - 1:
                is_group_end = False
                for start, end in groups:
                    if i == end - 1:
                        s.write(sep_style.render(vertical_separator))
                        is_group_end = True
                        break
                if not is_group_end:
                    s.write(sep_style.render(separator))

        centered_menu_text = menu_style.render(s.getvalue())
        return lipgloss.place(
            self.width,
            self.height,
            lipgloss.Center,
            lipgloss.Center,
            centered_menu_text,
        )

    def string(self) -> str:
        """Alias for :meth:`__str__` (the Go method is ``String()``)."""
        return self.__str__()

    def view(self) -> str:
        """Alias for :meth:`__str__` -- parity with other UI panes' ``View``.

        The Go component exposes only ``String()`` (consumed as a string in
        app.go); ``view`` lets callers treat panes uniformly.
        """
        return self.__str__()


def NewMenu() -> Menu:  # noqa: N802  (Go-name constructor alias)
    """``NewMenu()`` -> a fresh :class:`Menu` in ``StateEmpty``.

    Mirrors ``func NewMenu() *Menu``: ``options = defaultMenuOptions`` (by
    reference), ``state = StateEmpty``, ``activeTab = 0``, ``keyDown = -1``;
    ``height``/``width`` are 0 and ``instance`` is ``None``.
    """
    return Menu()
