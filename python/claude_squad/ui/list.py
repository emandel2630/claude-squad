"""List UI component (``ui/list.go`` port).

Faithful Python port of ``github.com/smtg-ai/claude-squad/ui/list.go``.  A
:class:`List` manages a collection of :class:`~claude_squad.session.instance.Instance`
objects with selection state, navigation, reordering and rendering, while an
:class:`InstanceRenderer` renders each individual instance row (status spinner,
title, git branch and diff statistics).

Go source of record (``ui/list.go``):

    type List struct {
        items         []*session.Instance
        selectedIdx   int
        height, width int
        renderer      *InstanceRenderer
        autoyes       bool
        repos         map[string]int
    }

    type InstanceRenderer struct {
        spinner *spinner.Model
        width   int
    }

This module mirrors the Go component pattern exactly: ``New*`` constructor,
``SetSize``, ``Update``-style mutators, and ``View``/``String`` rendering.
Method behaviour, geometry math (via the lipgloss layout primitives), scrolling
and the rendered layout match the Go source.  All width math is ANSI- and
wide-char-aware via :mod:`ansi` (``runewidth`` equivalent).

Fidelity contract (design/contracts.md §i):

    List diff stats: ``+{Added},-{Removed} `` added ``#51bd73``, removed
    ``#de613e``.  Tab highlight / overlay colours belong to sibling components.

EXACT colours preserved from the Go source:

    * ``readyStyle`` / ``addedLinesStyle`` foreground ``#51bd73`` (green).
    * ``removedLinesStyle`` foreground ``#de613e`` (orange-red).
    * ``pausedStyle`` foreground ``#888888`` (gray).
    * ``mainTitle`` background palette ``62`` / foreground palette ``230``.
    * selected title/desc + auto-yes background ``#dde4f0``.

EXACT visible strings preserved:

    * ``readyIcon = "● "``, ``pausedIcon = "⏸ "``, ``branchIcon = "Ꮧ"``.
    * title text ``" Instances "``, auto-yes text ``" auto-yes "``.
"""

from __future__ import annotations

from typing import Callable, Dict, List as _List, Optional

import ansi
import lipgloss

from claude_squad import log
from claude_squad.session import instance as _instance
from claude_squad.session.instance import Instance
from claude_squad.session.storage import Status

__all__ = [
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
    "AdjustPreviewWidth",
    "adjust_preview_width",
    "InstanceRenderer",
    "List",
    "NewList",
    "new_list",
]


# ---------------------------------------------------------------------------
# Icons & text (exact visible strings)
# ---------------------------------------------------------------------------

# Bullet point (2 runes incl. trailing space) for the Ready status.
readyIcon = "● "
# Pause button (2 runes incl. trailing space) for the Paused status.
pausedIcon = "⏸ "
# Cherokee letter Ꮧ (1 rune) used as the branch-line separator glyph.
# ``ɹ`` and ``ɻ`` are other options (per the Go comment).
branchIcon = "Ꮧ"


# ---------------------------------------------------------------------------
# Styles (exact colours from the Go source)
# ---------------------------------------------------------------------------

# Green ``#51bd73`` for the Ready status icon.
ready_style = lipgloss.NewStyle().foreground(
    lipgloss.AdaptiveColor(light="#51bd73", dark="#51bd73")
)

# Green ``#51bd73`` for added diff lines.
added_lines_style = lipgloss.NewStyle().foreground(
    lipgloss.AdaptiveColor(light="#51bd73", dark="#51bd73")
)

# Orange-red ``#de613e`` for removed diff lines (a fixed ``lipgloss.Color``).
removed_lines_style = lipgloss.NewStyle().foreground(lipgloss.Color("#de613e"))

# Gray ``#888888`` for the Paused status icon.
paused_style = lipgloss.NewStyle().foreground(
    lipgloss.AdaptiveColor(light="#888888", dark="#888888")
)

# Unselected title (top-padded) and description (bottom-padded) styles.
title_style = (
    lipgloss.NewStyle()
    .padding(1, 1, 0, 1)
    .foreground(lipgloss.AdaptiveColor(light="#1a1a1a", dark="#dddddd"))
)

list_desc_style = (
    lipgloss.NewStyle()
    .padding(0, 1, 1, 1)
    .foreground(lipgloss.AdaptiveColor(light="#A49FA5", dark="#777777"))
)

