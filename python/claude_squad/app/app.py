"""The main application controller for claude-squad (faithful port of ``app/app.go``).

This module contains the primary Bubble Tea state machine (:class:`home`), every
event message type, the :func:`Run` entrypoint, and all core application logic:
instance lifecycle management, UI-state coordination, confirmation modals,
debounced branch search, and periodic parallel metadata updates.

Structure mirrors ``app.go`` exactly:

* the application :class:`State` enum (reused from :mod:`claude_squad.app.help`
  so the two files share one enum identity, mirroring Go's single ``state``
  iota in package ``app``);
* every ``tea.Msg`` dataclass (:class:`hideErrMsg`, :class:`previewTickMsg`,
  :class:`keyupMsg`, :class:`instanceChangedMsg`, :class:`instanceStartedMsg`,
  :class:`instanceStartDoneMsg`, :class:`branchSearchDebounceMsg`,
  :class:`branchSearchResultMsg`, :class:`instanceMetaResult`,
  :class:`metadataUpdateDoneMsg`);
* the :class:`home` model implementing ``init`` / ``update`` / ``view`` with
  identical behaviour and the same struct fields;
* the keybinding dispatch (``keys.GlobalKeyStringsMap`` -> :class:`KeyName` ->
  switch) including the special ``KeySubmitName``-when-``stateNew`` remap;
* the overlay lifecycle (prompt overlay, confirmation overlay, help overlay);
* the background Cmds (instance start, the parallel-threaded metadata fan-out
  :func:`tickUpdateMetadataCmd`, the debounce + git search, the error auto-hide,
  the preview tick, the menu-highlight clear).

The two ``*home`` methods that Go happens to define in ``help.go``
(``showHelpScreen`` / ``handleHelpState``) are imported from
:mod:`claude_squad.app.help` and bound onto :class:`home` at class-definition
time, exactly as that module's docstring describes.

Exact user-visible strings (``contracts.md`` §i) are preserved byte-for-byte:

* instance limit ``"you can't create more than %d instances"``;
* empty title ``"title cannot be empty"``;
* long title ``"title cannot be longer than 32 characters"`` (32 via
  ``runewidth.StringWidth`` -> :func:`wcwidth.wcswidth`);
* checked-out ``"instance %s is currently checked out"``;
* kill confirm ``"[!] Kill session '%s'?"``;
* push confirm ``"[!] Push changes from session '%s'?"``;
* push commit ``"[claudesquad] update from '%s' on %s"`` (``time.RFC822``).
"""

from __future__ import annotations

import os
import sys
import threading
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from wcwidth import wcswidth

import lipgloss
import tea
from bubbles import spinner as _spinner

import claude_squad.log as log
from claude_squad import config
from claude_squad import keys
from claude_squad import session
from claude_squad.session import git
from claude_squad import ui
from claude_squad.ui import overlay

from claude_squad.app.help import (
    State,
    handle_help_state,
    helpStart,
    helpTypeGeneral,
    helpTypeInstanceAttach,
    helpTypeInstanceCheckout,
    show_help_screen,
    stateConfirm,
    stateDefault,
    stateHelp,
    stateNew,
    statePrompt,
)
from claude_squad.session.instance import _format_rfc822

__all__ = [
    "GlobalInstanceLimit",
    "Run",
    "run",
    "newHome",
    "new_home",
    "home",
    "State",
    "stateDefault",
    "stateNew",
    "statePrompt",
    "stateHelp",
    "stateConfirm",
    # message types
    "hideErrMsg",
    "previewTickMsg",
    "keyupMsg",
    "instanceChangedMsg",
    "instanceStartedMsg",
    "instanceStartDoneMsg",
    "branchSearchDebounceMsg",
    "branchSearchResultMsg",
    "instanceMetaResult",
    "metadataUpdateDoneMsg",
    # background cmds
    "tickUpdateMetadataCmd",
    "runInstanceStartCmd",
    "branchSearchDebounce",
]


# ---------------------------------------------------------------------------
# Constants (app.go lines 24, 880)
# ---------------------------------------------------------------------------

# GlobalInstanceLimit is the hard cap on concurrent instances.
GlobalInstanceLimit = 10

# branchSearchDebounce is the debounce interval before triggering a branch
# search after the user stops typing in the branch filter field (150ms).
branchSearchDebounce = 0.150  # 150 * time.Millisecond


def _now_rfc822() -> str:
    """Return the current local time formatted as Go's ``time.RFC822``.

    Mirrors ``time.Now().Format(time.RFC822)`` -> ``"02 Jan 06 15:04 MST"``.
    Reuses the same helper the instance pause/commit path uses so the push
    commit message is byte-identical with the rest of the port.
    """
    import datetime as _dt

    return _format_rfc822(_dt.datetime.now().astimezone())


# ---------------------------------------------------------------------------
# Message types (tea.Msg implementations)
#
# All are small dataclasses. They mirror the Go structs field-for-field; the
# empty marker structs become empty dataclasses (so ``isinstance`` dispatch in
# ``home.update`` mirrors the Go type switch).
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class hideErrMsg:
    """Signals the error box should clear its text (sent 3s after an error)."""


@dataclass(frozen=True)
class previewTickMsg:
    """Signals the preview/diff update tick has fired (reschedules every 100ms)."""


@dataclass(frozen=True)
class keyupMsg:
    """Signals a key's menu highlighting should be cleared (sent 500ms later)."""


@dataclass(frozen=True)
class instanceChangedMsg:
    """Marker: the selected instance or its content changed; redisplay needed."""


@dataclass
class instanceStartedMsg:
    """Sent when a background ``instance.Start`` completes (newer flow).

    Mirrors the Go struct::

        type instanceStartedMsg struct {
            instance        *session.Instance
            err             error
            promptAfterName bool
            selectedBranch  string
        }
    """

    instance: "session.Instance"
    err: Optional[BaseException] = None
    promptAfterName: bool = False
    selectedBranch: str = ""


@dataclass
class instanceStartDoneMsg:
    """Sent when a background ``instance.Start`` completes (older flow).

    Mirrors::

        type instanceStartDoneMsg struct {
            instance *session.Instance
            err      error
        }
    """

    instance: "session.Instance"
    err: Optional[BaseException] = None


