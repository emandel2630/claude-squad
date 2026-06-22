"""Terminal pane component (``ui/terminal.go`` port).

Faithful Python port of ``github.com/smtg-ai/claude-squad/ui/terminal.go``.

The :class:`TerminalPane` manages shell tmux sessions running in the worktree
directory of selected Claude Squad instances. Sessions are cached per instance
(keyed by ``instance.Title``), so terminal state is preserved when switching
between instances. The pane supports:

* Fallback message display for ``None`` / paused / not-started instances.
* Real-time tmux pane content capture (``UpdateContent``).
* Viewport scrolling with full-history access (``ScrollUp`` / ``ScrollDown`` /
  ``ResetToNormalMode``).
* Session lifecycle management (create, cache, restore, close).
* Size synchronization with terminal window resizing (``SetSize``).
* Mutex-protected concurrent access.

Go source of record (``ui/terminal.go``)::

    var terminalPaneStyle = lipgloss.NewStyle().
        Foreground(lipgloss.AdaptiveColor{Light: "#1a1a1a", Dark: "#dddddd"})

    var terminalFooterStyle = lipgloss.NewStyle().
        Foreground(lipgloss.AdaptiveColor{Light: "#808080", Dark: "#808080"})

    type terminalSession struct {
        tmuxSession  *tmux.TmuxSession
        worktreePath string
    }

    type TerminalPane struct {
        mu            sync.Mutex
        width, height int
        sessions      map[string]*terminalSession
        currentTitle  string
        content       string
        fallback      bool
        fallbackText  string
        isScrolling   bool
        viewport      viewport.Model
    }

Fidelity contract (design/contracts.md §i):

    Preview/terminal fallback messages (exact), e.g. ``ESC to exit scroll mode``;
    the terminal pane uses ``$SHELL`` falling back to ``/bin/sh`` if unset.

Notes mirroring the Go behaviour exactly:

* All public methods (and the private ``ensure_session_locked`` /
  ``set_fallback_state`` / ``enter_scroll_mode`` helpers) operate under a single
  :class:`threading.RLock` (Go uses ``sync.Mutex``; a reentrant lock is used so
  the "caller must hold ``mu``" helpers can be invoked from already-locked public
  methods without deadlocking, faithfully reproducing the Go call graph).
* ``UpdateContent`` returns ``None`` on success/fallback and an ``Exception`` on
  capture/session-start failure (mirroring Go's ``error`` return).
* ``ScrollUp`` / ``ScrollDown`` likewise return ``Optional[Exception]``.
* ``Attach`` returns ``(channel, None)`` on success or ``(None, Exception)`` —
  the lock is released before delegating to ``tmux.attach`` to avoid deadlock,
  exactly as in Go.
* The session name passed to tmux is ``"term_" + instance.Title``; the shell is
  ``$SHELL`` or ``/bin/sh``.
"""

from __future__ import annotations

import os
import threading
from typing import Dict, Optional, Tuple

import lipgloss
from bubbles import viewport

from claude_squad import log
from claude_squad.session import tmux
from claude_squad.session.instance import Instance, Status
from claude_squad.ui.consts import FallBackText

__all__ = [
    "TerminalPane",
    "NewTerminalPane",
    "new_terminal_pane",
    "terminal_pane_style",
    "terminal_footer_style",
]


# Module-level styles mirroring the Go package-level vars.
#
#   var terminalPaneStyle = lipgloss.NewStyle().
#       Foreground(lipgloss.AdaptiveColor{Light: "#1a1a1a", Dark: "#dddddd"})
terminal_pane_style = lipgloss.NewStyle().foreground(
    lipgloss.AdaptiveColor(light="#1a1a1a", dark="#dddddd")
)

#   var terminalFooterStyle = lipgloss.NewStyle().
#       Foreground(lipgloss.AdaptiveColor{Light: "#808080", Dark: "#808080"})
terminal_footer_style = lipgloss.NewStyle().foreground(
    lipgloss.AdaptiveColor(light="#808080", dark="#808080")
)


class _TerminalSession:
    """Cached tmux session for a specific instance (Go ``terminalSession``).

    Holds the :class:`~claude_squad.session.tmux.TmuxSession` plus the worktree
    path the session was created in. Private to the module (exported only via the
    test helper ``inject_session``), matching the unexported Go struct.
    """

    __slots__ = ("tmux_session", "worktree_path")

    def __init__(
        self,
        tmux_session: Optional[tmux.TmuxSession],
        worktree_path: str,
    ) -> None:
        self.tmux_session = tmux_session
        self.worktree_path = worktree_path


