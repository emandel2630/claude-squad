"""Tabbed window component (``ui/tabbed_window.go`` port).

Faithful Python port of ``github.com/smtg-ai/claude-squad/ui/tabbed_window.go``.

A :class:`TabbedWindow` renders a row of tabs (``Preview`` / ``Diff`` /
``Terminal``) above a bordered content area and switches which underlying pane is
displayed in that area.  It owns one each of :class:`~claude_squad.ui.preview.PreviewPane`,
:class:`~claude_squad.ui.diff.DiffPane`, and
:class:`~claude_squad.ui.terminal.TerminalPane`, delegates all content updates,
scrolling, and rendering to the active pane, and manages the active-tab index.

Go source of record (``ui/tabbed_window.go``)::

    func tabBorderWithBottom(left, middle, right string) lipgloss.Border { ... }

    var (
        inactiveTabBorder = tabBorderWithBottom("┴", "─", "┴")
        activeTabBorder   = tabBorderWithBottom("┘", " ", "└")
        highlightColor    = lipgloss.AdaptiveColor{Light: "#874BFD", Dark: "#7D56F4"}
        inactiveTabStyle  = lipgloss.NewStyle().Border(inactiveTabBorder, true).
                                BorderForeground(highlightColor).AlignHorizontal(lipgloss.Center)
        activeTabStyle    = inactiveTabStyle.Border(activeTabBorder, true).AlignHorizontal(lipgloss.Center)
        windowStyle       = lipgloss.NewStyle().BorderForeground(highlightColor).
                                Border(lipgloss.NormalBorder(), false, true, true, true)
    )

    const (
        PreviewTab int = iota   // 0
        DiffTab                 // 1
        TerminalTab             // 2
    )

    type TabbedWindow struct {
        tabs      []string
        activeTab int
        height    int
        width     int
        preview   *PreviewPane
        diff      *DiffPane
        terminal  *TerminalPane
        instance  *session.Instance
    }

Fidelity contract (design/contracts.md §i):

* Tabs ``"Preview"`` / ``"Diff"`` / ``"Terminal"``; indices ``PreviewTab=0``,
  ``DiffTab=1``, ``TerminalTab=2``.
* Highlight colour adaptive ``#874BFD`` (light) / ``#7D56F4`` (dark).
* ``AdjustPreviewWidth(width) == int(width * 0.9)``.
* Border-corner glyph mutation in :meth:`TabbedWindow.string` (the tab/content
  junction): first-active ``"│"``, first-inactive ``"├"``, last-active ``"│"``,
  last-inactive ``"┤"``; otherwise inactive ``"┴/─/┴"`` and active ``"┘/ /└"``.

Notes mirroring the Go behaviour exactly:

* Frame-size arithmetic in :meth:`SetSize` and :meth:`string` uses
  ``activeTabStyle.GetVerticalFrameSize()`` (== 2) and
  ``windowStyle.GetVerticalFrameSize()`` (== 1) / ``GetHorizontalFrameSize()``
  (== 2), which the Python lipgloss shim reproduces exactly.
* The ``Tab`` struct exists in the Go source but is unused; it is ported for
  surface parity.
* Scroll error logging routes through :data:`claude_squad.log.InfoLog`; that
  package var is ``None`` until ``log.Initialize()`` runs (mirroring Go's
  uninitialised ``*log.Logger``), so the calls are guarded.
* The pane interface methods are invoked under their Go names
  (``SetSize``/``UpdateContent``/``SetDiff``/``ScrollUp``/``ScrollDown``/
  ``String``/``Attach``/``Close``/``CloseForInstance``/``IsScrolling``/
  ``ResetToNormalMode``) to match the sibling panes' PascalCase aliases.
* :meth:`view` is the Pythonic alias of Go's ``String`` (the renderer); the
  ``Update*`` family mirrors Go's ``UpdatePreview``/``UpdateDiff``/
  ``UpdateTerminal``.

Not thread-safe (matches the Go pointer-receiver, lock-free original); the
underlying :class:`TerminalPane` carries its own lock.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

import lipgloss

from claude_squad import log
from claude_squad.session.instance import Instance
from claude_squad.ui.diff import DiffPane
from claude_squad.ui.preview import PreviewPane
from claude_squad.ui.terminal import TerminalPane

__all__ = [
    "PreviewTab",
    "DiffTab",
    "TerminalTab",
    "Tab",
    "TabbedWindow",
    "NewTabbedWindow",
    "new_tabbed_window",
    "AdjustPreviewWidth",
    "adjust_preview_width",
    "tab_border_with_bottom",
    "highlight_color",
    "inactive_tab_border",
    "active_tab_border",
    "inactive_tab_style",
    "active_tab_style",
    "window_style",
]


# --- Tab index constants (Go iota enum) --------------------------------------
PreviewTab: int = 0
DiffTab: int = 1
TerminalTab: int = 2


def tab_border_with_bottom(left: str, middle: str, right: str) -> lipgloss.Border:
    """Return a rounded border with custom bottom glyphs (Go ``tabBorderWithBottom``).

    Starts from :func:`lipgloss.RoundedBorder` and overrides ``bottom_left``,
    ``bottom``, and ``bottom_right`` with ``left`` / ``middle`` / ``right``
    respectively; all other edges/corners are inherited from the rounded preset.
    """
    border = lipgloss.RoundedBorder()
    border.bottom_left = left
    border.bottom = middle
    border.bottom_right = right
    return border


# --- Module-level styles / borders (Go package-level vars) -------------------
inactive_tab_border = tab_border_with_bottom("┴", "─", "┴")
active_tab_border = tab_border_with_bottom("┘", " ", "└")

#: Adaptive purple highlight: ``#874BFD`` on light terminals, ``#7D56F4`` on dark.
highlight_color = lipgloss.AdaptiveColor(light="#874BFD", dark="#7D56F4")

inactive_tab_style = (
    lipgloss.NewStyle()
    .border(inactive_tab_border, True)
    .border_foreground(highlight_color)
    .align_horizontal(lipgloss.Center)
)
active_tab_style = (
    inactive_tab_style.border(active_tab_border, True).align_horizontal(
        lipgloss.Center
    )
)
window_style = (
    lipgloss.NewStyle()
    .border_foreground(highlight_color)
    .border(lipgloss.NormalBorder(), False, True, True, True)
)


@dataclass
class Tab:
    """Unused tab descriptor kept for surface parity (Go ``Tab`` struct).

    ``Render`` mirrors Go's ``func(width int, height int) string``.  Neither field
    is referenced by the actual rendering path; the implementation uses the
    string tab names and delegates to the pane objects.
    """

    Name: str = ""
    Render: Optional[Callable[[int, int], str]] = None


def adjust_preview_width(width: int) -> int:
    """Return 90% of ``width`` (Go ``AdjustPreviewWidth``).

    Exactly ``int(float64(width) * 0.9)`` -- truncating toward zero, matching
    Go's ``int(...)`` conversion of the float product.
    """
    return int(float(width) * 0.9)


# Go-name alias.
AdjustPreviewWidth = adjust_preview_width


class TabbedWindow:
    """Tabbed container hosting the Preview / Diff / Terminal panes.

    Fields mirror the Go struct exactly:

    * ``tabs``      -- ``["Preview", "Diff", "Terminal"]``.
    * ``active_tab``-- index into ``tabs`` (0..2); defaults to 0 (PreviewTab).
    * ``height`` / ``width`` -- layout dimensions (``width`` already adjusted to
      90% in :meth:`set_size`); both default to 0 until :meth:`set_size`.
    * ``preview`` / ``diff`` / ``terminal`` -- the three managed panes.
    * ``instance`` -- the currently selected session instance (may be ``None``).
    """

    def __init__(
        self,
        preview: PreviewPane,
        diff: DiffPane,
        terminal: TerminalPane,
    ) -> None:
        self.tabs: List[str] = ["Preview", "Diff", "Terminal"]
        self.active_tab: int = 0
        self.height: int = 0
        self.width: int = 0
        self.preview: PreviewPane = preview
        self.diff: DiffPane = diff
        self.terminal: TerminalPane = terminal
        self.instance: Optional[Instance] = None

    # --- instance ------------------------------------------------------------
    def set_instance(self, instance: Optional[Instance]) -> None:
        """Store the current session instance (Go ``SetInstance``). May be ``None``."""
        self.instance = instance

    # --- sizing --------------------------------------------------------------
    def set_size(self, width: int, height: int) -> None:
        """Resize the window and propagate content dimensions (Go ``SetSize``).

        ``width`` is first reduced to 90% via :func:`adjust_preview_width`.  The
        content height subtracts the tab bar height
        (``activeTabStyle.GetVerticalFrameSize() + 1``), the window frame
        (``windowStyle.GetVerticalFrameSize()``), and an additional 2 (newline +
        spacing).  The content width subtracts the window horizontal frame.  The
        computed ``(contentWidth, contentHeight)`` is forwarded to all three
        panes (even though only the active one is displayed), exactly as Go does.
        """
        self.width = adjust_preview_width(width)
        self.height = height

        # Calculate the content height by subtracting:
        # 1. Tab height (including border and padding)
        # 2. Window style vertical frame size
        # 3. Additional padding/spacing (2 for the newline and spacing)
        tab_height = active_tab_style.get_vertical_frame_size() + 1
        content_height = (
            height - tab_height - window_style.get_vertical_frame_size() - 2
        )
        content_width = self.width - window_style.get_horizontal_frame_size()

        self.preview.SetSize(content_width, content_height)
        self.diff.SetSize(content_width, content_height)
        self.terminal.SetSize(content_width, content_height)

    def get_preview_size(self) -> Tuple[int, int]:
        """Return the preview pane's ``(width, height)`` (Go ``GetPreviewSize``)."""
        return self.preview.width, self.preview.height

    # --- tab navigation ------------------------------------------------------
    def toggle(self) -> None:
        """Advance to the next tab cyclically (Go ``Toggle``).

        ``active_tab = (active_tab + 1) % len(tabs)`` -- Preview -> Diff ->
        Terminal -> Preview.
        """
        self.active_tab = (self.active_tab + 1) % len(self.tabs)

    # --- content updates -----------------------------------------------------
    def update_preview(self, instance: Optional[Instance]) -> Optional[Exception]:
        """Update the preview pane iff the Preview tab is active (Go ``UpdatePreview``).

        Returns ``None`` (no update) when the active tab is not Preview; otherwise
        delegates to ``preview.UpdateContent`` and propagates any raised error as
        the return value's Go-equivalent (``UpdateContent`` returns ``None`` and
        lets exceptions bubble, matching the sibling pane).
        """
        if self.active_tab != PreviewTab:
            return None
        return self.preview.UpdateContent(instance)

    def update_diff(self, instance: Optional[Instance]) -> None:
        """Update the diff pane iff the Diff tab is active (Go ``UpdateDiff``).

        No return value; errors are handled internally by the diff pane.
        """
        if self.active_tab != DiffTab:
            return
        self.diff.SetDiff(instance)

    def update_terminal(self, instance: Optional[Instance]) -> Optional[Exception]:
        """Update the terminal pane iff the Terminal tab is active (Go ``UpdateTerminal``).

        Returns ``None`` when the active tab is not Terminal; otherwise delegates
        to ``terminal.UpdateContent`` and returns its ``Optional[Exception]``.
        """
        if self.active_tab != TerminalTab:
            return None
        return self.terminal.UpdateContent(instance)

    # --- preview reset -------------------------------------------------------
    def reset_preview_to_normal_mode(
        self, instance: Optional[Instance]
    ) -> Optional[Exception]:
        """Reset the preview pane to normal mode (Go ``ResetPreviewToNormalMode``).

        Delegates directly to ``preview.ResetToNormalMode`` regardless of which
        tab is active.
        """
        return self.preview.ResetToNormalMode(instance)

    # --- scrolling -----------------------------------------------------------
    def scroll_up(self) -> None:
        """Dispatch a scroll-up to the active pane (Go ``ScrollUp``).

        * PreviewTab  -> ``preview.ScrollUp(instance)``; errors logged via
          ``"tabbed window failed to scroll up: %v"``.
        * DiffTab     -> ``diff.ScrollUp()`` (no error handling).
        * TerminalTab -> ``terminal.ScrollUp()``; errors logged via
          ``"tabbed window failed to scroll terminal up: %v"``.
        """
        if self.active_tab == PreviewTab:
            err = self.preview.ScrollUp(self.instance)
            if err is not None and log.InfoLog is not None:
                log.InfoLog.Printf("tabbed window failed to scroll up: %v", err)
        elif self.active_tab == DiffTab:
            self.diff.ScrollUp()
        elif self.active_tab == TerminalTab:
            err = self.terminal.ScrollUp()
            if err is not None and log.InfoLog is not None:
                log.InfoLog.Printf(
                    "tabbed window failed to scroll terminal up: %v", err
                )

    def scroll_down(self) -> None:
        """Dispatch a scroll-down to the active pane (Go ``ScrollDown``).

        * PreviewTab  -> ``preview.ScrollDown(instance)``; errors logged via
          ``"tabbed window failed to scroll down: %v"``.
        * DiffTab     -> ``diff.ScrollDown()`` (no error handling).
        * TerminalTab -> ``terminal.ScrollDown()``; errors logged via
          ``"tabbed window failed to scroll terminal down: %v"``.
        """
        if self.active_tab == PreviewTab:
            err = self.preview.ScrollDown(self.instance)
            if err is not None and log.InfoLog is not None:
                log.InfoLog.Printf("tabbed window failed to scroll down: %v", err)
        elif self.active_tab == DiffTab:
            self.diff.ScrollDown()
        elif self.active_tab == TerminalTab:
            err = self.terminal.ScrollDown()
            if err is not None and log.InfoLog is not None:
                log.InfoLog.Printf(
                    "tabbed window failed to scroll terminal down: %v", err
                )

    # --- tab status queries --------------------------------------------------
    def is_in_preview_tab(self) -> bool:
        """``active_tab == PreviewTab`` (Go ``IsInPreviewTab``)."""
        return self.active_tab == PreviewTab

    def is_in_diff_tab(self) -> bool:
        """``active_tab == DiffTab`` (Go ``IsInDiffTab``)."""
        return self.active_tab == DiffTab

    def is_in_terminal_tab(self) -> bool:
        """``active_tab == TerminalTab`` (Go ``IsInTerminalTab``)."""
        return self.active_tab == TerminalTab

    def get_active_tab(self) -> int:
        """Return the active tab index 0..2 (Go ``GetActiveTab``)."""
        return self.active_tab

    # --- terminal management -------------------------------------------------
    def attach_terminal(self) -> Tuple[Optional[object], Optional[Exception]]:
        """Attach to the terminal tmux session (Go ``AttachTerminal``).

        Delegates to ``terminal.Attach`` and returns its
        ``(channel, Optional[Exception])`` pair.
        """
        return self.terminal.Attach()

    def cleanup_terminal(self) -> None:
        """Close all cached terminal sessions (Go ``CleanupTerminal``)."""
        self.terminal.Close()

    def cleanup_terminal_for_instance(self, title: str) -> None:
        """Close the cached terminal session for ``title`` (Go ``CleanupTerminalForInstance``)."""
        self.terminal.CloseForInstance(title)

    # --- scroll-mode queries -------------------------------------------------
    def is_preview_in_scroll_mode(self) -> bool:
        """Whether the preview pane is in scroll mode (Go ``IsPreviewInScrollMode``).

        Reads ``preview.isScrolling`` (exposed in the port as the ``is_scrolling``
        property).
        """
        return self.preview.is_scrolling

    def is_terminal_in_scroll_mode(self) -> bool:
        """Whether the terminal pane is in scroll mode (Go ``IsTerminalInScrollMode``)."""
        return self.terminal.IsScrolling()

    def reset_terminal_to_normal_mode(self) -> None:
        """Exit scroll mode on the terminal pane (Go ``ResetTerminalToNormalMode``)."""
        self.terminal.ResetToNormalMode()

    # --- rendering -----------------------------------------------------------
    def string(self) -> str:
        """Render the tab bar + bordered content area (Go ``String``).

        Returns ``""`` when either dimension is 0.  Otherwise:

        1. Compute the tab widths from ``width + windowStyle.GetHorizontalFrameSize()``,
           splitting equally across the three tabs with the last tab absorbing the
           rounding remainder.
        2. Render each tab with active/inactive styling, mutating the junction
           corner glyph for the first/last tab per active/inactive state.
        3. Select the active pane's content via its ``String``.
        4. Place the content (left/top) inside the remaining height and wrap it in
           ``windowStyle``.
        5. Join ``"\\n"``, the tab row, and the window vertically (left-aligned).
        """
        if self.width == 0 or self.height == 0:
            return ""

        rendered_tabs: List[str] = []

        total_tab_width = self.width + window_style.get_horizontal_frame_size()
        tab_width = total_tab_width // len(self.tabs)
        last_tab_width = total_tab_width - tab_width * (len(self.tabs) - 1)
        # get padding border margin size + 1 for character height
        tab_height = active_tab_style.get_vertical_frame_size() + 1

        for i, t in enumerate(self.tabs):
            width = tab_width
            if i == len(self.tabs) - 1:
                width = last_tab_width

            is_first = i == 0
            is_last = i == len(self.tabs) - 1
            is_active = i == self.active_tab
            if is_active:
                style = active_tab_style
            else:
                style = inactive_tab_style

            border, _, _, _, _ = style.get_border()
            if is_first and is_active:
                border.bottom_left = "│"
            elif is_first:
                border.bottom_left = "├"
            elif is_last and is_active:
                border.bottom_right = "│"
            elif is_last:
                border.bottom_right = "┤"
            style = style.border(border)
            style = style.width(width - style.get_horizontal_frame_size())
            rendered_tabs.append(style.render(t))

        row = lipgloss.JoinHorizontal(lipgloss.Top, *rendered_tabs)

        if self.active_tab == PreviewTab:
            content = self.preview.String()
        elif self.active_tab == DiffTab:
            content = self.diff.String()
        elif self.active_tab == TerminalTab:
            content = self.terminal.String()
        else:
            content = ""

        window = window_style.render(
            lipgloss.Place(
                self.width,
                self.height - 2 - window_style.get_vertical_frame_size() - tab_height,
                lipgloss.Left,
                lipgloss.Top,
                content,
            )
        )

        return lipgloss.JoinVertical(lipgloss.Left, "\n", row, window)

    def view(self) -> str:
        """Alias for :meth:`string` (Pythonic ``View`` mirroring Go's ``String``)."""
        return self.string()

    def __str__(self) -> str:
        return self.string()

    # --- Go-name aliases (PascalCase parity) ---------------------------------
    SetInstance = set_instance
    SetSize = set_size
    GetPreviewSize = get_preview_size
    Toggle = toggle
    UpdatePreview = update_preview
    UpdateDiff = update_diff
    UpdateTerminal = update_terminal
    ResetPreviewToNormalMode = reset_preview_to_normal_mode
    ScrollUp = scroll_up
    ScrollDown = scroll_down
    IsInPreviewTab = is_in_preview_tab
    IsInDiffTab = is_in_diff_tab
    IsInTerminalTab = is_in_terminal_tab
    GetActiveTab = get_active_tab
    AttachTerminal = attach_terminal
    CleanupTerminal = cleanup_terminal
    CleanupTerminalForInstance = cleanup_terminal_for_instance
    IsPreviewInScrollMode = is_preview_in_scroll_mode
    IsTerminalInScrollMode = is_terminal_in_scroll_mode
    ResetTerminalToNormalMode = reset_terminal_to_normal_mode
    String = string
    View = view


def new_tabbed_window(
    preview: PreviewPane,
    diff: DiffPane,
    terminal: TerminalPane,
) -> TabbedWindow:
    """Construct a :class:`TabbedWindow` (Go ``NewTabbedWindow``).

    Initialises ``tabs`` to ``["Preview", "Diff", "Terminal"]``, stores the three
    panes, sets ``active_tab`` to 0, and leaves ``width``/``height`` at 0 and
    ``instance`` at ``None`` (must be configured via :meth:`set_size` /
    :meth:`set_instance`).
    """
    return TabbedWindow(preview, diff, terminal)


# Go-name alias.
NewTabbedWindow = new_tabbed_window
