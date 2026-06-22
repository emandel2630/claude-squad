"""Diff pane component (``ui/diff.go`` port).

Faithful Python port of ``github.com/smtg-ai/claude-squad/ui/diff.go``.  A
:class:`DiffPane` wraps a :class:`bubbles.viewport.Viewport` and renders a git
diff with syntax-aware colourisation (additions, deletions, hunk headers) plus a
stats header, and shows centred fallback / loading / error messages for the
non-content states.

Go source of record (``ui/diff.go``)::

    var (
        AdditionStyle = lipgloss.NewStyle().Foreground(lipgloss.Color("#22c55e"))
        DeletionStyle = lipgloss.NewStyle().Foreground(lipgloss.Color("#ef4444"))
        HunkStyle     = lipgloss.NewStyle().Foreground(lipgloss.Color("#0ea5e9"))
    )

    type DiffPane struct {
        viewport viewport.Model
        diff     string
        stats    string
        width    int
        height   int
    }

    func NewDiffPane() *DiffPane { ... }
    func (d *DiffPane) SetSize(width, height int) { ... }
    func (d *DiffPane) SetDiff(instance *session.Instance) { ... }
    func (d *DiffPane) String() string { return d.viewport.View() }
    func (d *DiffPane) ScrollUp()   { d.viewport.LineUp(1) }
    func (d *DiffPane) ScrollDown() { d.viewport.LineDown(1) }
    func colorizeDiff(diff string) string { ... }

Fidelity contract (design/contracts.md §i):

    Diff: additions ``#22c55e``, deletions ``#ef4444``, hunk/``@@`` ``#0ea5e9``.
    Lines ``@@``->cyan, ``+``(not ``++``)->green, ``-``(not ``--``)->red, else
    uncoloured.
    Diff status messages: ``No changes``, ``Setting up worktree...``,
    ``Error: %v``, ``%d additions(+)``, ``%d deletions(-)``.

Notes mirroring the Go behaviour exactly:

* The three module-level styles (:data:`AdditionStyle`, :data:`DeletionStyle`,
  :data:`HunkStyle`) are exported with their Go names because :func:`colorize_diff`
  and other panes reference the colours.
* ``SetDiff`` accepts ``None`` (Go's nil ``*session.Instance``) and treats it as
  "not started", showing the centred ``"No changes"`` fallback.
* ``Error: %v`` formats the error via its message, i.e. ``str(error)`` -- Go's
  ``%v`` on an ``error`` calls ``.Error()`` which is the message string.
* The viewport content for the populated case is
  ``lipgloss.JoinVertical(Left, stats, diff)`` exactly as Go does, so the stats
  header sits above the colourised diff and both scroll together.
"""

from __future__ import annotations

from typing import Optional

import lipgloss
import bubbles.viewport as viewport
from claude_squad.session.instance import Instance

__all__ = [
    "AdditionStyle",
    "DeletionStyle",
    "HunkStyle",
    "DiffPane",
    "NewDiffPane",
    "new_diff_pane",
    "colorize_diff",
]


# --- Color style constants (ui/diff.go lines 12-16) ---------------------------
# Green (#22c55e) for added lines, red (#ef4444) for removed lines, cyan
# (#0ea5e9) for hunk headers.  Exported under their Go names because they are
# referenced from colorize_diff and (in Go) from sibling code.
AdditionStyle = lipgloss.NewStyle().foreground(lipgloss.Color("#22c55e"))
DeletionStyle = lipgloss.NewStyle().foreground(lipgloss.Color("#ef4444"))
HunkStyle = lipgloss.NewStyle().foreground(lipgloss.Color("#0ea5e9"))