# Selected title/description: light-blue ``#dde4f0`` background, dark text.
selected_title_style = (
    lipgloss.NewStyle()
    .padding(1, 1, 0, 1)
    .background(lipgloss.Color("#dde4f0"))
    .foreground(lipgloss.AdaptiveColor(light="#1a1a1a", dark="#1a1a1a"))
)

selected_desc_style = (
    lipgloss.NewStyle()
    .padding(0, 1, 1, 1)
    .background(lipgloss.Color("#dde4f0"))
    .foreground(lipgloss.AdaptiveColor(light="#1a1a1a", dark="#1a1a1a"))
)

# Main " Instances " title banner: palette 62 background, palette 230 fg.
main_title = (
    lipgloss.NewStyle()
    .background(lipgloss.Color("62"))
    .foreground(lipgloss.Color("230"))
)

# " auto-yes " banner: light-blue background, dark text.
auto_yes_style = (
    lipgloss.NewStyle()
    .background(lipgloss.Color("#dde4f0"))
    .foreground(lipgloss.Color("#1a1a1a"))
)


# ---------------------------------------------------------------------------
# Helper: AdjustPreviewWidth
# ---------------------------------------------------------------------------


def adjust_preview_width(width: int) -> int:
    """Adjust ``width`` to 90% of the provided width (integer truncation).

    Mirrors ``ui/tabbed_window.go``'s ``AdjustPreviewWidth`` (``int(float64(width)
    * 0.9)``).  Defined here so :mod:`list` is self-contained; the canonical home
    is ``tabbed_window`` (a later port may re-export this).
    """
    return int(float(width) * 0.9)


# Go-name alias.
AdjustPreviewWidth = adjust_preview_width


# ---------------------------------------------------------------------------
# InstanceRenderer
# ---------------------------------------------------------------------------


class InstanceRenderer:
    """Renders individual :class:`Instance` rows (Go ``InstanceRenderer``).

    Holds a shared :class:`bubbles.spinner.Spinner` (by reference, so the
    animation advances globally) and the width available for rendering (already
    adjusted via :func:`adjust_preview_width`).
    """

    __slots__ = ("spinner", "width")

    def __init__(self, spinner) -> None:
        self.spinner = spinner
        self.width: int = 0

    def set_width(self, width: int) -> None:
        """Store the adjusted (90%) rendering width (Go ``setWidth``)."""
        self.width = adjust_preview_width(width)

    # Go-name alias.
    setWidth = set_width  # noqa: N815 - Go-name alias

    def render(
        self,
        i: Instance,
        idx: int,
        selected: bool,
        has_multiple_repos: bool,
    ) -> str:
        """Render a single instance as a multi-line string (Go ``Render``).

        :param i: the instance to render.
        :param idx: the 1-based display index.
        :param selected: whether this instance is currently selected.
        :param has_multiple_repos: whether the list spans multiple repos
            (controls whether the repo name is appended to the branch).
        """
        prefix = " {}. ".format(idx)
        if idx >= 10:
            prefix = prefix[: len(prefix) - 1]

        title_s = selected_title_style
        desc_s = selected_desc_style
        if not selected:
            title_s = title_style
            desc_s = list_desc_style

        # Add spinner next to the title if it's running, or a status icon.
        join = ""
        status = i.Status
        if status in (Status.Running, Status.Loading):
            join = "{} ".format(self.spinner.view())
        elif status == Status.Ready:
            join = ready_style.render(readyIcon)
        elif status == Status.Paused:
            join = paused_style.render(pausedIcon)

        # Cut the title if it's too long.
        title_text = i.Title
        width_avail = self.width - 3 - ansi.printable_width(prefix) - 1
        if width_avail > 0 and ansi.printable_width(title_text) > width_avail:
            title_text = ansi.truncate(title_text, width_avail - 3, "...")

        title = title_s.render(
            lipgloss.join_horizontal(
                lipgloss.Left,
                lipgloss.place(
                    self.width - 3,
                    1,
                    lipgloss.Left,
                    lipgloss.Center,
                    "{} {}".format(prefix, title_text),
                ),
                " ",
                join,
            )
        )

        stat = i.GetDiffStats()

        added_diff = ""
        removed_diff = ""
        diff = ""
        if stat is None or stat.Error is not None or stat.IsEmpty():
            # Don't show diff stats if there's an error or if they don't exist.
            added_diff = ""
            removed_diff = ""
            diff = ""
        else:
            added_diff = "+{}".format(stat.Added)
            removed_diff = "-{} ".format(stat.Removed)
            diff = lipgloss.join_horizontal(
                lipgloss.Center,
                added_lines_style.background(desc_s.get_background()).render(added_diff),
                lipgloss.Style()
                .background(desc_s.get_background())
                .foreground(desc_s.get_foreground())
                .render(","),
                removed_lines_style.background(desc_s.get_background()).render(removed_diff),
            )

        remaining_width = self.width
        remaining_width -= ansi.printable_width(prefix)
        remaining_width -= ansi.printable_width(branchIcon)
        remaining_width -= 2  # for the literal " " and "-" in the branchLine format string

        diff_width = ansi.printable_width(added_diff) + ansi.printable_width(removed_diff)
        if diff_width > 0:
            diff_width += 1

        # Use fixed width for diff stats to avoid layout issues.
        remaining_width -= diff_width

        branch = i.Branch
        if i.Started() and has_multiple_repos:
            try:
                repo_name = i.RepoName()
            except Exception as err:  # noqa: BLE001 - mirror Go log-and-continue
                log.ErrorLog.Printf(
                    "could not get repo name in instance renderer: %v", err
                )
            else:
                branch += " ({})".format(repo_name)

        # Don't show branch if there's no space for it. Or show ellipsis if it's
        # too long.
        branch_width = ansi.printable_width(branch)
        if remaining_width < 0:
            branch = ""
        elif remaining_width < branch_width:
            if remaining_width < 3:
                branch = ""
            else:
                # remainingWidth is at least 4 and branch is longer, so safe.
                branch = ansi.truncate(branch, remaining_width - 3, "...")
        remaining_width -= ansi.printable_width(branch)

        # Add spaces to fill the remaining width.
        spaces = ""
        if remaining_width > 0:
            spaces = " " * remaining_width

        branch_line = "{} {}-{}{}{}".format(
            " " * len(prefix), branchIcon, branch, spaces, diff
        )

        # Join title and subtitle.
        text = lipgloss.join_vertical(
            lipgloss.Left,
            title,
            desc_s.render(branch_line),
        )

        return text

    # Go-name alias.
    Render = render  # noqa: N815 - Go-name alias