@dataclass(frozen=True)
class branchSearchDebounceMsg:
    """Fired by the debounce timer; carries the filter + a version to detect
    stale searches (mirrors the Go struct ``{filter string; version uint64}``)."""

    filter: str
    version: int


@dataclass(frozen=True)
class branchSearchResultMsg:
    """Carries branch search results back to ``update``.

    ``version`` must match the current ``textInputOverlay`` version to apply
    (mirrors ``{branches []string; version uint64}``).
    """

    branches: List[str]
    version: int


@dataclass
class instanceMetaResult:
    """Metadata computation results for one instance (computed off-thread).

    Mirrors::

        type instanceMetaResult struct {
            instance  *session.Instance
            updated   bool
            hasPrompt bool
            diffStats *git.DiffStats
        }
    """

    instance: Optional["session.Instance"] = None
    updated: bool = False
    hasPrompt: bool = False
    diffStats: Optional["git.DiffStats"] = None


@dataclass
class metadataUpdateDoneMsg:
    """Sent when the background metadata fan-out completes.

    Mirrors ``type metadataUpdateDoneMsg struct { results []instanceMetaResult }``.
    """

    results: List[instanceMetaResult] = field(default_factory=list)


# ---------------------------------------------------------------------------
# home model
# ---------------------------------------------------------------------------