class TerminalPane:
    """Manages shell tmux sessions in instance worktree directories.

    Sessions are cached per instance so switching between instances preserves
    terminal state. Mirrors the Go ``TerminalPane`` struct field-for-field; the
    Go ``sync.Mutex`` is modelled with a reentrant lock (see module docstring).
    """

    def __init__(self) -> None:
        # Go: sessions: make(map[string]*terminalSession), viewport: viewport.New(0, 0)
        self._mu = threading.RLock()
        self.width: int = 0
        self.height: int = 0
        self.sessions: Dict[str, _TerminalSession] = {}
        self.current_title: str = ""
        self.content: str = ""
        self.fallback: bool = False
        self.fallback_text: str = ""

        self.is_scrolling: bool = False
        self.viewport = viewport.New(0, 0)

    # -- Size management --------------------------------------------------
    def set_size(self, width: int, height: int) -> None:
        """Set the pane dimensions and resize the current session.

        Mirrors ``(t *TerminalPane) SetSize``. Updates ``width``/``height`` and
        the viewport dimensions; if a current session exists, resizes its tmux
        session (logging — not raising — any error).
        """
        with self._mu:
            self.width = width
            self.height = height
            self.viewport.Width = width
            self.viewport.Height = height
            s = self.sessions.get(self.current_title)
            if s is not None and s.tmux_session is not None:
                err = s.tmux_session.set_detached_size(width, height)
                if err is not None and log.InfoLog is not None:
                    log.InfoLog.Printf(
                        "terminal pane: failed to set detached size: %v", err
                    )

    # -- Fallback state ---------------------------------------------------
    def set_fallback_state(self, message: str) -> None:
        """Display a fallback message (caller must hold ``_mu``).

        Mirrors ``(t *TerminalPane) setFallbackState``. Joins :data:`FallBackText`,
        a blank separator line, and ``message`` centred, and clears ``content``.
        """
        self.fallback = True
        self.fallback_text = lipgloss.join_vertical(
            lipgloss.Center, FallBackText, "", message
        )
        self.content = ""

    # -- Content capture --------------------------------------------------
    def update_content(self, instance: Optional[Instance]) -> Optional[Exception]:
        """Capture the tmux pane output for the terminal session.

        Mirrors ``(t *TerminalPane) UpdateContent``. Returns ``None`` on success
        or when a fallback message was set; returns an ``Exception`` if session
        creation or content capture failed.
        """
        with self._mu:
            if instance is None:
                self.set_fallback_state("Select an instance to open a terminal")
                return None
            if instance.Status == Status.Paused:
                self.set_fallback_state(
                    "Session is paused. Resume to use terminal."
                )
                return None
            if not instance.Started():
                self.set_fallback_state("Instance is not started yet.")
                return None

            # Skip content updates while in scroll mode.
            if self.is_scrolling:
                return None

            # Ensure we have a terminal session for this instance.
            err = self.ensure_session_locked(instance)
            if err is not None:
                return err

            s = self.sessions.get(self.current_title)
            if (
                s is None
                or s.tmux_session is None
                or not s.tmux_session.does_session_exist()
            ):
                self.set_fallback_state("Terminal session not available.")
                return None

            content, cap_err = s.tmux_session.capture_pane_content()
            if cap_err is not None:
                return Exception(
                    "terminal pane: failed to capture content: {}".format(cap_err)
                )

            self.fallback = False
            self.content = content
            return None

    # -- Session management -----------------------------------------------
    def ensure_session(self, instance: Optional[Instance]) -> Optional[Exception]:
        """Locked wrapper around :meth:`ensure_session_locked`.

        Mirrors ``(t *TerminalPane) ensureSession``.
        """
        with self._mu:
            return self.ensure_session_locked(instance)

    def ensure_session_locked(
        self, instance: Optional[Instance]
    ) -> Optional[Exception]:
        """Create or reuse a cached terminal session (caller must hold ``_mu``).

        Mirrors ``(t *TerminalPane) ensureSessionLocked``. Returns ``None`` for
        nil / unstarted / paused instances and empty worktree paths, and on
        successful creation/reuse; returns an ``Exception`` if ``start`` fails.
        """
        if (
            instance is None
            or not instance.Started()
            or instance.Status == Status.Paused
        ):
            return None

        worktree_path = instance.GetWorktreePath()
        if worktree_path == "":
            return None

        self.current_title = instance.Title

        # Check if we already have a cached session for this instance.
        s = self.sessions.get(instance.Title)
        if s is not None:
            if (
                s.tmux_session is not None
                and s.tmux_session.does_session_exist()
            ):
                return None
            # Session died, remove stale entry and recreate below.
            del self.sessions[instance.Title]

        shell = os.environ.get("SHELL", "")
        if shell == "":
            shell = "/bin/sh"

        term_name = "term_" + instance.Title
        ts = tmux.NewTmuxSession(term_name, shell)

        # Check if session already exists (e.g. from a previous run).
        if ts.does_session_exist():
            if ts.restore() is not None:
                # Session exists but can't restore, kill it and start fresh.
                ts.close()
                ts = tmux.NewTmuxSession(term_name, shell)
                start_err = ts.start(worktree_path)
                if start_err is not None:
                    return Exception(
                        "terminal pane: failed to start session: {}".format(
                            start_err
                        )
                    )
        else:
            start_err = ts.start(worktree_path)
            if start_err is not None:
                return Exception(
                    "terminal pane: failed to start session: {}".format(start_err)
                )

        self.sessions[instance.Title] = _TerminalSession(
            tmux_session=ts,
            worktree_path=worktree_path,
        )

        # Set the size.
        if self.width > 0 and self.height > 0:
            size_err = ts.set_detached_size(self.width, self.height)
            if size_err is not None and log.InfoLog is not None:
                log.InfoLog.Printf(
                    "terminal pane: failed to set size: %v", size_err
                )

        return None

    # -- Attach -----------------------------------------------------------
    def attach(self) -> Tuple[Optional[object], Optional[Exception]]:
        """Attach to the terminal tmux session (full-screen).

        Mirrors ``(t *TerminalPane) Attach``. Releases the lock before delegating
        to ``tmux.attach`` to avoid deadlock, exactly as in Go. Returns
        ``(channel, None)`` on success or ``(None, Exception)`` if there is no
        attachable session.
        """
        self._mu.acquire()
        s = self.sessions.get(self.current_title)
        if s is None or s.tmux_session is None:
            self._mu.release()
            return None, Exception("no terminal session to attach to")
        if not s.tmux_session.does_session_exist():
            self._mu.release()
            return None, Exception("terminal session does not exist")
        ts = s.tmux_session
        self._mu.release()
        return ts.attach()

    # -- Cleanup ----------------------------------------------------------
    def close(self) -> None:
        """Kill all cached terminal tmux sessions and clean up.

        Mirrors ``(t *TerminalPane) Close``. Errors are logged, not raised. The
        sessions map is replaced with a fresh empty dict and all display state is
        reset.
        """
        with self._mu:
            for title, s in self.sessions.items():
                if s.tmux_session is not None:
                    err = s.tmux_session.close()
                    if err is not None and log.InfoLog is not None:
                        log.InfoLog.Printf(
                            "terminal pane: failed to close session for %s: %v",
                            title,
                            err,
                        )
            self.sessions = {}
            self.current_title = ""
            self.content = ""
            self.fallback = False
            self.fallback_text = ""

    def close_for_instance(self, title: str) -> None:
        """Kill the cached terminal session for a specific instance.

        Mirrors ``(t *TerminalPane) CloseForInstance``. Closing a non-existent
        instance is a no-op (never raises). If the closed session was the current
        one, the display state is reset.
        """
        with self._mu:
            s = self.sessions.get(title)
            if s is not None:
                if s.tmux_session is not None:
                    err = s.tmux_session.close()
                    if err is not None and log.InfoLog is not None:
                        log.InfoLog.Printf(
                            "terminal pane: failed to close session for %s: %v",
                            title,
                            err,
                        )
                del self.sessions[title]
            if self.current_title == title:
                self.current_title = ""
                self.content = ""
                self.fallback = False
                self.fallback_text = ""

    # -- Rendering --------------------------------------------------------
    def string(self) -> str:
        """Render the terminal pane.

        Faithful port of ``(t *TerminalPane) String()``. The snapshot pattern
        from Go is preserved (mutable state is read under lock; the reentrant
        lock makes the rendering safe regardless).
        """
        with self._mu:
            width = self.width
            height = self.height

            if width == 0 or height == 0:
                # Note: Go does not respect width here.
                return "\n" * height

            if self.is_scrolling:
                return self.viewport.View()

            fallback = self.fallback
            fallback_text = self.fallback_text
            content = self.content

            if fallback:
                # 3 = tab bar height (border + padding + text)
                # 4 = window style frame (top/bottom border + padding)
                available_height = height - 3 - 4
                fallback_lines = len(fallback_text.split("\n"))
                total_padding = available_height - fallback_lines
                top_padding = 0
                bottom_padding = 0
                if total_padding > 0:
                    top_padding = total_padding // 2
                    bottom_padding = total_padding - top_padding

                lines = []
                if top_padding > 0:
                    lines.append("\n" * top_padding)
                lines.append(fallback_text)
                if bottom_padding > 0:
                    lines.append("\n" * bottom_padding)

                return (
                    terminal_pane_style.width(width)
                    .align(lipgloss.Center)
                    .render("".join(lines))
                )

            # Normal mode: show captured content.
            lines = content.split("\n")

            if height > 0:
                if len(lines) > height:
                    lines = lines[len(lines) - height:]
                else:
                    padding = height - len(lines)
                    lines = lines + [""] * padding

            content_str = "\n".join(lines)
            return terminal_pane_style.width(width).render(content_str)

    def view(self) -> str:
        """Alias for :meth:`string` (parity with sibling panes' ``View``)."""
        return self.string()

    def __str__(self) -> str:
        return self.string()

    # -- Scrolling --------------------------------------------------------
    def enter_scroll_mode(self) -> Optional[Exception]:
        """Capture full history and enter scroll mode (caller must hold ``_mu``).

        Mirrors ``(t *TerminalPane) enterScrollMode``. Returns ``None`` if there
        is no live session (not an error); returns an ``Exception`` if the
        full-history capture fails.
        """
        s = self.sessions.get(self.current_title)
        if (
            s is None
            or s.tmux_session is None
            or not s.tmux_session.does_session_exist()
        ):
            return None

        content, err = s.tmux_session.capture_pane_content_with_options("-", "-")
        if err is not None:
            return Exception(
                "terminal pane: failed to capture full history: {}".format(err)
            )

        footer = terminal_footer_style.render("ESC to exit scroll mode")
        content_with_footer = lipgloss.join_vertical(
            lipgloss.Left, content, footer
        )
        self.viewport.SetContent(content_with_footer)
        self.viewport.GotoBottom()
        self.is_scrolling = True
        return None

    def scroll_up(self) -> Optional[Exception]:
        """Enter scroll mode (if not already) and scroll up.

        Mirrors ``(t *TerminalPane) ScrollUp``.
        """
        with self._mu:
            if not self.is_scrolling:
                return self.enter_scroll_mode()
            self.viewport.LineUp(1)
            return None

    def scroll_down(self) -> Optional[Exception]:
        """Enter scroll mode (if not already) and scroll down.

        Mirrors ``(t *TerminalPane) ScrollDown``.
        """
        with self._mu:
            if not self.is_scrolling:
                return self.enter_scroll_mode()
            self.viewport.LineDown(1)
            return None

    def reset_to_normal_mode(self) -> None:
        """Exit scroll mode and restore normal content display.

        Mirrors ``(t *TerminalPane) ResetToNormalMode``.
        """
        with self._mu:
            if not self.is_scrolling:
                return
            self.is_scrolling = False
            self.viewport.SetContent("")
            self.viewport.GotoTop()

    def is_scrolling_mode(self) -> bool:
        """Return whether the pane is in scroll mode (Go ``IsScrolling``)."""
        with self._mu:
            return self.is_scrolling

    # -- Go-name aliases (PascalCase parity) ------------------------------
    SetSize = set_size
    SetFallbackState = set_fallback_state
    UpdateContent = update_content
    EnsureSession = ensure_session
    EnsureSessionLocked = ensure_session_locked
    Attach = attach
    Close = close
    CloseForInstance = close_for_instance
    String = string
    View = view
    EnterScrollMode = enter_scroll_mode
    ScrollUp = scroll_up
    ScrollDown = scroll_down
    ResetToNormalMode = reset_to_normal_mode
    IsScrolling = is_scrolling_mode


def NewTerminalPane() -> TerminalPane:  # noqa: N802  (Go-name constructor alias)
    """``NewTerminalPane()`` -> a fresh :class:`TerminalPane`.

    Mirrors Go's ``NewTerminalPane`` (empty session map, zero-sized viewport).
    """
    return TerminalPane()


# snake_case alias for Pythonic call sites.
new_terminal_pane = NewTerminalPane