# ---------------------------------------------------------------------------
# List
# ---------------------------------------------------------------------------


class List:
    """A selectable, navigable list of session instances (Go ``List``).

    Fields mirror the Go struct: ``items`` (the instances), ``selectedIdx`` (the
    0-based selection), ``width``/``height`` (terminal dimensions set via
    :meth:`set_size`), ``renderer`` (the shared :class:`InstanceRenderer`),
    ``autoyes`` (auto-accept-prompts flag) and ``repos`` (repo-name -> count map,
    used to decide whether to show the repo name on each row).
    """

    __slots__ = ("items", "selectedIdx", "height", "width", "renderer", "autoyes", "repos")

    def __init__(self, spinner, auto_yes: bool) -> None:
        self.items: _List[Instance] = []
        self.selectedIdx: int = 0
        self.height: int = 0
        self.width: int = 0
        self.renderer: InstanceRenderer = InstanceRenderer(spinner=spinner)
        self.autoyes: bool = auto_yes
        # Map of repo name to number of instances using it.  Used to display the
        # repo name only if there are multiple repos in play.
        self.repos: Dict[str, int] = {}

    # -- sizing -----------------------------------------------------------
    def set_size(self, width: int, height: int) -> None:
        """Set the height and width of the list (Go ``SetSize``)."""
        self.width = width
        self.height = height
        self.renderer.set_width(width)

    def set_session_preview_size(self, width: int, height: int) -> Optional[Exception]:
        """Propagate the preview size to all started, non-paused instances.

        Mirrors Go ``SetSessionPreviewSize``: iterates instances, skipping any
        that are not started or are paused, calls ``SetPreviewSize`` on the rest,
        and accumulates errors (Go ``errors.Join``).  Returns a combined
        :class:`Exception` (or ``None`` if all succeed).
        """
        errs: _List[str] = []
        for idx, item in enumerate(self.items):
            if not item.Started() or item.Paused():
                continue
            try:
                item.SetPreviewSize(width, height)
            except Exception as inner_err:  # noqa: BLE001 - accumulate like errors.Join
                errs.append(
                    "could not set preview size for instance {}: {}".format(idx, inner_err)
                )
        if not errs:
            return None
        return RuntimeError("\n".join(errs))

    def num_instances(self) -> int:
        """Return the total count of instances (Go ``NumInstances``)."""
        return len(self.items)

    # -- rendering --------------------------------------------------------
    def string(self) -> str:
        """Render the entire list to a single string (Go ``String``)."""
        title_text = " Instances "
        auto_yes_text = " auto-yes "

        parts: _List[str] = []
        # Write the title (two leading newlines).
        parts.append("\n")
        parts.append("\n")

        # Write the title line.  Add padding of 2 because the border on list
        # items adds some extra characters.
        title_width = adjust_preview_width(self.width) + 2
        if not self.autoyes:
            parts.append(
                lipgloss.place(
                    title_width,
                    1,
                    lipgloss.Left,
                    lipgloss.Bottom,
                    main_title.render(title_text),
                )
            )
        else:
            title = lipgloss.place(
                title_width // 2,
                1,
                lipgloss.Left,
                lipgloss.Bottom,
                main_title.render(title_text),
            )
            auto_yes = lipgloss.place(
                title_width - (title_width // 2),
                1,
                lipgloss.Right,
                lipgloss.Bottom,
                auto_yes_style.render(auto_yes_text),
            )
            parts.append(lipgloss.join_horizontal(lipgloss.Top, title, auto_yes))

        parts.append("\n")
        parts.append("\n")

        # Render the list.
        has_multiple_repos = len(self.repos) > 1
        for i, item in enumerate(self.items):
            parts.append(
                self.renderer.render(item, i + 1, i == self.selectedIdx, has_multiple_repos)
            )
            if i != len(self.items) - 1:
                parts.append("\n\n")

        return lipgloss.place(
            self.width, self.height, lipgloss.Left, lipgloss.Top, "".join(parts)
        )

    def view(self) -> str:
        """Alias for :meth:`string` (the rendered view of the list)."""
        return self.string()

    # -- navigation -------------------------------------------------------
    def down(self) -> None:
        """Select the next item, wrapping to the first (Go ``Down``)."""
        if len(self.items) == 0:
            return
        if self.selectedIdx < len(self.items) - 1:
            self.selectedIdx += 1
        else:
            self.selectedIdx = 0

    def up(self) -> None:
        """Select the previous item, wrapping to the last (Go ``Up``)."""
        if len(self.items) == 0:
            return
        if self.selectedIdx > 0:
            self.selectedIdx -= 1
        else:
            self.selectedIdx = len(self.items) - 1

    def kill(self) -> None:
        """Terminate the selected instance and remove it (Go ``Kill``).

        Kills the instance's tmux session (logging on failure), unregisters its
        repo name, and removes it from the list.  If the deleted instance was the
        last in the list, the selection is moved up *after* removal (mirroring
        Go's ``defer l.Up()``), keeping ``selectedIdx`` valid.
        """
        if len(self.items) == 0:
            return
        target_instance = self.items[self.selectedIdx]

        # Kill the tmux session.
        try:
            target_instance.Kill()
        except Exception as err:  # noqa: BLE001 - mirror Go log-and-continue
            log.ErrorLog.Printf("could not kill instance: %v", err)

        # If you delete the last one in the list, select the previous one. Go
        # defers this so it runs after the slice removal below.
        defer_up = self.selectedIdx == len(self.items) - 1

        # Unregister the repo name.
        try:
            repo_name = target_instance.RepoName()
        except Exception as err:  # noqa: BLE001 - mirror Go log-and-continue
            log.ErrorLog.Printf("could not get repo name: %v", err)
        else:
            self._rm_repo(repo_name)

        # Since there are items after this, the selectedIdx can stay the same.
        del self.items[self.selectedIdx]

        if defer_up:
            self.up()

    def attach(self):
        """Attach to the selected instance's tmux session (Go ``Attach``).

        Returns whatever the instance's ``Attach`` returns (a done channel /
        event and, in the Go signature, an error -- here surfaced as a raised
        exception, matching the instance port's convention).
        """
        target_instance = self.items[self.selectedIdx]
        return target_instance.Attach()

    # -- repo bookkeeping -------------------------------------------------
    def _add_repo(self, repo: str) -> None:
        """Register / increment the count of instances using ``repo`` (Go ``addRepo``)."""
        if repo not in self.repos:
            self.repos[repo] = 0
        self.repos[repo] += 1

    def _rm_repo(self, repo: str) -> None:
        """Decrement ``repo``'s count, deleting at 0 (Go ``rmRepo``)."""
        if repo not in self.repos:
            log.ErrorLog.Printf("repo %s not found", repo)
            return
        self.repos[repo] -= 1
        if self.repos[repo] == 0:
            del self.repos[repo]

    def add_instance(self, instance: Instance) -> Callable[[], None]:
        """Add an instance, returning a finalizer (Go ``AddInstance``).

        Appends the instance immediately.  The returned finalizer registers the
        instance's repo name (once it is started); call it immediately for
        restored / paused instances, or after the user finishes entering the
        title for newly created ones.
        """
        self.items.append(instance)

        def finalize() -> None:
            try:
                repo_name = instance.RepoName()
            except Exception as err:  # noqa: BLE001 - mirror Go log-and-return
                log.ErrorLog.Printf("could not get repo name: %v", err)
                return
            self._add_repo(repo_name)

        return finalize

    # -- selection --------------------------------------------------------
    def get_selected_instance(self) -> Optional[Instance]:
        """Return the selected instance, or ``None`` if empty (Go ``GetSelectedInstance``)."""
        if len(self.items) == 0:
            return None
        return self.items[self.selectedIdx]

    def set_selected_instance(self, idx: int) -> None:
        """Set the selected index; no-op if out of bounds (Go ``SetSelectedInstance``)."""
        if idx >= len(self.items):
            return
        self.selectedIdx = idx

    def select_instance(self, target: Instance) -> None:
        """Find and select ``target`` by identity (Go ``SelectInstance``)."""
        for i, inst in enumerate(self.items):
            if inst is target:
                self.set_selected_instance(i)
                return

    # -- reordering -------------------------------------------------------
    def move_up(self) -> bool:
        """Swap the selected instance with the one above it (Go ``MoveUp``).

        Returns ``False`` (no-op) when already at the top or the list has fewer
        than 2 items; otherwise swaps, decrements the selection, and returns
        ``True``.
        """
        if self.selectedIdx <= 0 or len(self.items) < 2:
            return False
        self.items[self.selectedIdx], self.items[self.selectedIdx - 1] = (
            self.items[self.selectedIdx - 1],
            self.items[self.selectedIdx],
        )
        self.selectedIdx -= 1
        return True

    def move_down(self) -> bool:
        """Swap the selected instance with the one below it (Go ``MoveDown``).

        Returns ``False`` (no-op) when already at the bottom or the list has
        fewer than 2 items; otherwise swaps, increments the selection, and
        returns ``True``.
        """
        if self.selectedIdx >= len(self.items) - 1 or len(self.items) < 2:
            return False
        self.items[self.selectedIdx], self.items[self.selectedIdx + 1] = (
            self.items[self.selectedIdx + 1],
            self.items[self.selectedIdx],
        )
        self.selectedIdx += 1
        return True

    def get_instances(self) -> _List[Instance]:
        """Return the underlying instances list (Go ``GetInstances``)."""
        return self.items

    # -- Go-name aliases --------------------------------------------------
    SetSize = set_size  # noqa: N815
    SetSessionPreviewSize = set_session_preview_size  # noqa: N815
    NumInstances = num_instances  # noqa: N815
    String = string  # noqa: N815
    View = view  # noqa: N815
    Down = down  # noqa: N815
    Up = up  # noqa: N815
    Kill = kill  # noqa: N815
    Attach = attach  # noqa: N815
    AddInstance = add_instance  # noqa: N815
    GetSelectedInstance = get_selected_instance  # noqa: N815
    SetSelectedInstance = set_selected_instance  # noqa: N815
    SelectInstance = select_instance  # noqa: N815
    MoveUp = move_up  # noqa: N815
    MoveDown = move_down  # noqa: N815
    GetInstances = get_instances  # noqa: N815


# ---------------------------------------------------------------------------
# Constructor
# ---------------------------------------------------------------------------


def new_list(spinner, auto_yes: bool) -> List:
    """Create and return a new empty :class:`List` (Go ``NewList``).

    ``items`` is an empty list (not ``None``), ``repos`` an empty map,
    ``selectedIdx`` 0, with the given ``spinner`` stored in the renderer and the
    ``auto_yes`` flag recorded.
    """
    return List(spinner=spinner, auto_yes=auto_yes)


# Go-name alias.
NewList = new_list