class home:
    """The main application model implementing the ``tea.Model`` protocol.

    Field-for-field port of the Go ``home`` struct (app.go lines 51-104).
    PascalCase attribute names are kept where the Go fields are exported or
    where other ported files (``help.py``) already reference them
    (``appState``, ``textOverlay``, ``confirmationOverlay``,
    ``textInputOverlay``, ``menu``, ``list``, ``state``); the remaining
    unexported Go fields keep their Go spelling for a 1:1 mapping.
    """

    def __init__(self, ctx, program: str, autoYes: bool) -> None:
        # ctx is the cancellation context (a threading.Event-like or None).
        self.ctx = ctx

        # -- Storage and Configuration --
        self.program = program
        self.autoYes = autoYes
        self.storage: Optional["session.Storage"] = None
        self.appConfig: Optional["config.Config"] = None
        self.appState = None

        # -- State --
        self.state: State = stateDefault
        # newInstanceFinalizer is called when state is stateNew and you press
        # enter; it registers the new instance in the list after start.
        self.newInstanceFinalizer: Optional[Callable[[], None]] = None
        # promptAfterName tracks if we should enter prompt mode after naming.
        self.promptAfterName: bool = False
        # keySent is used to manage underlining menu items.
        self.keySent: bool = False
        # instanceStarting is true while a background start is in progress.
        self.instanceStarting: bool = False
        # startingInstance holds the instance being started in the background.
        self.startingInstance: Optional["session.Instance"] = None

        # -- UI Components --
        self.list = None
        self.menu = None
        self.tabbedWindow = None
        self.errBox = None
        self.spinner = None
        self.textInputOverlay: Optional["overlay.TextInputOverlay"] = None
        self.textOverlay: Optional["overlay.TextOverlay"] = None
        self.confirmationOverlay: Optional["overlay.ConfirmationOverlay"] = None

        # -- Runtime --
        # Reference to the tea.Program driving this model, set by run() after
        # construction. Used to pause the loop's stdin reader while an attached
        # tmux session owns the terminal (otherwise the reader thread competes
        # for stdin and mangles keystrokes sent to the child).
        self._program = None

    # -- *home methods defined in help.go, bound below the class -------------
    # show_help_screen / handle_help_state (and Go-name aliases) are attached
    # after the class body.

    # ------------------------------------------------------------------ Init
    def init(self) -> "Optional[tea.Cmd]":
        """Return the startup command(s) (Go ``Init``).

        Starts the spinner tick loop, schedules the initial preview tick (100ms),
        and schedules the initial metadata update with a snapshot of active
        instances.
        """

        def _preview_tick() -> tea.Msg:
            import time

            time.sleep(0.100)
            return previewTickMsg()

        return tea.batch(
            self.spinner.Tick,
            _preview_tick,
            tickUpdateMetadataCmd(
                self.snapshotActiveInstances(), self.list.GetSelectedInstance()
            ),
        )

    # --------------------------------------------------- window-size handling
    def updateHandleWindowSizeEvent(self, msg: "tea.WindowSizeMsg") -> None:
        """Calculate and apply layout from terminal dimensions (Go
        ``updateHandleWindowSizeEvent``).

        List 30% width / 90% height; tabbed window the remaining 70% width;
        menu full width at the leftover height minus 1 (error box row); error
        box 90% width x 1 row; overlays 60% x 40% if present.
        """
        # List takes 30% of width, preview takes 70%.
        listWidth = int(float(msg.width) * 0.3)
        tabsWidth = msg.width - listWidth

        # Menu takes 10% of height, list and window take 90%.
        contentHeight = int(float(msg.height) * 0.9)
        menuHeight = msg.height - contentHeight - 1  # minus 1 for error box
        self.errBox.set_size(int(float(msg.width) * 0.9), 1)  # error box: 1 row

        self.tabbedWindow.SetSize(tabsWidth, contentHeight)
        self.list.SetSize(listWidth, contentHeight)

        if self.textInputOverlay is not None:
            self.textInputOverlay.SetSize(
                int(float(msg.width) * 0.6), int(float(msg.height) * 0.4)
            )
        if self.textOverlay is not None:
            self.textOverlay.SetWidth(int(float(msg.width) * 0.6))

        previewWidth, previewHeight = self.tabbedWindow.GetPreviewSize()
        err = self.list.SetSessionPreviewSize(previewWidth, previewHeight)
        if err is not None:
            if log.ErrorLog is not None:
                log.ErrorLog.Print(err)
        self.menu.set_size(msg.width, menuHeight)

    # ---------------------------------------------------------------- Update
    def update(self, msg: "tea.Msg"):
        """Dispatch on message type to state-specific handlers (Go ``Update``).

        Returns ``(self, cmd)`` mirroring Go's ``(tea.Model, tea.Cmd)``.
        """
        if isinstance(msg, hideErrMsg):
            self.errBox.clear()
        elif isinstance(msg, previewTickMsg):
            cmd = self.instanceChanged()

            def _preview_tick() -> tea.Msg:
                import time

                time.sleep(0.100)
                return previewTickMsg()

            return self, tea.batch(cmd, _preview_tick)
        elif isinstance(msg, keyupMsg):
            self.menu.clear_keydown()
            return self, None
        elif isinstance(msg, instanceStartDoneMsg):
            self.instanceStarting = False
            inst = msg.instance
            self.startingInstance = None

            if msg.err is not None:
                # Start failed -- remove the instance and show the error.
                self.list.Kill()
                return self, tea.batch(
                    tea.window_size(),
                    self.instanceChanged(),
                    self.handleError(msg.err),
                )

            # Save after successful start.
            err = self._save_instances()
            if err is not None:
                return self, self.handleError(err)

            if self.promptAfterName:
                self.state = statePrompt
                self.menu.set_state(ui.StatePrompt)
                self.textInputOverlay = overlay.NewTextInputOverlay("Enter prompt", "")
                self.promptAfterName = False
            else:
                self.showHelpScreen(helpStart(inst), None)

            return self, tea.batch(tea.window_size(), self.instanceChanged())
        elif isinstance(msg, metadataUpdateDoneMsg):
            for r in msg.results:
                # Skip instances paused while metadata was being computed.
                if r.instance.Status == session.Paused:
                    continue
                if r.updated:
                    r.instance.SetStatus(session.Running)
                elif r.hasPrompt:
                    r.instance.TapEnter()
                else:
                    r.instance.SetStatus(session.Ready)
                if r.diffStats is not None and r.diffStats.Error is not None:
                    if "base commit SHA not set" not in str(r.diffStats.Error):
                        if log.WarningLog is not None:
                            log.WarningLog.Printf(
                                "could not update diff stats: %v", r.diffStats.Error
                            )
                    r.instance.SetDiffStats(None)
                else:
                    r.instance.SetDiffStats(r.diffStats)
            return self, tickUpdateMetadataCmd(
                self.snapshotActiveInstances(), self.list.GetSelectedInstance()
            )
        elif isinstance(msg, tea.MouseMsg):
            # Handle mouse wheel events for scrolling the diff/preview pane.
            if msg.action == tea.MouseAction.PRESS:
                if (
                    msg.button == tea.MouseButton.WHEEL_DOWN
                    or msg.button == tea.MouseButton.WHEEL_UP
                ):
                    selected = self.list.GetSelectedInstance()
                    if selected is None or selected.Status == session.Paused:
                        return self, None

                    if msg.button == tea.MouseButton.WHEEL_UP:
                        self.tabbedWindow.ScrollUp()
                    elif msg.button == tea.MouseButton.WHEEL_DOWN:
                        self.tabbedWindow.ScrollDown()
            return self, None
        elif isinstance(msg, branchSearchDebounceMsg):
            # Debounce timer fired -- is this still the current filter version?
            if self.textInputOverlay is None:
                return self, None
            if msg.version != self.textInputOverlay.BranchFilterVersion():
                return self, None  # stale, a newer debounce is pending
            return self, self.runBranchSearch(msg.filter, msg.version)
        elif isinstance(msg, branchSearchResultMsg):
            if self.textInputOverlay is not None:
                self.textInputOverlay.SetBranchResults(msg.branches, msg.version)
            return self, None
        elif isinstance(msg, tea.KeyMsg):
            return self.handleKeyPress(msg)
        elif isinstance(msg, tea.WindowSizeMsg):
            self.updateHandleWindowSizeEvent(msg)
            return self, None
        elif isinstance(msg, instanceChangedMsg):
            # Handle instance changed after confirmation action.
            return self, self.instanceChanged()
        elif isinstance(msg, instanceStartedMsg):
            # Select the instance that just started (or failed).
            self.list.SelectInstance(msg.instance)

            if msg.err is not None:
                self.list.Kill()
                return self, tea.batch(self.handleError(msg.err), self.instanceChanged())

            # Save after successful start.
            err = self._save_instances()
            if err is not None:
                return self, self.handleError(err)
            if self.autoYes:
                msg.instance.AutoYes = True

            if msg.promptAfterName:
                self.state = statePrompt
                self.menu.set_state(ui.StatePrompt)
                self.textInputOverlay = self.newPromptOverlay()
            else:
                # If the instance has a prompt (set from Shift+N flow), send it.
                if msg.instance.Prompt != "":
                    send_err = self._send_prompt(msg.instance, msg.instance.Prompt)
                    if send_err is not None:
                        if log.ErrorLog is not None:
                            log.ErrorLog.Printf("failed to send prompt: %v", send_err)
                    msg.instance.Prompt = ""
                self.menu.set_state(ui.StateDefault)
                self.showHelpScreen(helpStart(msg.instance), None)

            return self, tea.batch(tea.window_size(), self.instanceChanged())
        elif isinstance(msg, _spinner.TickMsg):
            self.spinner, cmd = self.spinner.Update(msg)
            return self, cmd
        elif isinstance(msg, BaseException):
            # Handle errors from confirmation actions.
            return self, self.handleError(msg)
        return self, None

    # ------------------------------------------------------------------ quit
    def handleQuit(self):
        """Save and quit (Go ``handleQuit``)."""
        err = self._save_instances()
        if err is not None:
            return self, self.handleError(err)
        return self, tea.quit

    # ------------------------------------------------------- menu highlight
    def handleMenuHighlighting(self, msg: "tea.KeyMsg"):
        """Implement the menu highlight animation (Go ``handleMenuHighlighting``).

        On the first keypress, highlight the menu button and re-send the
        keypress; on the second call, let it through to be processed normally.

        Returns ``(cmd, returnEarly)``.
        """
        if self.keySent:
            self.keySent = False
            return None, False
        if self.state in (statePrompt, stateHelp, stateConfirm):
            return None, False
        # If it's in the global keymap, we should try to highlight it.
        name = keys.GlobalKeyStringsMap.get(msg.string())
        if name is None:
            return None, False

        sel = self.list.GetSelectedInstance()
        if sel is not None and sel.Paused() and name == keys.KeyEnter:
            return None, False
        if name == keys.KeyShiftDown or name == keys.KeyShiftUp:
            return None, False

        # TODO (Go): when you press enter on stateNew, use keys.KeySubmitName.
        if name == keys.KeyEnter and self.state == stateNew:
            name = keys.KeySubmitName
        self.keySent = True

        def _resend() -> tea.Msg:
            return msg

        return tea.batch(_resend, self.keydownCallback(name)), True

    # --------------------------------------------------------- key dispatch
    def handleKeyPress(self, msg: "tea.KeyMsg"):
        """Master key dispatcher (Go ``handleKeyPress``)."""
        cmd, returnEarly = self.handleMenuHighlighting(msg)
        if returnEarly:
            return self, cmd

        if self.state == stateHelp:
            return self.handleHelpState(msg)

        if self.state == stateNew:
            # Handle quit first. Don't handle q -- the user might type that.
            if msg.string() == "ctrl+c":
                self.state = stateDefault
                self.promptAfterName = False
                self.list.Kill()

                def _reset_menu() -> tea.Msg:
                    self.menu.set_state(ui.StateDefault)
                    return None

                return self, tea.sequence(tea.window_size(), _reset_menu)

            instance = self.list.GetInstances()[self.list.NumInstances() - 1]
            t = msg.type
            # Start the instance and go back to the main menu state.
            if t == tea.KeyType.ENTER:
                if len(instance.Title) == 0:
                    return self, self.handleError(_err("title cannot be empty"))

                # If promptAfterName, show prompt+branch overlay before starting.
                if self.promptAfterName:
                    self.promptAfterName = False
                    self.state = statePrompt
                    self.menu.set_state(ui.StatePrompt)
                    self.textInputOverlay = self.newPromptOverlay()
                    # Trigger initial branch search (no debounce, version 0).
                    initialSearch = self.runBranchSearch(
                        "", self.textInputOverlay.BranchFilterVersion()
                    )
                    return self, tea.batch(tea.window_size(), initialSearch)

                # Set Loading status and finalize into the list immediately.
                instance.SetStatus(session.Loading)
                self.newInstanceFinalizer()
                self.promptAfterName = False
                self.state = stateDefault
                self.menu.set_state(ui.StateDefault)

                # A Cmd that runs instance.Start in the background.
                def _start_cmd(inst=instance) -> tea.Msg:
                    err = _call_start(inst)
                    return instanceStartedMsg(
                        instance=inst, err=err, promptAfterName=False
                    )

                return self, tea.batch(
                    tea.window_size(), self.instanceChanged(), _start_cmd
                )
            elif t == tea.KeyType.RUNES:
                if wcswidth(instance.Title) >= 32:
                    return self, self.handleError(
                        _err("title cannot be longer than 32 characters")
                    )
                set_err = self._set_title(instance, instance.Title + "".join(msg.runes))
                if set_err is not None:
                    return self, self.handleError(set_err)
            elif t == tea.KeyType.BACKSPACE:
                runes = list(instance.Title)
                if len(runes) == 0:
                    return self, None
                set_err = self._set_title(instance, "".join(runes[: len(runes) - 1]))
                if set_err is not None:
                    return self, self.handleError(set_err)
            elif t == tea.KeyType.SPACE:
                set_err = self._set_title(instance, instance.Title + " ")
                if set_err is not None:
                    return self, self.handleError(set_err)
            elif t == tea.KeyType.ESC:
                self.list.Kill()
                self.state = stateDefault
                self.instanceChanged()

                def _reset_menu() -> tea.Msg:
                    self.menu.set_state(ui.StateDefault)
                    return None

                return self, tea.sequence(tea.window_size(), _reset_menu)
            return self, None

        elif self.state == statePrompt:
            # Handle cancel via ctrl+c before delegating to the overlay.
            if msg.string() == "ctrl+c":
                return self, self.cancelPromptOverlay()

            # Delegate all key events to the TextInputOverlay.
            shouldClose, branchFilterChanged = self.textInputOverlay.HandleKeyPress(msg)

            # Was the form submitted or canceled?
            if shouldClose:
                selected = self.list.GetSelectedInstance()
                if selected is None:
                    return self, None

                if self.textInputOverlay.IsCanceled():
                    return self, self.cancelPromptOverlay()

                if self.textInputOverlay.IsSubmitted():
                    prompt = self.textInputOverlay.GetValue()
                    selectedBranch = self.textInputOverlay.GetSelectedBranch()
                    selectedProgram = self.textInputOverlay.GetSelectedProgram()

                    if not selected.Started():
                        # Shift+N flow: instance not started yet -- set branch,
                        # start, then send prompt.
                        if selectedBranch != "":
                            selected.SetSelectedBranch(selectedBranch)
                        if selectedProgram != "":
                            selected.Program = selectedProgram
                        selected.Prompt = prompt

                        # Finalize into the list and start.
                        selected.SetStatus(session.Loading)
                        self.newInstanceFinalizer()
                        self.textInputOverlay = None
                        self.state = stateDefault
                        self.menu.set_state(ui.StateDefault)

                        def _start_cmd(inst=selected, br=selectedBranch) -> tea.Msg:
                            err = _call_start(inst)
                            return instanceStartedMsg(
                                instance=inst,
                                err=err,
                                promptAfterName=False,
                                selectedBranch=br,
                            )

                        return self, tea.batch(
                            tea.window_size(), self.instanceChanged(), _start_cmd
                        )

                    # Regular flow: instance already running, just send prompt.
                    send_err = self._send_prompt(selected, prompt)
                    if send_err is not None:
                        return self, self.handleError(send_err)

                # Close the overlay and reset state.
                self.textInputOverlay = None
                self.state = stateDefault

                def _reset_menu_and_help(sel=selected) -> tea.Msg:
                    self.menu.set_state(ui.StateDefault)
                    self.showHelpScreen(helpStart(sel), None)
                    return None

                return self, tea.sequence(tea.window_size(), _reset_menu_and_help)

            # Schedule a debounced branch search if the filter changed.
            if branchFilterChanged:
                filter = self.textInputOverlay.BranchFilter()
                version = self.textInputOverlay.BranchFilterVersion()
                return self, self.scheduleBranchSearch(filter, version)

            return self, None

        # Handle confirmation state.
        if self.state == stateConfirm:
            shouldClose = self.confirmationOverlay.handle_key_press(msg)
            if shouldClose:
                self.state = stateDefault
                self.confirmationOverlay = None
                return self, None
            return self, None

        # Exit scrolling mode when ESC is pressed and a pane is in scroll mode.
        if msg.type == tea.KeyType.ESC:
            # If in preview tab and in scroll mode, exit scroll mode.
            if (
                self.tabbedWindow.IsInPreviewTab()
                and self.tabbedWindow.IsPreviewInScrollMode()
            ):
                selected = self.list.GetSelectedInstance()
                err = self.tabbedWindow.ResetPreviewToNormalMode(selected)
                if err is not None:
                    return self, self.handleError(err)
                return self, self.instanceChanged()
            # If in terminal tab and in scroll mode, exit scroll mode.
            if (
                self.tabbedWindow.IsInTerminalTab()
                and self.tabbedWindow.IsTerminalInScrollMode()
            ):
                self.tabbedWindow.ResetTerminalToNormalMode()
                return self, self.instanceChanged()

        # Handle quit commands first.
        if msg.string() == "ctrl+c" or msg.string() == "q":
            return self.handleQuit()

        name = keys.GlobalKeyStringsMap.get(msg.string())
        if name is None:
            return self, None

        if name == keys.KeyHelp:
            return self.showHelpScreen(helpTypeGeneral(), None)
        elif name == keys.KeyPrompt:
            if self.list.NumInstances() >= GlobalInstanceLimit:
                return self, self.handleError(
                    _err(
                        "you can't create more than %d instances" % GlobalInstanceLimit
                    )
                )

            # Start a background fetch so branches are up to date.
            def _fetch_cmd() -> tea.Msg:
                currentDir = _getwd()
                git.FetchBranches(currentDir)
                return None

            try:
                instance = session.NewInstance(
                    session.InstanceOptions(title="", path=".", program=self.program)
                )
            except Exception as err:  # noqa: BLE001 - mirror Go's err return
                return self, self.handleError(err)

            self.newInstanceFinalizer = self.list.AddInstance(instance)
            self.list.SetSelectedInstance(self.list.NumInstances() - 1)
            self.state = stateNew
            self.menu.set_state(ui.StateNewInstance)
            self.promptAfterName = True

            return self, _fetch_cmd
        elif name == keys.KeyNew:
            if self.list.NumInstances() >= GlobalInstanceLimit:
                return self, self.handleError(
                    _err(
                        "you can't create more than %d instances" % GlobalInstanceLimit
                    )
                )
            try:
                instance = session.NewInstance(
                    session.InstanceOptions(title="", path=".", program=self.program)
                )
            except Exception as err:  # noqa: BLE001
                return self, self.handleError(err)

            self.newInstanceFinalizer = self.list.AddInstance(instance)
            self.list.SetSelectedInstance(self.list.NumInstances() - 1)
            self.state = stateNew
            self.menu.set_state(ui.StateNewInstance)

            return self, None
        elif name == keys.KeyUp:
            self.list.Up()
            return self, self.instanceChanged()
        elif name == keys.KeyDown:
            self.list.Down()
            return self, self.instanceChanged()
        elif name == keys.KeyShiftUp:
            self.tabbedWindow.ScrollUp()
            return self, self.instanceChanged()
        elif name == keys.KeyShiftDown:
            self.tabbedWindow.ScrollDown()
            return self, self.instanceChanged()
        elif name == keys.KeyTab:
            self.tabbedWindow.Toggle()
            self.menu.set_active_tab(self.tabbedWindow.GetActiveTab())
            return self, self.instanceChanged()
        elif name == keys.KeyKill:
            selected = self.list.GetSelectedInstance()
            if selected is None or selected.Status == session.Loading:
                return self, None

            # Create the kill action as a tea.Cmd.
            def _kill_action(sel=selected) -> tea.Msg:
                # Get worktree and check if branch is checked out.
                try:
                    worktree = sel.GetGitWorktree()
                except Exception as err:  # noqa: BLE001
                    return err

                try:
                    checkedOut = worktree.IsBranchCheckedOut()
                except Exception as err:  # noqa: BLE001
                    return err

                if checkedOut:
                    return _err("instance %s is currently checked out" % sel.Title)

                # Clean up the terminal session for this instance.
                self.tabbedWindow.CleanupTerminalForInstance(sel.Title)

                # Delete from storage first.
                try:
                    self.storage.DeleteInstance(sel.Title)
                except Exception as err:  # noqa: BLE001
                    return err

                # Then kill the instance.
                self.list.Kill()
                return instanceChangedMsg()

            message = "[!] Kill session '%s'?" % selected.Title
            return self, self.confirmAction(message, _kill_action)
        elif name == keys.KeySubmit:
            selected = self.list.GetSelectedInstance()
            if selected is None or selected.Status == session.Loading:
                return self, None

            # Create the push action as a tea.Cmd.
            def _push_action(sel=selected) -> tea.Msg:
                # Default commit message with timestamp.
                commitMsg = "[claudesquad] update from '%s' on %s" % (
                    sel.Title,
                    _now_rfc822(),
                )
                try:
                    worktree = sel.GetGitWorktree()
                except Exception as err:  # noqa: BLE001
                    return err
                try:
                    worktree.PushChanges(commitMsg, True)
                except Exception as err:  # noqa: BLE001
                    return err
                return None

            message = "[!] Push changes from session '%s'?" % selected.Title
            return self, self.confirmAction(message, _push_action)
        elif name == keys.KeyCheckout:
            selected = self.list.GetSelectedInstance()
            if selected is None or selected.Status == session.Loading:
                return self, None

            # Show help screen before pausing.
            def _on_checkout(sel=selected) -> None:
                try:
                    sel.Pause()
                except Exception as err:  # noqa: BLE001
                    self.handleError(err)
                self.tabbedWindow.CleanupTerminalForInstance(sel.Title)
                self.instanceChanged()

            self.showHelpScreen(helpTypeInstanceCheckout(), _on_checkout)
            return self, None
        elif name == keys.KeyMoveUp:
            if self.list.MoveUp():
                err = self._save_instances()
                if err is not None:
                    return self, self.handleError(err)
                return self, self.instanceChanged()
            return self, None
        elif name == keys.KeyMoveDown:
            if self.list.MoveDown():
                err = self._save_instances()
                if err is not None:
                    return self, self.handleError(err)
                return self, self.instanceChanged()
            return self, None
        elif name == keys.KeyResume:
            selected = self.list.GetSelectedInstance()
            if selected is None or selected.Status == session.Loading:
                return self, None
            try:
                selected.Resume()
            except Exception as err:  # noqa: BLE001
                return self, self.handleError(err)
            return self, tea.window_size()
        elif name == keys.KeyEnter:
            if self.list.NumInstances() == 0:
                return self, None
            selected = self.list.GetSelectedInstance()
            if (
                selected is None
                or selected.Paused()
                or selected.Status == session.Loading
                or not selected.TmuxAlive()
            ):
                return self, None
            # Terminal tab: attach to terminal session.
            if self.tabbedWindow.IsInTerminalTab():

                def _on_attach_terminal() -> None:
                    ch, err = self.tabbedWindow.AttachTerminal()
                    if err is not None:
                        self.handleError(err)
                        return
                    self._pause_for_attach()
                    try:
                        _wait_chan(ch)
                    finally:
                        self._resume_after_attach()
                    self.state = stateDefault

                self.showHelpScreen(helpTypeInstanceAttach(), _on_attach_terminal)
                return self, None

            # Show help screen before attaching.
            def _on_attach() -> None:
                ch, err = _attach_list(self.list)
                if err is not None:
                    self.handleError(err)
                    return
                self._pause_for_attach()
                try:
                    _wait_chan(ch)
                finally:
                    self._resume_after_attach()
                self.state = stateDefault
                self.instanceChanged()

            self.showHelpScreen(helpTypeInstanceAttach(), _on_attach)
            return self, None
        else:
            return self, None

    # ------------------------------------------------------ attach plumbing
    def _pause_for_attach(self) -> None:
        """Stop the loop's stdin reader so an attached tmux session owns stdin.

        Keeps the terminal in raw mode (``release_raw=False``) so keystrokes
        pass through to the child byte-for-byte. Without this, the Program's
        reader thread keeps consuming stdin and splits keys with the attach's
        own reader -- mangling input to the agent. No-op when no Program is set
        (e.g. under unit tests).
        """
        if self._program is not None:
            self._program.pause_input(release_raw=False)

    def _resume_after_attach(self) -> None:
        """Resume the loop's stdin reader after detaching (raw mode preserved)."""
        if self._program is not None:
            self._program.resume_input(restore_raw=False)

    # ------------------------------------------------------ instanceChanged
    def instanceChanged(self) -> "Optional[tea.Cmd]":
        """Update the preview/menu/diff panes for the selected instance.

        Returns an error Cmd if the preview/terminal update fails (Go
        ``instanceChanged``).
        """
        # selected may be None.
        selected = self.list.GetSelectedInstance()

        self.tabbedWindow.UpdateDiff(selected)
        self.tabbedWindow.SetInstance(selected)
        # Update the menu with the current instance.
        self.menu.set_instance(selected)

        # If there's no selected instance, we don't need to update the preview.
        err = self.tabbedWindow.UpdatePreview(selected)
        if err is not None:
            return self.handleError(err)
        err = self.tabbedWindow.UpdateTerminal(selected)
        if err is not None:
            return self.handleError(err)
        return None

    # ------------------------------------------------------ keydownCallback
    def keydownCallback(self, name: "keys.KeyName") -> "tea.Cmd":
        """Highlight a menu button for 500ms, then clear it (Go
        ``keydownCallback``)."""
        self.menu.keydown(name)

        def _cmd() -> tea.Msg:
            _wait_ctx(self.ctx, 0.500)
            return keyupMsg()

        return _cmd

    # ----------------------------------------------------------- handleError
    def handleError(self, err: BaseException) -> "tea.Cmd":
        """Display ``err`` and schedule a clear after 3 seconds (Go
        ``handleError``)."""
        if log.ErrorLog is not None:
            log.ErrorLog.Printf("%v", err)
        self.errBox.set_error(err)

        def _cmd() -> tea.Msg:
            _wait_ctx(self.ctx, 3.0)
            return hideErrMsg()

        return _cmd

    # --------------------------------------------------- branch search Cmds
    def scheduleBranchSearch(self, filter: str, version: int) -> "tea.Cmd":
        """Debounced branch-search Cmd: sleep, then emit a debounce msg (Go
        ``scheduleBranchSearch``)."""

        def _cmd() -> tea.Msg:
            import time

            time.sleep(branchSearchDebounce)
            return branchSearchDebounceMsg(filter=filter, version=version)

        return _cmd

    def runBranchSearch(self, filter: str, version: int) -> "tea.Cmd":
        """Run the git branch search in the background (Go ``runBranchSearch``).

        On error, logs a warning and returns ``None`` (no message), exactly
        like the Go source.
        """

        def _cmd() -> tea.Msg:
            currentDir = _getwd()
            try:
                branches = git.SearchBranches(currentDir, filter)
            except Exception as err:  # noqa: BLE001
                if log.WarningLog is not None:
                    log.WarningLog.Printf("branch search failed: %v", err)
                return None
            return branchSearchResultMsg(branches=branches, version=version)

        return _cmd

    # ------------------------------------------------ snapshotActiveInstances
    def snapshotActiveInstances(self) -> "List[session.Instance]":
        """Return the started, non-paused instances (Go
        ``snapshotActiveInstances``).

        Called on the main thread so the filtering doesn't race with mutations.
        """
        out: List["session.Instance"] = []
        for inst in self.list.GetInstances():
            if inst.Started() and not inst.Paused():
                out.append(inst)
        return out

    # ------------------------------------------------------- prompt overlay
    def newPromptOverlay(self) -> "overlay.TextInputOverlay":
        """Create a new prompt + branch picker overlay (Go ``newPromptOverlay``)."""
        return overlay.NewTextInputOverlayWithBranchPicker(
            "Enter prompt", "", self.appConfig.GetProfiles()
        )

    def cancelPromptOverlay(self) -> "tea.Cmd":
        """Cancel the prompt overlay, cleaning up unstarted instances (Go
        ``cancelPromptOverlay``)."""
        selected = self.list.GetSelectedInstance()
        if selected is not None and not selected.Started():
            self.list.Kill()
        self.textInputOverlay = None
        self.state = stateDefault

        def _reset_menu() -> tea.Msg:
            self.menu.set_state(ui.StateDefault)
            return None

        return tea.sequence(tea.window_size(), _reset_menu)

    # --------------------------------------------------------- confirmAction
    def confirmAction(self, message: str, action: "Optional[tea.Cmd]") -> "Optional[tea.Cmd]":
        """Show a confirmation modal and store the action to run on confirm (Go
        ``confirmAction``)."""
        self.state = stateConfirm

        # Create and show the confirmation overlay.
        self.confirmationOverlay = overlay.NewConfirmationOverlay(message)
        # Fixed width for consistent appearance.
        self.confirmationOverlay.set_width(50)

        def _on_confirm() -> None:
            self.state = stateDefault
            # Execute the action if it exists.
            if action is not None:
                action()

        def _on_cancel() -> None:
            self.state = stateDefault

        self.confirmationOverlay.OnConfirm = _on_confirm
        self.confirmationOverlay.OnCancel = _on_cancel

        return None

    # ------------------------------------------------------------------ View
    def view(self) -> str:
        """Render the UI (Go ``View``)."""
        listWithPadding = lipgloss.NewStyle().padding_top(1).render(self.list.String())
        previewWithPadding = (
            lipgloss.NewStyle().padding_top(1).render(self.tabbedWindow.String())
        )
        listAndPreview = lipgloss.JoinHorizontal(
            lipgloss.Top, listWithPadding, previewWithPadding
        )

        mainView = lipgloss.JoinVertical(
            lipgloss.Center,
            listAndPreview,
            self.menu.string(),
            str(self.errBox),
        )

        if self.state == statePrompt:
            if self.textInputOverlay is None:
                if log.ErrorLog is not None:
                    log.ErrorLog.Printf("text input overlay is nil")
            return overlay.PlaceOverlay(
                0, 0, self.textInputOverlay.Render(), mainView, True, True
            )
        elif self.state == stateHelp:
            if self.textOverlay is None:
                if log.ErrorLog is not None:
                    log.ErrorLog.Printf("text overlay is nil")
            return overlay.PlaceOverlay(
                0, 0, self.textOverlay.Render(), mainView, True, True
            )
        elif self.state == stateConfirm:
            if self.confirmationOverlay is None:
                if log.ErrorLog is not None:
                    log.ErrorLog.Printf("confirmation overlay is nil")
            return overlay.PlaceOverlay(
                0, 0, self.confirmationOverlay.render(), mainView, True, True
            )

        return mainView

    # ------------------------------------------------------ private helpers
    def _save_instances(self) -> Optional[BaseException]:
        """Save instances to storage, returning an error or ``None``.

        Mirrors ``m.storage.SaveInstances(m.list.GetInstances())`` which returns
        an ``error`` in Go (Python raises, so we translate to a returned value).
        """
        try:
            self.storage.SaveInstances(self.list.GetInstances())
        except Exception as err:  # noqa: BLE001
            return err
        return None

    @staticmethod
    def _set_title(instance, title: str) -> Optional[BaseException]:
        """Set an instance title, translating raises to a returned error."""
        try:
            instance.SetTitle(title)
        except Exception as err:  # noqa: BLE001
            return err
        return None

    @staticmethod
    def _send_prompt(instance, prompt: str) -> Optional[BaseException]:
        """Send a prompt, translating raises to a returned error."""
        try:
            instance.SendPrompt(prompt)
        except Exception as err:  # noqa: BLE001
            return err
        return None

    # Aliases bound from help.py (PascalCase Go names) -----------------------
    Init = init
    Update = update
    View = view

    # snake_case aliases for the camelCase Go-method names, so call sites can
    # use either spelling (mirrors the dual-casing the UI components expose and
    # the snake_case convention used by help.py's handle_help_state).
    handle_key_press = handleKeyPress
    handle_menu_highlighting = handleMenuHighlighting
    handle_quit = handleQuit
    handle_error = handleError
    instance_changed = instanceChanged
    keydown_callback = keydownCallback
    schedule_branch_search = scheduleBranchSearch
    run_branch_search = runBranchSearch
    snapshot_active_instances = snapshotActiveInstances
    new_prompt_overlay = newPromptOverlay
    cancel_prompt_overlay = cancelPromptOverlay
    confirm_action = confirmAction
    update_handle_window_size_event = updateHandleWindowSizeEvent


