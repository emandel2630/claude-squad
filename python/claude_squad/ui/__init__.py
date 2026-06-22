"""UI package for claude-squad.

Python port of the Go ``ui`` package.  This module aggregates and re-exports
the public symbols of every UI submodule so callers (notably ``app.py``) can
use them through a single namespace, mirroring how the Go ``ui`` package
exposes :class:`List`, :func:`NewList`, :class:`Menu`, :class:`TabbedWindow`,
:class:`DiffPane`, :class:`PreviewPane`, :class:`TerminalPane`, :class:`ErrBox`,
``FallBackText``, the tab-index constants and the menu-state constants.

Each submodule declares its own ``__all__``; this package re-exports the union
of those (plus ``FallBackText`` from :mod:`consts`, which has no ``__all__``).
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# consts -- has no __all__; its single public symbol is the ASCII banner.
# ---------------------------------------------------------------------------
from .consts import FallBackText

# ---------------------------------------------------------------------------
# err -- the centred red error box.
# ---------------------------------------------------------------------------
from .err import ErrBox, NewErrBox, err_style

# ---------------------------------------------------------------------------
# diff -- the diff pane and diff colourisation helpers.
# ---------------------------------------------------------------------------
from .diff import (
    AdditionStyle,
    DeletionStyle,
    DiffPane,
    HunkStyle,
    NewDiffPane,
    colorize_diff,
    new_diff_pane,
)

# ---------------------------------------------------------------------------
# preview -- the preview pane and its tick primitives.
# ---------------------------------------------------------------------------
from .preview import (
    PREVIEW_TICK_INTERVAL,
    NewPreviewPane,
    PreviewPane,
    preview_pane_style,
    preview_tick_cmd,
    previewTickMsg,
)

# ---------------------------------------------------------------------------
# menu -- the bottom menu, its state enum and tab-index constants.
# ---------------------------------------------------------------------------
from .menu import (
    DiffTab,
    HIGHLIGHT_DURATION,
    Menu,
    MenuKeyupMsg,
    MenuState,
    NewMenu,
    PreviewTab,
    StateDefault,
    StateEmpty,
    StateNewInstance,
    StatePrompt,
    TerminalTab,
)

# ---------------------------------------------------------------------------
# terminal -- the terminal pane.
# ---------------------------------------------------------------------------
from .terminal import (
    NewTerminalPane,
    TerminalPane,
    new_terminal_pane,
    terminal_footer_style,
    terminal_pane_style,
)

# ---------------------------------------------------------------------------
# list -- the instances list and its renderer / styles.
# ---------------------------------------------------------------------------
from .list import (
    AdjustPreviewWidth,
    InstanceRenderer,
    List,
    NewList,
    added_lines_style,
    adjust_preview_width,
    auto_yes_style,
    branchIcon,
    list_desc_style,
    main_title,
    new_list,
    paused_style,
    pausedIcon,
    ready_style,
    readyIcon,
    removed_lines_style,
    selected_desc_style,
    selected_title_style,
    title_style,
)

# ---------------------------------------------------------------------------
# tabbed_window -- the tabbed window wrapping the preview/diff/terminal panes.
#
# Note: ``PreviewTab`` / ``DiffTab`` / ``TerminalTab`` / ``AdjustPreviewWidth``
# / ``adjust_preview_width`` are also exported by :mod:`menu` and :mod:`list`
# with identical values; importing them here last is harmless (same objects /
# equal constants).
# ---------------------------------------------------------------------------
from .tabbed_window import (
    Tab,
    TabbedWindow,
    NewTabbedWindow,
    active_tab_border,
    active_tab_style,
    highlight_color,
    inactive_tab_border,
    inactive_tab_style,
    new_tabbed_window,
    tab_border_with_bottom,
    window_style,
)

__all__ = [
    # consts
    "FallBackText",
    # err
    "ErrBox",
    "NewErrBox",
    "err_style",
    # diff
    "AdditionStyle",
    "DeletionStyle",
    "HunkStyle",
    "DiffPane",
    "NewDiffPane",
    "new_diff_pane",
    "colorize_diff",
    # preview
    "PreviewPane",
    "NewPreviewPane",
    "preview_pane_style",
    "PREVIEW_TICK_INTERVAL",
    "previewTickMsg",
    "preview_tick_cmd",
    # menu
    "MenuState",
    "StateDefault",
    "StateEmpty",
    "StateNewInstance",
    "StatePrompt",
    "Menu",
    "NewMenu",
    "MenuKeyupMsg",
    "HIGHLIGHT_DURATION",
    # terminal
    "TerminalPane",
    "NewTerminalPane",
    "new_terminal_pane",
    "terminal_pane_style",
    "terminal_footer_style",
    # list
    "readyIcon",
    "pausedIcon",
    "branchIcon",
    "ready_style",
    "added_lines_style",
    "removed_lines_style",
    "paused_style",
    "title_style",
    "list_desc_style",
    "selected_title_style",
    "selected_desc_style",
    "main_title",
    "auto_yes_style",
    "InstanceRenderer",
    "List",
    "NewList",
    "new_list",
    # tabbed_window
    "Tab",
    "TabbedWindow",
    "NewTabbedWindow",
    "new_tabbed_window",
    "tab_border_with_bottom",
    "highlight_color",
    "inactive_tab_border",
    "active_tab_border",
    "inactive_tab_style",
    "active_tab_style",
    "window_style",
    # tab-index constants (shared by menu / tabbed_window)
    "PreviewTab",
    "DiffTab",
    "TerminalTab",
    # preview-width helper (shared by list / tabbed_window)
    "AdjustPreviewWidth",
    "adjust_preview_width",
]
