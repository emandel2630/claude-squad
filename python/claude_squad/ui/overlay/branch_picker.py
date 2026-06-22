"""Branch picker overlay component (faithful port of ``ui/overlay/branchPicker.go``).

:class:`BranchPicker` is an embeddable, interactive UI component for selecting a
Git branch.  It does **not** hold the full branch list internally; instead,
results are provided asynchronously via :meth:`BranchPicker.set_results` after
each debounced search.  The conceptual data source for those results is
:func:`claude_squad.session.git.worktree_git.search_branches` (the caller runs
the search off the main loop and feeds the output back in), but -- exactly like
the Go source -- this component imports nothing from the git layer: it is a
pure, single-threaded view/controller over a list of branch names.

The component manages:

* search filter text with version tracking (for stale-result detection),
* cursor position for navigating a windowed list of up to 5 visible items,
* focus state (focused/blurred),
* rendering with coloured ANSI styling via lipgloss,
* keystroke handling (arrow keys, backspace, character input, space).

It returns the empty string for the ``"New branch (from HEAD)"`` selection, and
actual branch names for existing branches.

Naming: the Go source uses ``NewBranchPicker``/``SetWidth``/``Focus``/``Blur``/
``IsFocused``/``GetFilter``/``GetFilterVersion``/``HandleKeyPress``/
``SetResults``/``GetSelectedBranch``/``Render``.  Per the porting ground rules
("All public methods should be named with Python conventions (snake_case) but
maintain identical behavior") these are exposed here as :func:`new_branch_picker`
and snake_case methods, with behaviour identical to Go.

Colours match the contracts exactly: label/selected use overlay-family colour
``"62"`` (the same purple used for the overlay border family), filter text is
colour ``"7"`` (white), selected foreground is ``"0"`` (black on purple), and
dim text is ``"240"`` (dark grey).
"""

from __future__ import annotations

import lipgloss
import tea

__all__ = [
    "NEW_BRANCH_OPTION",
    "BranchPicker",
    "new_branch_picker",
]


# The first selectable item (when shown).  Returned as the empty string from
# :meth:`BranchPicker.get_selected_branch`.
NEW_BRANCH_OPTION = "New branch (from HEAD)"