# Bind the two *home methods that Go defines in help.go.
home.show_help_screen = show_help_screen  # type: ignore[attr-defined]
home.handle_help_state = handle_help_state  # type: ignore[attr-defined]
# Go-name aliases used at the call sites in this file.
home.showHelpScreen = show_help_screen  # type: ignore[attr-defined]
home.handleHelpState = handle_help_state  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# Module-level background Cmds
# ---------------------------------------------------------------------------


def runInstanceStartCmd(instance: "session.Instance") -> "tea.Cmd":
    """Return a Cmd that runs ``instance.Start(True)`` in the background (Go
    ``runInstanceStartCmd``)."""

    def _cmd() -> tea.Msg:
        err = _call_start(instance)
        return instanceStartDoneMsg(instance=instance, err=err)

    return _cmd


def tickUpdateMetadataCmd(
    active: "List[session.Instance]", selected: "Optional[session.Instance]"
) -> "tea.Cmd":
    """Self-chaining Cmd: sleep 500ms then fetch metadata in parallel threads.

    Faithful port of ``tickUpdateMetadataCmd``.  Because it only re-schedules
    after completing, overlapping ticks are impossible.  Only the selected
    instance gets a full diff (with content); the rest get a lightweight
    numstat-only summary to bound per-instance memory.

    The parallel fan-out uses Python threads (one per active instance) joined
    via ``Thread.join`` -- the moral equivalent of Go's ``sync.WaitGroup``.
    """

    def _cmd() -> tea.Msg:
        import time

        time.sleep(0.500)

        if len(active) == 0:
            return metadataUpdateDoneMsg()

        results: List[instanceMetaResult] = [
            instanceMetaResult() for _ in range(len(active))
        ]

        def _work(i: int, instance: "session.Instance") -> None:
            r = results[i]
            r.instance = instance
            r.updated, r.hasPrompt = instance.HasUpdated()
            if instance is selected:
                r.diffStats = instance.ComputeDiff()
            else:
                r.diffStats = instance.ComputeDiffNumstat()

        threads: List[threading.Thread] = []
        for idx, inst in enumerate(active):
            th = threading.Thread(target=_work, args=(idx, inst), daemon=True)
            threads.append(th)
            th.start()
        for th in threads:
            th.join()

        return metadataUpdateDoneMsg(results=results)

    return _cmd


