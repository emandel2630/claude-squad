"""Preview pane component (``ui/preview.go`` port).

Faithful Python port of ``github.com/smtg-ai/claude-squad/ui/preview.go``.  A
:class:`PreviewPane` displays the live tmux pane content for the currently
selected session in two modes:

* **normal mode** -- a non-scrollable view of the visible pane (truncated /
  padded to the pane height, with a trailing ``"..."`` ellipsis when the content
  overflows), and
* **scroll mode** -- a scrollable :class:`bubbles.viewport.Viewport` over the
  *full* pane history (scrollback included), with a gold/grey ``"ESC to exit
  scroll mode"`` footer.

When there is no session (or it is loading / paused), the pane shows centred
fallback text built from the :data:`claude_squad.ui.consts.FallBackText` banner
plus a status message.

Go source of record (``ui/preview.go``)::

    var previewPaneStyle = lipgloss.NewStyle().
        Foreground(lipgloss.AdaptiveColor{Light: "#1a1a1a", Dark: "#dddddd"})

    type PreviewPane struct {
        width, height int
        previewState  previewState
        isScrolling   bool
        viewport      viewport.Model
    }

    type previewState struct {
        fallback bool
        text     string
    }

Fidelity contract (design/contracts.md §i) -- exact strings & colours:

* fallback / status messages (byte-for-byte):
  - ``No agents running yet. Spin up a new instance with 'n' to get started!``
  - ``Setting up workspace...``
  - ``Session is paused. Press 'r' to resume.``
  - ``The instance can be checked out at '%s' (copied to your clipboard)``
    rendered gold ``#FFD700``
  - ``Please enter a name for the instance.``
* the scroll footer ``ESC to exit scroll mode`` rendered grey ``#808080``
* the truncation ellipsis ``...``
* preview-pane text colour: adaptive ``#1a1a1a`` (light) / ``#dddddd`` (dark)

Error semantics: the Python :class:`~claude_squad.session.instance.Instance`
methods (``Preview`` / ``PreviewFullHistory``) **raise** on failure rather than
returning a ``(str, error)`` tuple (Go), so the ``error`` return of the Go
methods becomes a propagated exception here.  The methods therefore return
``None`` and let any exception bubble up to the caller, matching the Go
behaviour of returning the error immediately without recovery.

Preview tick: in the Go app the preview is refreshed by a self-rescheduling
100 ms Cmd (``previewTickMsg`` in ``app.go``: ``time.Sleep(100ms); return
previewTickMsg{}``) which calls ``UpdatePreview`` -> ``UpdateContent`` on every
tick.  That tick lives in ``app.go`` rather than ``preview.go``, but for parity
this module exposes the tick primitives (:data:`PREVIEW_TICK_INTERVAL`,
:class:`previewTickMsg`, :func:`preview_tick_cmd`) so the app/wireup step can
drive it identically.

Not thread-safe (matches the Go pointer-receiver, lock-free original).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

import lipgloss
from bubbles import viewport
from claude_squad.session import Status
from claude_squad.session.instance import Instance
from claude_squad.ui.consts import FallBackText
from tea.messages import Cmd, Msg

__all__ = [
    "PreviewPane",
    "NewPreviewPane",
    "preview_pane_style",
    "PREVIEW_TICK_INTERVAL",
    "previewTickMsg",
    "preview_tick_cmd",
]


# Module-level style: adaptive foreground -- dark text (#1a1a1a) on light
# terminals, light text (#dddddd) on dark terminals.  Mirrors the package-level
# ``previewPaneStyle``.
preview_pane_style = lipgloss.NewStyle().foreground(
    lipgloss.AdaptiveColor(light="#1a1a1a", dark="#dddddd")
)


# ---------------------------------------------------------------------------
# Preview tick (driven by app.go in Go; primitives provided here for parity)
# ---------------------------------------------------------------------------

#: The preview-refresh interval, 100 ms (``time.Sleep(100 * time.Millisecond)``
#: in ``app.go``).  Stored in seconds for ``time.sleep``.
PREVIEW_TICK_INTERVAL: float = 0.1


@dataclass(frozen=True)
class previewTickMsg:  # noqa: N801 - Go-name parity (tea.Msg dataclass)
    """Sentinel message that triggers a preview refresh.

    Mirrors Go's ``type previewTickMsg struct{}``.  The app loop reacts to this
    by calling :meth:`PreviewPane.UpdateContent` (via the tabbed window) and
    rescheduling another tick.
    """


def preview_tick_cmd() -> Cmd:
    """Return a Cmd that sleeps :data:`PREVIEW_TICK_INTERVAL` then ticks.

    Faithful port of the anonymous Go Cmd
    ``func() tea.Msg { time.Sleep(100 * time.Millisecond); return previewTickMsg{} }``.
    The returned callable blocks for 100 ms (run off the main loop, like Go's
    goroutine-per-Cmd) and yields a :class:`previewTickMsg`.
    """

    def _cmd() -> Optional[Msg]:
        time.sleep(PREVIEW_TICK_INTERVAL)
        return previewTickMsg()

    return _cmd


# ---------------------------------------------------------------------------
# previewState
# ---------------------------------------------------------------------------


@dataclass
class _PreviewState:
    """Current display state of the pane (Go ``previewState``).

    * ``fallback`` -- True when displaying fallback banner + status text; selects
      the centred fallback rendering path in :meth:`PreviewPane.String`.
    * ``text`` -- the rendered content (either the fallback block or the captured
      tmux pane content).
    """

    fallback: bool = False
    text: str = ""


# ---------------------------------------------------------------------------
# PreviewPane
# ---------------------------------------------------------------------------


class PreviewPane:
    """A scrollable preview of a session's tmux pane.

    Fields mirror the Go struct (``width, height int; previewState
    previewState; isScrolling bool; viewport viewport.Model``).
    """

    __slots__ = ("width", "height", "_preview_state", "_is_scrolling", "_viewport")

    def __init__(self) -> None:
        self.width: int = 0
        self.height: int = 0
        self._preview_state: _PreviewState = _PreviewState()
        self._is_scrolling: bool = False
        # viewport.New(0, 0)
        self._viewport: viewport.Viewport = viewport.new(0, 0)

    # -- introspection (exposed for tests / parity with Go's lower-case fields)
    @property
    def is_scrolling(self) -> bool:
        """Whether the pane is in scroll mode (Go ``isScrolling``)."""
        return self._is_scrolling

    @property
    def preview_state(self) -> _PreviewState:
        """The current :class:`_PreviewState` (Go ``previewState``)."""
        return self._preview_state

    @property
    def viewport(self) -> viewport.Viewport:
        """The underlying scroll :class:`~bubbles.viewport.Viewport`."""
        return self._viewport

    # -- sizing -----------------------------------------------------------
    def set_size(self, width: int, max_height: int) -> None:
        """Set the pane dimensions and sync the viewport (Go ``SetSize``).

        Stores ``width`` and ``max_height`` (the latter as ``self.height``) and
        mirrors them onto the viewport's public ``Width`` / ``Height`` fields.
        """
        self.width = width
        self.height = max_height
        self._viewport.Width = width
        self._viewport.Height = max_height

    # -- fallback ---------------------------------------------------------
    def _set_fallback_state(self, message: str) -> None:
        """Set fallback text = banner + blank line + ``message`` (Go ``setFallbackState``).

        Joins the :data:`FallBackText` banner, an empty separator line, and the
        ``message`` vertically, centred horizontally
        (``lipgloss.JoinVertical(lipgloss.Center, ...)``).
        """
        self._preview_state = _PreviewState(
            fallback=True,
            text=lipgloss.join_vertical(lipgloss.Center, FallBackText, "", message),
        )

    # -- content update ---------------------------------------------------
    def update_content(self, instance: Optional[Instance]) -> None:
        """Refresh the pane content from ``instance`` (Go ``UpdateContent``).

        Mirrors the Go state machine exactly:

        * ``instance is None`` -> fallback ``No agents running yet. ...``.
        * status ``Loading`` -> fallback ``Setting up workspace...``.
        * status ``Paused`` -> fallback with the resume message plus the gold
          ``#FFD700`` "checked out at '<branch>'" line.
        * active session:
            - if in scroll mode with an empty viewport (and a positive height),
              capture the full history and load it (+ footer) into the viewport;
            - else, in normal mode, capture the visible pane.  Empty content for
              a not-yet-started instance -> fallback ``Please enter a name ...``;
              otherwise store the content as non-fallback preview text.

        Any error raised by ``Preview`` / ``PreviewFullHistory`` propagates to
        the caller (the Go ``return err`` path).
        """
        if instance is None:
            self._set_fallback_state(
                "No agents running yet. Spin up a new instance with 'n' to get started!"
            )
            return
        if instance.Status == Status.Loading:
            self._set_fallback_state("Setting up workspace...")
            return
        if instance.Status == Status.Paused:
            self._set_fallback_state(
                lipgloss.join_vertical(
                    lipgloss.Center,
                    "Session is paused. Press 'r' to resume.",
                    "",
                    lipgloss.NewStyle()
                    .foreground(lipgloss.AdaptiveColor(light="#FFD700", dark="#FFD700"))
                    .render(
                        "The instance can be checked out at '%s' (copied to your clipboard)"
                        % instance.Branch
                    ),
                )
            )
            return

        # If in scroll mode but haven't captured content yet, do it now.
        if (
            self._is_scrolling
            and self._viewport.Height > 0
            and len(self._viewport.View()) == 0
        ):
            # Capture full pane content including scrollback history.
            content = instance.PreviewFullHistory()

            footer = (
                lipgloss.NewStyle()
                .foreground(lipgloss.AdaptiveColor(light="#808080", dark="#808080"))
                .render("ESC to exit scroll mode")
            )
            self._viewport.SetContent(
                lipgloss.join_vertical(lipgloss.Left, content, footer)
            )
        elif not self._is_scrolling:
            # In normal mode, use the usual preview.
            content = instance.Preview()

            # Always update the preview state with content, even if empty, so
            # newly created instances display immediately.
            if len(content) == 0 and not instance.Started():
                self._set_fallback_state("Please enter a name for the instance.")
            else:
                self._preview_state = _PreviewState(fallback=False, text=content)

    # -- rendering --------------------------------------------------------
    def __str__(self) -> str:
        """Render the pane (Go ``String``).

        Four paths:

        1. Zero dimensions -> ``"\\n" * height``.
        2. Fallback -> banner+message vertically centred in the pane (available
           height = ``height - 7``).
        3. Scroll mode -> the viewport's own ``View()``.
        4. Normal mode -> the preview text truncated (with ``"..."``) or padded
           to ``height - 1`` lines, width-wrapped + coloured by
           :data:`preview_pane_style`.
        """
        if self.width == 0 or self.height == 0:
            return "\n" * self.height

        if self._preview_state.fallback:
            # Calculate available height for fallback text
            # (2 for borders, 1 for margin, 1 for padding).
            available_height = self.height - 3 - 4

            # Count the number of lines in the fallback text.
            fallback_lines = len(self._preview_state.text.split("\n"))

            # Vertical centring padding.
            total_padding = available_height - fallback_lines
            top_padding = 0
            bottom_padding = 0
            if total_padding > 0:
                top_padding = total_padding // 2
                # Accounts for odd numbers (bottom gets the extra line).
                bottom_padding = total_padding - top_padding

            lines: list[str] = []
            if top_padding > 0:
                lines.append("\n" * top_padding)
            lines.append(self._preview_state.text)
            if bottom_padding > 0:
                lines.append("\n" * bottom_padding)

            # Centre both vertically and horizontally.
            return (
                preview_pane_style.width(self.width)
                .align(lipgloss.Center)
                .render("".join(lines))
            )

        # If in scroll mode, use the viewport to display scrollable content.
        if self._is_scrolling:
            return self._viewport.View()

        # Normal mode display.
        # Available height accounting for the ellipsis line.
        available_height = self.height - 1

        text_lines = self._preview_state.text.split("\n")

        # Truncate if we have more lines than available height, else pad.
        if available_height > 0:
            if len(text_lines) > available_height:
                text_lines = text_lines[:available_height]
                text_lines.append("...")
            else:
                padding = available_height - len(text_lines)
                text_lines.extend([""] * padding)

        content = "\n".join(text_lines)
        return preview_pane_style.width(self.width).render(content)

    def view(self) -> str:
        """Alias for :meth:`__str__` (parity with other panes' ``View``)."""
        return self.__str__()

    # -- scrolling --------------------------------------------------------
    def _enter_scroll_mode(self, instance: Instance) -> None:
        """Capture full history into the viewport and enter scroll mode.

        Shared by :meth:`scroll_up` / :meth:`scroll_down` (the identical Go
        "first scroll" branch): capture full scrollback, append the grey footer,
        load it, jump to the bottom, and flip ``isScrolling`` on.
        """
        content = instance.PreviewFullHistory()

        footer = (
            lipgloss.NewStyle()
            .foreground(lipgloss.AdaptiveColor(light="#808080", dark="#808080"))
            .render("ESC to exit scroll mode")
        )
        content_with_footer = lipgloss.join_vertical(lipgloss.Left, content, footer)
        self._viewport.SetContent(content_with_footer)

        # Position the viewport at the bottom initially.
        self._viewport.GotoBottom()

        self._is_scrolling = True

    def scroll_up(self, instance: Optional[Instance]) -> None:
        """Scroll up one line, entering scroll mode on first call (Go ``ScrollUp``).

        No-op when ``instance`` is ``None`` or paused.  On the first scroll it
        captures full history and positions at the bottom; subsequent scrolls
        move the viewport up by one line (``LineUp(1)``).
        """
        if instance is None or instance.Status == Status.Paused:
            return

        if not self._is_scrolling:
            self._enter_scroll_mode(instance)
            return

        # Already in scroll mode, just scroll the viewport.
        self._viewport.LineUp(1)

    def scroll_down(self, instance: Optional[Instance]) -> None:
        """Scroll down one line, entering scroll mode on first call (Go ``ScrollDown``).

        No-op when ``instance`` is ``None`` or paused.  Behaviour mirrors
        :meth:`scroll_up` except subsequent scrolls move down by one line
        (``LineDown(1)``).
        """
        if instance is None or instance.Status == Status.Paused:
            return

        if not self._is_scrolling:
            self._enter_scroll_mode(instance)
            return

        # Already in scroll mode, just scroll the viewport.
        self._viewport.LineDown(1)

    def reset_to_normal_mode(self, instance: Optional[Instance]) -> None:
        """Exit scroll mode and refresh normal-mode text (Go ``ResetToNormalMode``).

        No-op when ``instance`` is ``None``/paused or when not currently
        scrolling.  Otherwise: flip ``isScrolling`` off, clear + reset the
        viewport, capture the current visible pane via ``Preview`` and store it
        as ``previewState.text`` (the fallback flag is intentionally left
        untouched, matching Go).
        """
        if instance is None or instance.Status == Status.Paused:
            return

        if self._is_scrolling:
            self._is_scrolling = False
            # Reset viewport.
            self._viewport.SetContent("")
            self._viewport.GotoTop()

            # Immediately update content instead of waiting for the next tick.
            content = instance.Preview()
            self._preview_state.text = content

    # -- Go-name aliases --------------------------------------------------
    def SetSize(self, width: int, max_height: int) -> None:  # noqa: N802
        self.set_size(width, max_height)

    def UpdateContent(self, instance: Optional[Instance]) -> Optional[Exception]:  # noqa: N802
        # Go ``UpdateContent`` returns ``error``; the internal helper raises, so
        # convert a raise into a returned value. This keeps a capture failure
        # (e.g. a dead tmux session) non-fatal: ``instanceChanged`` routes it to
        # the error box rather than letting it escape the tea loop and crash.
        try:
            self.update_content(instance)
        except Exception as err:  # noqa: BLE001
            return err
        return None

    def String(self) -> str:  # noqa: N802
        return self.__str__()

    def View(self) -> str:  # noqa: N802
        return self.view()

    def ScrollUp(self, instance: Optional[Instance]) -> None:  # noqa: N802
        self.scroll_up(instance)

    def ScrollDown(self, instance: Optional[Instance]) -> None:  # noqa: N802
        self.scroll_down(instance)

    def ResetToNormalMode(self, instance: Optional[Instance]) -> None:  # noqa: N802
        self.reset_to_normal_mode(instance)


def NewPreviewPane() -> PreviewPane:  # noqa: N802  (Go-name constructor alias)
    """``NewPreviewPane()`` -> a fresh :class:`PreviewPane` (viewport 0x0)."""
    return PreviewPane()
