"""The Bubble Tea runtime: :class:`Program`.

Faithful port of ``tea.NewProgram(...).Run()`` as used by claude-squad
(app/app.go, main.go).  Drives a single :class:`Model` through
``init -> update -> view``, decoding terminal input into :class:`KeyMsg` /
:class:`MouseMsg`, handling resize via SIGWINCH, and running each returned Cmd
on its own worker thread so blocking Cmds (``time.sleep``, git, tmux capture)
never stall the loop -- mirroring Go's goroutine-per-Cmd.

Key responsibilities (§1.4):

1. Put stdin into raw mode (termios/tty); restore on exit (try/finally).
2. Optionally enter alt-screen (``ESC[?1049h/l``), enable mouse
   (``ESC[?1002h;?1006h``), hide cursor.
3. Call ``model.init()`` and schedule the returned Cmd.
4. Spawn an input-reader thread decoding bytes -> messages, and a SIGWINCH
   handler producing :class:`WindowSizeMsg` (plus one initial WindowSizeMsg).
5. Main loop: pop Msg -> ``model, cmd = model.update(msg)`` -> run each Cmd on
   its own worker -> enqueue result Msgs -> re-render ``model.view()``.
6. On :class:`QuitMsg`, break and tear down.

Rendering is a simple clear+repaint per frame (correct, not line-diffed); the
app does not depend on diff-rendering.

A terminal-release hook (:meth:`Program.with_released_terminal` /
:meth:`pause_input` / :meth:`resume_input`, §1.6) lets an interactive child
(e.g. tmux attach) take over the TTY with the loop's input handling and raw
mode suspended, then resume.
"""

from __future__ import annotations

import os
import queue
import signal
import sys
import threading
from typing import Callable, List, Optional, Tuple, TypeVar

# tea depends on ``ansi`` for render width math (printable, ANSI-/wide-char
# aware) -- never use ``len()`` for terminal column math.
from ansi import printable_width, truncate as ansi_truncate

from .commands import BatchCmd, SequenceCmd, window_size
from .input import Decoder
from .messages import Cmd, Model, Msg, QuitMsg, WindowSizeMsg

__all__ = ["Program"]


# Terminal control sequences.
_ALT_SCREEN_ON = "\x1b[?1049h"
_ALT_SCREEN_OFF = "\x1b[?1049l"
_MOUSE_ON = "\x1b[?1002h\x1b[?1006h"
_MOUSE_OFF = "\x1b[?1006l\x1b[?1002l"
_HIDE_CURSOR = "\x1b[?25l"
_SHOW_CURSOR = "\x1b[?25h"
_CLEAR_AND_HOME = "\x1b[2J\x1b[H"
_HOME = "\x1b[H"

T = TypeVar("T")