# ---------------------------------------------------------------------------
# Constructor + entrypoint
# ---------------------------------------------------------------------------


def new_home(ctx, program: str, autoYes: bool) -> home:
    """Initialize a :class:`home` with all UI components and persisted state.

    Faithful port of ``newHome`` (app.go lines 106-152): loads config and app
    state, creates storage (exits the process on failure), initialises the
    spinner *before* the list (the list needs the spinner reference), creates
    the three panes and the tabbed window, loads saved instances and calls each
    finalizer immediately, and applies ``AutoYes`` when ``autoYes`` is set.
    """
    # Load application config.
    appConfig = config.LoadConfig()

    # Load application state.
    appState = config.LoadState()

    # Initialize storage.
    try:
        storage = session.NewStorage(appState)
    except Exception as err:  # noqa: BLE001 - mirror Go's err return + os.Exit
        sys.stdout.write("Failed to initialize storage: %s\n" % err)
        os._exit(1)

    h = home(ctx=ctx, program=program, autoYes=autoYes)
    h.spinner = _spinner.New(_spinner.WithSpinner(_spinner.MiniDot))
    h.menu = ui.NewMenu()
    h.tabbedWindow = ui.NewTabbedWindow(
        ui.NewPreviewPane(), ui.NewDiffPane(), ui.NewTerminalPane()
    )
    h.errBox = ui.NewErrBox()
    h.storage = storage
    h.appConfig = appConfig
    h.program = program
    h.autoYes = autoYes
    h.state = stateDefault
    h.appState = appState
    h.list = ui.NewList(h.spinner, autoYes)

    # Load saved instances.
    try:
        instances = storage.LoadInstances()
    except Exception as err:  # noqa: BLE001
        sys.stdout.write("Failed to load instances: %s\n" % err)
        os._exit(1)

    # Add loaded instances to the list.
    for instance in instances:
        # Call the finalizer immediately.
        h.list.AddInstance(instance)()
        if autoYes:
            instance.AutoYes = True

    return h