class DiffPane:
    """Scrollable, colourised git-diff view (mirrors ``ui.DiffPane``).

    Fields mirror the Go struct exactly:

    * ``viewport`` -- the :class:`bubbles.viewport.Viewport` holding content.
    * ``diff``     -- the colourised diff body (output of :func:`colorize_diff`).
    * ``stats``    -- the rendered ``N additions(+) M deletions(-)`` header.
    * ``width`` / ``height`` -- current pane dimensions, used by
      ``lipgloss.Place`` for centring the fallback / loading / error messages.
    """

    def __init__(self) -> None:
        # viewport.New(0, 0)
        self.viewport = viewport.new(0, 0)
        self.diff: str = ""
        self.stats: str = ""
        self.width: int = 0
        self.height: int = 0

    # --- size management (ui/diff.go lines 32-41) ----------------------------
    def set_size(self, width: int, height: int) -> None:
        """Update pane + viewport dimensions (mirrors ``SetSize``).

        Width/height are stored on both the pane and the viewport.  The viewport
        content is only re-joined and re-set when there is existing diff *or*
        stats content -- matching Go's ``if d.diff != "" || d.stats != ""``.  The
        scroll position is preserved across a resize (the viewport re-clamps it).
        """
        self.width = width
        self.height = height
        self.viewport.Width = width
        self.viewport.Height = height
        # Update viewport content if diff exists.
        if self.diff != "" or self.stats != "":
            self.viewport.SetContent(
                lipgloss.JoinVertical(lipgloss.Left, self.stats, self.diff)
            )

    # --- diff content management (ui/diff.go lines 43-95) --------------------
    def set_diff(self, instance: Optional[Instance]) -> None:
        """Compute and install the diff content for ``instance`` (``SetDiff``).

        Control flow matches Go exactly:

        1. Build the centred ``"No changes"`` fallback message.
        2. If ``instance`` is ``None`` or not started -> show fallback, return.
        3. ``GetDiffStats()`` is ``None`` (worktree not ready) -> show
           ``"Setting up worktree..."``, return.
        4. ``stats.Error`` is set -> show ``"Error: <message>"``, return.
        5. ``stats`` is empty -> clear ``diff``/``stats``, show fallback.
        6. Otherwise -> render the stats header + colourised diff and install it.
        """
        centered_fallback_message = lipgloss.Place(
            self.width,
            self.height,
            lipgloss.Center,
            lipgloss.Center,
            "No changes",
        )

        if instance is None or not instance.Started():
            self.viewport.SetContent(centered_fallback_message)
            return

        stats = instance.GetDiffStats()
        if stats is None:
            # Show loading message if worktree is not ready.
            centered_message = lipgloss.Place(
                self.width,
                self.height,
                lipgloss.Center,
                lipgloss.Center,
                "Setting up worktree...",
            )
            self.viewport.SetContent(centered_message)
            return

        if stats.Error is not None:
            # Show error message.
            centered_message = lipgloss.Place(
                self.width,
                self.height,
                lipgloss.Center,
                lipgloss.Center,
                "Error: {}".format(stats.Error),
            )
            self.viewport.SetContent(centered_message)
            return

        if stats.IsEmpty():
            self.stats = ""
            self.diff = ""
            self.viewport.SetContent(centered_fallback_message)
        else:
            additions = AdditionStyle.render("{} additions(+)".format(stats.Added))
            deletions = DeletionStyle.render("{} deletions(-)".format(stats.Removed))
            self.stats = lipgloss.JoinHorizontal(
                lipgloss.Center, additions, " ", deletions
            )
            self.diff = colorize_diff(stats.Content)
            self.viewport.SetContent(
                lipgloss.JoinVertical(lipgloss.Left, self.stats, self.diff)
            )

    # --- rendering (ui/diff.go lines 97-99) ----------------------------------
    def string(self) -> str:
        """Render the visible viewport window (mirrors ``String``)."""
        return self.viewport.View()

    def __str__(self) -> str:  # Pythonic alias for str(pane)
        return self.string()

    # --- scrolling (ui/diff.go lines 101-109) --------------------------------
    def scroll_up(self) -> None:
        """Scroll the viewport up by one line (mirrors ``ScrollUp``)."""
        self.viewport.LineUp(1)

    def scroll_down(self) -> None:
        """Scroll the viewport down by one line (mirrors ``ScrollDown``)."""
        self.viewport.LineDown(1)

    # --- Go-name aliases ------------------------------------------------------
    def SetSize(self, width: int, height: int) -> None:  # noqa: N802 - Go alias
        self.set_size(width, height)

    def SetDiff(self, instance: Optional[Instance]) -> None:  # noqa: N802
        self.set_diff(instance)

    def String(self) -> str:  # noqa: N802 - Go-name alias
        return self.string()

    def ScrollUp(self) -> None:  # noqa: N802 - Go-name alias
        self.scroll_up()

    def ScrollDown(self) -> None:  # noqa: N802 - Go-name alias
        self.scroll_down()


def new_diff_pane() -> DiffPane:
    """Construct a fresh :class:`DiffPane` (mirrors ``NewDiffPane``)."""
    return DiffPane()


# Go-name alias.
NewDiffPane = new_diff_pane


def colorize_diff(diff: str) -> str:
    """Colourise raw git-diff text (mirrors ``colorizeDiff``).

    Splits on ``"\\n"`` and, per line:

    * empty line                          -> emit ``"\\n"`` (preserve spacing)
    * starts with ``"@@"``                -> :data:`HunkStyle` (cyan)
    * first char ``+`` and second not ``+`` -> :data:`AdditionStyle` (green)
    * first char ``-`` and second not ``-`` -> :data:`DeletionStyle` (red)
    * anything else                       -> emitted unstyled

    Single-character ``"+"`` / ``"-"`` lines ARE coloured; metadata lines like
    ``"+++ b/file"`` and ``"--- a/file"`` are NOT (the second-char check guards
    them).  Each emitted line is followed by ``"\\n"``.
    """
    parts = []

    lines = diff.split("\n")
    for line in lines:
        if len(line) > 0:
            if line.startswith("@@"):
                # Color hunk headers cyan.
                parts.append(HunkStyle.render(line) + "\n")
            elif line[0] == "+" and (len(line) == 1 or line[1] != "+"):
                # Color added lines green, excluding metadata like '+++'.
                parts.append(AdditionStyle.render(line) + "\n")
            elif line[0] == "-" and (len(line) == 1 or line[1] != "-"):
                # Color removed lines red, excluding metadata like '---'.
                parts.append(DeletionStyle.render(line) + "\n")
            else:
                # Print metadata and unchanged lines without color.
                parts.append(line + "\n")
        else:
            # Preserve empty lines.
            parts.append("\n")

    return "".join(parts)