class Program:
    """A bubbletea program.

    Construct with a :class:`Model` and option flags, then call :meth:`run`.

    Parameters
    ----------
    model:
        The root :class:`Model`.
    alt_screen:
        If true, switch to the alternate screen buffer on start and back on
        exit (``tea.WithAltScreen``).
    mouse_cell_motion:
        If true, enable SGR mouse cell-motion reporting on start and disable on
        exit (``tea.WithMouseCellMotion``).
    """

    def __init__(
        self,
        model: Model,
        *,
        alt_screen: bool = False,
        mouse_cell_motion: bool = False,
    ) -> None:
        self.model = model
        self.alt_screen = alt_screen
        self.mouse_cell_motion = mouse_cell_motion

        # Message queue feeding the main loop.
        self._msgs: "queue.Queue[Msg]" = queue.Queue()

        # Lifecycle / control state.
        self._running = False
        self._quitting = False

        # Input reader state.
        self._input_thread: Optional[threading.Thread] = None
        self._input_paused = threading.Event()  # set => reader should not read
        self._input_paused.set()  # starts paused until run() un-pauses
        self._stop_reader = threading.Event()
        self._decoder = Decoder()

        # Terminal fd / raw-mode state.
        self._in_fd = self._stdin_fd()
        self._raw_state = None
        self._raw_active = False

        # SIGWINCH bookkeeping.
        self._prev_winch_handler = None
        self._winch_installed = False

        # Last rendered frame (so we can avoid redundant repaints).
        self._last_frame: Optional[str] = None
        # Last rendered lines, for line-diff repaints. ``None`` forces a one-time
        # full clear+repaint (start, or after a child owned the terminal).
        self._last_lines: Optional[list] = None
        # Last known terminal size (cols, rows) for render clamping.
        self._term_cols: int = 0
        self._term_rows: int = 0

        # Guards writes to the real terminal across threads.
        self._out_lock = threading.Lock()

        # Tracks live Cmd worker threads so teardown can join them.
        self._workers: List[threading.Thread] = []
        self._workers_lock = threading.Lock()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run(self) -> "Tuple[Model, Optional[Exception]]":
        """Run the program to completion.

        Mirrors ``p.Run()``: returns ``(final_model, error)``.  The error is the
        first fatal exception raised inside the loop (input/teardown errors are
        swallowed the way bubbletea swallows them), or ``None`` on a clean quit.
        """
        err: Optional[Exception] = None
        self._running = True
        self._quitting = False
        self._last_frame = None

        try:
            self._enter_raw_mode()
            self._enter_terminal_modes()
            self._install_winch_handler()
            self._start_input_reader()

            # Emit one initial WindowSizeMsg at startup.
            self._msgs.put(window_size()())

            # model.init() and schedule its Cmd.
            init_cmd = self.model.init()
            if init_cmd is not None:
                self._dispatch_cmd(init_cmd)

            # Initial paint.
            self._render()

            # Main loop.
            while True:
                msg = self._msgs.get()
                if msg is None:
                    # Sentinel used internally to wake the loop; ignore.
                    continue
                if isinstance(msg, QuitMsg):
                    break

                # Track the latest terminal size so the renderer can clamp
                # over-wide lines (ANSI-aware) rather than letting the terminal
                # hard-wrap and corrupt the frame.
                if isinstance(msg, WindowSizeMsg):
                    self._term_cols = msg.width
                    self._term_rows = msg.height

                new_model, cmd = self.model.update(msg)
                if new_model is not None:
                    self.model = new_model
                if cmd is not None:
                    self._dispatch_cmd(cmd)

                self._render()
        except Exception as exc:  # noqa: BLE001 - surfaced as the run() error
            err = exc
        finally:
            self._teardown()

        return self.model, err

    def pause_input(self, *, release_raw: bool = True) -> None:
        """Suspend the loop's terminal handling so a child can own the TTY.

        Stops the input reader from consuming stdin and, by default, restores
        the terminal out of raw mode / alt-screen-mouse modes so an interactive
        child process (e.g. tmux attach over a PTY) sees a normal terminal.

        Idempotent.  Pair with :meth:`resume_input`.  See §1.6.
        """
        self._input_paused.set()
        if release_raw:
            self._exit_terminal_modes()
            self._leave_raw_mode()

    def resume_input(self, *, restore_raw: bool = True) -> None:
        """Resume the loop's terminal handling after :meth:`pause_input`.

        Re-enters raw mode / terminal modes (if they were released), restarts
        the reader, and forces a full repaint + a fresh WindowSizeMsg so the
        UI relays out (the child may have changed the terminal size).
        """
        if restore_raw:
            self._enter_raw_mode()
            self._enter_terminal_modes()
        # Reset the decoder so any half-consumed sequence from before the pause
        # does not corrupt the next read.
        self._decoder = Decoder()
        self._input_paused.clear()
        # Force a full repaint and a relayout. The child (e.g. tmux attach) left
        # arbitrary content on the screen, so drop the diff cache to trigger a
        # one-time clear+repaint rather than a line diff against a stale frame.
        self._last_frame = None
        self._last_lines = None
        self._msgs.put(window_size()())

    def with_released_terminal(self, fn: Callable[[], T]) -> T:
        """Run ``fn`` with the loop's terminal handling fully suspended.

        Pauses input and releases raw mode, runs ``fn`` (which is expected to
        drive the real terminal itself -- e.g. attaching to a tmux session over
        a PTY), then resumes.  Returns whatever ``fn`` returns.  The terminal is
        always restored even if ``fn`` raises.

        This is the hook the app's attach Cmds use (``list.Attach()`` /
        ``tabbedWindow.AttachTerminal()``).  Run it *inside* a Cmd worker; the
        main loop keeps running but ignores input while paused.
        """
        self.pause_input(release_raw=True)
        try:
            return fn()
        finally:
            self.resume_input(restore_raw=True)

    # ------------------------------------------------------------------
    # Cmd dispatch
    # ------------------------------------------------------------------

    def _dispatch_cmd(self, cmd: Cmd) -> None:
        """Schedule ``cmd`` to run off the main loop.

        ``BatchCmd`` -> each child runs concurrently on its own worker.
        ``SequenceCmd`` -> children run in order on a single worker, each fully
        (its result Msg delivered and recursively drained) before the next.
        Any other Cmd -> runs on its own worker; its result Msg is enqueued.
        """
        if cmd is None:
            return

        if isinstance(cmd, BatchCmd):
            for child in cmd.cmds:
                self._dispatch_cmd(child)
            return

        if isinstance(cmd, SequenceCmd):
            self._spawn_worker(lambda: self._run_sequence(cmd.cmds))
            return

        # Plain Cmd: run on its own worker, enqueue the result.
        self._spawn_worker(lambda: self._run_one(cmd))

    def _spawn_worker(self, target: Callable[[], None]) -> None:
        """Start a daemon worker thread, tracking it for teardown."""
        if not self._running:
            return
        t = threading.Thread(target=self._worker_wrapper, args=(target,), daemon=True)
        with self._workers_lock:
            self._workers.append(t)
        t.start()

    def _worker_wrapper(self, target: Callable[[], None]) -> None:
        try:
            target()
        finally:
            with self._workers_lock:
                cur = threading.current_thread()
                if cur in self._workers:
                    self._workers.remove(cur)

    def _run_one(self, cmd: Cmd) -> None:
        """Run a single plain Cmd and enqueue any resulting Msg.

        If the Cmd happens to return a batch/sequence marker (some app code
        constructs combinators and returns them as a Msg-ish value), expand it.
        """
        result = cmd()
        self._deliver_result(result)

    def _run_sequence(self, cmds: List[Cmd]) -> None:
        """Run ``cmds`` strictly in order, each fully before the next.

        For a plain child, run it and deliver its result.  For a nested batch
        child inside a sequence, bubbletea still waits for the whole batch to be
        produced; we run each batch child to completion (sequentially here,
        since the sequence's contract is ordering) before moving on.  Nested
        sequence children recurse.
        """
        for child in cmds:
            if child is None:
                continue
            if isinstance(child, SequenceCmd):
                self._run_sequence(child.cmds)
                continue
            if isinstance(child, BatchCmd):
                # Run each batch member to completion before continuing the
                # sequence (ordering across sequence steps is what matters).
                for member in child.cmds:
                    if member is None:
                        continue
                    if isinstance(member, (BatchCmd, SequenceCmd)):
                        self._dispatch_and_join(member)
                    else:
                        self._deliver_result(member())
                continue
            self._deliver_result(child())

    def _dispatch_and_join(self, cmd: Cmd) -> None:
        """Run a nested combinator inline (used inside a sequence step)."""
        if isinstance(cmd, BatchCmd):
            for member in cmd.cmds:
                if member is None:
                    continue
                if isinstance(member, (BatchCmd, SequenceCmd)):
                    self._dispatch_and_join(member)
                else:
                    self._deliver_result(member())
        elif isinstance(cmd, SequenceCmd):
            self._run_sequence(cmd.cmds)
        elif cmd is not None:
            self._deliver_result(cmd())

    def _deliver_result(self, result: Msg) -> None:
        """Enqueue a Cmd result Msg, expanding combinator markers it returns."""
        if result is None:
            return
        if isinstance(result, (BatchCmd, SequenceCmd)):
            self._dispatch_cmd(result)
            return
        self._msgs.put(result)

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def _render(self) -> None:
        """Render the current view, repainting only the lines that changed.

        Line-diffing (like bubbletea): compare the new frame's lines against the
        last painted frame and rewrite only the rows that differ, addressing the
        cursor to each changed row. This avoids the whole-screen rewrite (and the
        tearing/jitter it causes) when only a small region updates -- e.g. the
        live preview tick refreshing ~10x/s. A ``None`` line cache forces a
        one-time full clear+repaint (startup, or after a child owned the TTY).
        """
        if self._quitting:
            return
        # While a child process (e.g. an attached tmux session) owns the
        # terminal, do NOT paint -- the dashboard would fight the child's output
        # and jitter. The loop is normally blocked in update() during attach,
        # but this guard makes it robust regardless of how a render is triggered.
        if self._input_paused.is_set():
            return
        try:
            frame = self.model.view()
        except Exception:  # noqa: BLE001 - a render error should not kill input
            return
        if frame == self._last_frame:
            return
        self._last_frame = frame

        # Clamp each line to the terminal width using ANSI-/wide-char-aware
        # truncation (never ``len()``) so an over-wide line does not hard-wrap
        # at the terminal and shift every subsequent row. Width 0/unknown means
        # "don't clamp" (e.g. before the first WindowSizeMsg).
        cols = self._term_cols
        lines = frame.replace("\r\n", "\n").split("\n")
        if cols > 0:
            lines = [
                ansi_truncate(ln, cols) if printable_width(ln) > cols else ln
                for ln in lines
            ]

        prev = self._last_lines
        # Hide the cursor for the duration of the paint so it does not flash at
        # intermediate positions while rows are rewritten.
        parts = ["\x1b[?25l"]
        if prev is None:
            # First paint / post-attach: clear once, then paint every line.
            parts.append(_CLEAR_AND_HOME)
            prev = []
        for i, line in enumerate(lines):
            if i >= len(prev) or line != prev[i]:
                # Cursor-address to row i+1 (1-based), col 1; overwrite + clear EOL.
                parts.append("\x1b[%d;1H" % (i + 1))
                parts.append(line)
                parts.append("\x1b[K")
        # If the new frame is shorter, erase the now-stale trailing rows.
        if len(prev) > len(lines):
            parts.append("\x1b[%d;1H" % (len(lines) + 1))
            parts.append("\x1b[J")
        self._last_lines = lines
        self._write("".join(parts))

    def _write(self, s: str) -> None:
        """Write ``s`` to the real terminal (thread-safe)."""
        with self._out_lock:
            try:
                os.write(self._out_fd(), s.encode("utf-8", errors="replace"))
            except OSError:
                pass

    # ------------------------------------------------------------------
    # Input reader thread
    # ------------------------------------------------------------------

    def _start_input_reader(self) -> None:
        self._stop_reader.clear()
        self._input_paused.clear()
        self._input_thread = threading.Thread(
            target=self._input_loop, daemon=True
        )
        self._input_thread.start()

    def _input_loop(self) -> None:
        """Read raw bytes from the TTY and feed the decoder.

        Uses ``select`` with a short timeout so the thread can notice pause /
        stop requests without blocking indefinitely on a read.
        """
        import select

        fd = self._in_fd
        while not self._stop_reader.is_set():
            if self._input_paused.is_set():
                # Parked while a child owns the terminal, or during teardown.
                self._stop_reader.wait(0.02)
                continue
            try:
                r, _, _ = select.select([fd], [], [], 0.05)
            except (OSError, ValueError):
                break
            if not r:
                continue
            if self._input_paused.is_set():
                continue
            try:
                data = os.read(fd, 4096)
            except OSError:
                continue
            if not data:
                continue
            text = data.decode("utf-8", errors="replace")
            for msg in self._decoder.feed(text):
                self._msgs.put(msg)

    # ------------------------------------------------------------------
    # SIGWINCH / resize
    # ------------------------------------------------------------------

    def _install_winch_handler(self) -> None:
        if not hasattr(signal, "SIGWINCH"):
            return  # Windows: no SIGWINCH (size polling lives in the tmux layer).
        # Signal handlers must run on the main thread.
        if threading.current_thread() is not threading.main_thread():
            return
        try:
            self._prev_winch_handler = signal.getsignal(signal.SIGWINCH)
            signal.signal(signal.SIGWINCH, self._on_winch)
            self._winch_installed = True
        except (ValueError, OSError):
            self._winch_installed = False

    def _on_winch(self, signum, frame) -> None:  # noqa: ANN001 - signal sig
        # Re-measure and enqueue a fresh WindowSizeMsg.
        try:
            self._msgs.put(window_size()())
        except Exception:  # noqa: BLE001
            pass

    def _restore_winch_handler(self) -> None:
        if not self._winch_installed:
            return
        if not hasattr(signal, "SIGWINCH"):
            return
        if threading.current_thread() is not threading.main_thread():
            return
        try:
            signal.signal(signal.SIGWINCH, self._prev_winch_handler or signal.SIG_DFL)
        except (ValueError, OSError):
            pass
        self._winch_installed = False

    # ------------------------------------------------------------------
    # Raw mode + terminal modes
    # ------------------------------------------------------------------

    def _enter_raw_mode(self) -> None:
        if self._raw_active:
            return
        if not os.isatty(self._in_fd):
            return
        try:
            import termios
            import tty

            self._raw_state = termios.tcgetattr(self._in_fd)
            tty.setraw(self._in_fd)
            self._raw_active = True
        except Exception:  # noqa: BLE001 - not a tty / unsupported platform
            self._raw_state = None
            self._raw_active = False

    def _leave_raw_mode(self) -> None:
        if not self._raw_active:
            return
        try:
            import termios

            if self._raw_state is not None:
                termios.tcsetattr(self._in_fd, termios.TCSADRAIN, self._raw_state)
        except Exception:  # noqa: BLE001
            pass
        self._raw_active = False

    def _enter_terminal_modes(self) -> None:
        seq = ""
        if self.alt_screen:
            seq += _ALT_SCREEN_ON
        if self.mouse_cell_motion:
            seq += _MOUSE_ON
        seq += _HIDE_CURSOR
        if seq:
            self._write(seq)
        # Force a repaint after re-entering modes.
        self._last_frame = None

    def _exit_terminal_modes(self) -> None:
        seq = _SHOW_CURSOR
        if self.mouse_cell_motion:
            seq += _MOUSE_OFF
        if self.alt_screen:
            seq += _ALT_SCREEN_OFF
        self._write(seq)

    # ------------------------------------------------------------------
    # Teardown
    # ------------------------------------------------------------------

    def _teardown(self) -> None:
        self._quitting = True
        self._running = False

        # Stop reader.
        self._stop_reader.set()
        self._input_paused.set()
        if self._input_thread is not None:
            self._input_thread.join(timeout=0.5)
            self._input_thread = None

        # Restore signal handler.
        self._restore_winch_handler()

        # Leave terminal modes + raw mode.
        self._exit_terminal_modes()
        self._leave_raw_mode()

        # Best-effort: give in-flight workers a brief moment to finish so their
        # side effects (storage writes etc.) complete; they are daemon threads
        # so we never block shutdown on them.
        with self._workers_lock:
            workers = list(self._workers)
        for t in workers:
            t.join(timeout=0.05)

    # ------------------------------------------------------------------
    # fd helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _stdin_fd() -> int:
        try:
            return sys.stdin.fileno()
        except (AttributeError, ValueError, OSError):
            return 0

    @staticmethod
    def _out_fd() -> int:
        try:
            return sys.stdout.fileno()
        except (AttributeError, ValueError, OSError):
            return 1