# Go-name alias.
newHome = new_home


def run(ctx, program: str, autoYes: bool) -> Optional[Exception]:
    """The main entrypoint into the application (Go ``Run``).

    Constructs the home model, builds a ``tea.Program`` with the alt-screen and
    mouse-cell-motion options, runs it blocking until quit, and returns any
    error from ``program.run()``.
    """
    m = new_home(ctx, program, autoYes)
    p = tea.Program(
        m,
        alt_screen=True,
        mouse_cell_motion=True,  # Mouse scroll
    )
    # Give the model a handle to the program so attach Cmds can pause the
    # loop's stdin reader while a tmux session owns the terminal.
    m._program = p
    _, err = p.run()
    return err


# Go-name alias.
Run = run


# ---------------------------------------------------------------------------
# Small Go-interop helpers (translate Python raises <-> Go error returns)
# ---------------------------------------------------------------------------


def _err(message: str) -> Exception:
    """Construct an error value, mirroring ``fmt.Errorf`` / ``errors.New``."""
    return Exception(message)


def _getwd() -> str:
    """``os.Getwd()`` ignoring the error (Go does ``currentDir, _ := os.Getwd()``)."""
    try:
        return os.getcwd()
    except OSError:
        return ""


def _call_start(instance) -> Optional[BaseException]:
    """Call ``instance.Start(True)``, translating a raise to a returned error.

    The Go ``instance.Start(true)`` returns an ``error``; the Python port
    raises, so the background start Cmds capture the exception as ``err``.
    """
    try:
        instance.Start(True)
    except Exception as err:  # noqa: BLE001
        return err
    return None