class BranchPicker:
    """Embeddable component for selecting (or creating) a git branch.

    Results are supplied asynchronously via :meth:`set_results` after each
    debounced search; the component itself never lists branches.
    """

    def __init__(self) -> None:
        # current search results (from git), supplied via set_results
        self._results: list[str] = []
        # current filter text
        self._filter: str = ""
        # incremented on each filter change (stale-result detection)
        self._filter_version: int = 0
        # index into visible_items()
        self._cursor: int = 0
        self._focused: bool = False
        self._width: int = 0
        # whether to show the "New branch" option (true by default)
        self._show_new_branch: bool = True

    # ------------------------------------------------------------------
    # Geometry / focus
    # ------------------------------------------------------------------

    def set_width(self, w: int) -> None:
        """Store the rendering width (reserved for future use; no render effect)."""
        self._width = w

    def focus(self) -> None:
        """Give the branch picker focus."""
        self._focused = True

    def blur(self) -> None:
        """Remove focus from the branch picker."""
        self._focused = False

    def is_focused(self) -> bool:
        """Return whether the branch picker is focused."""
        return self._focused

    # ------------------------------------------------------------------
    # Filter accessors
    # ------------------------------------------------------------------

    def get_filter(self) -> str:
        """Return the current filter text."""
        return self._filter

    def get_filter_version(self) -> int:
        """Return a monotonically increasing version that changes on every edit.

        Used by async search handlers to tag results with the filter version
        they match, enabling stale-result detection in :meth:`set_results`.
        """
        return self._filter_version

    # ------------------------------------------------------------------
    # Key handling
    # ------------------------------------------------------------------

    def handle_key_press(self, msg: "tea.KeyMsg") -> tuple[bool, bool]:
        """Process a key event.

        Returns ``(consumed, filter_changed)``:

        * ``consumed`` -- whether the key was handled by this component (vs.
          passing it to the parent),
        * ``filter_changed`` -- whether the filter text was modified (the caller
          should then trigger an async search).

        Mirrors the Go ``switch msg.Type`` exactly.
        """
        t = msg.type
        if t == tea.KeyType.UP:
            if self._cursor > 0:
                self._cursor -= 1
            return True, False
        if t == tea.KeyType.DOWN:
            items = self.visible_items()
            if self._cursor < len(items) - 1:
                self._cursor += 1
            return True, False
        if t == tea.KeyType.BACKSPACE:
            if len(self._filter) > 0:
                # Rune-aware in Go via []rune; Python str is already Unicode.
                self._filter = self._filter[:-1]
                self._filter_version += 1
                return True, True
            return True, False
        if t == tea.KeyType.RUNES:
            self._filter += "".join(msg.runes)
            self._filter_version += 1
            return True, True
        if t == tea.KeyType.SPACE:
            self._filter += " "
            self._filter_version += 1
            return True, True
        return False, False

    # ------------------------------------------------------------------
    # Results
    # ------------------------------------------------------------------

    def set_results(self, branches: list[str], version: int) -> None:
        """Update the branch list with search results.

        ``version`` must match the current filter version for the results to be
        accepted (prevents stale updates from slower, earlier searches).  Also
        recomputes "New branch" visibility and clamps the cursor.
        """
        if version != self._filter_version:
            return  # stale results
        self._results = branches

        # Hide "New branch" when filter exactly matches a branch name
        # (case-insensitive).
        self._show_new_branch = True
        if self._filter != "":
            lower = self._filter.lower()
            for b in branches:
                if b.lower() == lower:
                    self._show_new_branch = False
                    break

        # Clamp cursor.
        items = self.visible_items()
        if self._cursor >= len(items):
            if len(items) > 0:
                self._cursor = len(items) - 1
            else:
                self._cursor = 0

    def visible_items(self) -> list[str]:
        """Return the list of items to display.

        "New branch (from HEAD)" appears first if shown; results follow in
        order.  May be empty when there are no results and the "New branch"
        option is hidden.
        """
        items: list[str] = []
        if self._show_new_branch:
            items.append(NEW_BRANCH_OPTION)
        items.extend(self._results)
        return items

    def get_selected_branch(self) -> str:
        """Return the selected branch name.

        Returns the empty string for the "New branch" option or when the cursor
        is out of bounds; otherwise the actual branch name.
        """
        items = self.visible_items()
        if self._cursor < 0 or self._cursor >= len(items):
            return ""
        selected = items[self._cursor]
        if selected == NEW_BRANCH_OPTION:
            return ""
        return selected

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def render(self) -> str:
        """Render the full branch picker as an ANSI-styled string.

        No trailing newline; newlines appear between list items but not after
        the last one.  Mirrors ``(*BranchPicker).Render`` step for step.
        """
        parts: list[str] = []
        parts.append(_LABEL_STYLE.render("Branch"))
        if self._focused:
            cursor = self._filter + "█"  # filter text + block cursor "█"
            parts.append(_FILTER_STYLE.render(" (filter: " + cursor + ")"))
        elif self._filter != "":
            parts.append(_DIM_STYLE.render(" (filter: " + self._filter + ")"))
        parts.append("\n\n")

        items = self.visible_items()
        if len(items) == 0:
            parts.append(_DIM_STYLE.render("  No matching branches"))
            return "".join(parts)

        # Show max 5 visible items, windowed around the cursor.
        max_visible = 5
        start = 0
        if self._cursor >= max_visible:
            start = self._cursor - max_visible + 1
        end = start + max_visible
        if end > len(items):
            end = len(items)

        for i in range(start, end):
            label = items[i]
            if i == self._cursor and self._focused:
                prefix = "> "
                parts.append(_SELECTED_STYLE.render(prefix + label))
            elif i == self._cursor:
                prefix = "  "
                parts.append(prefix + label)
            else:
                prefix = "  "
                parts.append(_DIM_STYLE.render(prefix + label))
            if i < end - 1:
                parts.append("\n")

        return "".join(parts)


def new_branch_picker() -> BranchPicker:
    """Create a new empty branch picker (``showNewBranch`` true, rest zero)."""
    return BranchPicker()


# ---------------------------------------------------------------------------
# Module-level styles (mirror the Go ``var (...)`` block).
#   62  -> overlay-family purple (label + selected background)
#    7  -> white (focused filter text)
#    0  -> black (selected foreground, on the purple background)
#  240  -> dark grey (dim / unselected / blurred filter / no-results)
# ---------------------------------------------------------------------------

_LABEL_STYLE = lipgloss.Style().foreground(lipgloss.Color("62")).bold(True)

_FILTER_STYLE = lipgloss.Style().foreground(lipgloss.Color("7"))

_SELECTED_STYLE = (
    lipgloss.Style().background(lipgloss.Color("62")).foreground(lipgloss.Color("0"))
)

_DIM_STYLE = lipgloss.Style().foreground(lipgloss.Color("240"))