def _attach_list(lst):
    """Call ``list.Attach()`` returning ``(chan, err)``.

    The Python ``List.attach`` returns the instance's attach result (a channel)
    or raises; this normalises to Go's ``(ch, err)`` 2-tuple shape used at the
    call site.
    """
    try:
        ch = lst.Attach()
    except Exception as err:  # noqa: BLE001
        return None, err
    return ch, None


def _wait_chan(ch) -> None:
    """Block on a done channel like Go's ``<-ch``.

    Accepts ``None`` (no-op), a ``queue.Queue``/``threading.Event``-like object,
    or any object exposing ``recv``/``get``/``wait``.  Best-effort: anything we
    don't understand is treated as already-done.
    """
    if ch is None:
        return
    # threading.Event
    wait = getattr(ch, "wait", None)
    if callable(wait):
        try:
            wait()
            return
        except Exception:  # noqa: BLE001
            return
    # queue.Queue / channel with get/recv
    for meth in ("recv", "get"):
        fn = getattr(ch, meth, None)
        if callable(fn):
            try:
                fn()
            except Exception:  # noqa: BLE001
                pass
            return


def _wait_ctx(ctx, seconds: float) -> None:
    """Sleep ``seconds`` unless ``ctx`` is cancelled first.

    Mirrors Go's ``select { case <-m.ctx.Done(): case <-time.After(d): }``.
    ``ctx`` may be ``None`` (plain sleep), a ``threading.Event`` (waits on the
    event with a timeout), or an object exposing ``Done()``/``is_set()``.
    """
    import time

    if ctx is None:
        time.sleep(seconds)
        return
    # threading.Event-style: wait(timeout) returns True if set.
    wait = getattr(ctx, "wait", None)
    if callable(wait):
        try:
            wait(seconds)
            return
        except Exception:  # noqa: BLE001
            time.sleep(seconds)
            return
    # Fallback: just sleep.
    time.sleep(seconds)
