"""Cmd combinators and built-in Cmds for the tea runtime.

Faithful port of the ``tea.Batch`` / ``tea.Sequence`` / ``tea.Quit`` /
``tea.WindowSize`` helpers as used by claude-squad (see app/app.go).

Semantics (must match bubbletea precisely, §1.5):

* :func:`batch` -- returns a Cmd that schedules all child Cmds *concurrently*;
  each child's result Msg is delivered independently.  Nil children are dropped.
* :func:`sequence` -- returns a Cmd that runs children in order, each fully
  (including delivering its result Msg) before the next begins.
* :data:`quit` -- a module-level Cmd returning :class:`QuitMsg`.  The loop
  treats ``QuitMsg`` as terminate.
* :func:`window_size` -- returns a Cmd that queries the current terminal size
  and emits a fresh :class:`WindowSizeMsg`.

The actual concurrency/ordering is implemented by the :class:`Program` loop:
``batch`` and ``sequence`` return *marker* Cmds (instances of :class:`BatchCmd`
/ :class:`SequenceCmd`) that the loop recognises and expands.  This mirrors how
bubbletea's runtime special-cases the ``batchMsg`` / ``sequenceMsg`` values its
``Batch``/``Sequence`` Cmds return, rather than trying to run nested Cmds inside
a worker (which would lose the concurrent-vs-ordered distinction and could
deadlock).
"""

from __future__ import annotations

import os
import shutil
from typing import List, Optional

from .messages import Cmd, Msg, QuitMsg, WindowSizeMsg

__all__ = [
    "batch",
    "sequence",
    "quit",
    "window_size",
    "BatchCmd",
    "SequenceCmd",
]


# ---------------------------------------------------------------------------
# Marker Cmds the Program loop expands
# ---------------------------------------------------------------------------


class BatchCmd:
    """Marker Cmd produced by :func:`batch`.

    Carries a flat list of child Cmds to be scheduled concurrently.  It is also
    directly callable (returning itself as a Msg) so that, if some non-runtime
    code ever invokes it like a plain Cmd, the value still round-trips back to a
    runtime that knows how to expand it.
    """

    __slots__ = ("cmds",)

    def __init__(self, cmds: List[Cmd]):
        self.cmds = cmds

    def __call__(self) -> Msg:  # pragma: no cover - loop expands directly
        return self


class SequenceCmd:
    """Marker Cmd produced by :func:`sequence`.

    Carries an ordered list of child Cmds.  The :class:`Program` loop runs each
    child fully (including delivering its result Msg, and recursively expanding
    nested batch/sequence results) before starting the next.
    """

    __slots__ = ("cmds",)

    def __init__(self, cmds: List[Cmd]):
        self.cmds = cmds

    def __call__(self) -> Msg:  # pragma: no cover - loop expands directly
        return self


# ---------------------------------------------------------------------------
# Combinators
# ---------------------------------------------------------------------------


def batch(*cmds: Optional[Cmd]) -> Optional[Cmd]:
    """Schedule ``cmds`` concurrently (mirrors ``tea.Batch``).

    Returns a Cmd that, when handled by the runtime, schedules every non-None
    child Cmd to run independently on its own worker; each result Msg is
    enqueued separately.

    Edge cases match bubbletea:

    * ``None`` children are dropped.
    * Zero non-None children -> returns ``None`` (no-op).
    * Exactly one non-None child -> that child is returned directly (no wrapper),
      so a lone Cmd is not needlessly boxed.
    """
    valid: List[Cmd] = [c for c in cmds if c is not None]
    if not valid:
        return None
    if len(valid) == 1:
        return valid[0]
    return BatchCmd(valid)


def sequence(*cmds: Optional[Cmd]) -> Optional[Cmd]:
    """Run ``cmds`` in order, each fully before the next (mirrors ``tea.Sequence``).

    Returns a Cmd that, when handled by the runtime, runs each non-None child
    Cmd in sequence: a child's result Msg is delivered (and any batch/sequence
    it returns is fully drained) before the next child begins.

    Edge cases match bubbletea:

    * ``None`` children are dropped.
    * Zero non-None children -> returns ``None`` (no-op).
    * Exactly one non-None child -> that child is returned directly.
    """
    valid: List[Cmd] = [c for c in cmds if c is not None]
    if not valid:
        return None
    if len(valid) == 1:
        return valid[0]
    return SequenceCmd(valid)


# ---------------------------------------------------------------------------
# Built-in Cmds
# ---------------------------------------------------------------------------


def quit() -> Msg:
    """Module-level Cmd returning :class:`QuitMsg` (mirrors ``tea.Quit``).

    Returned from ``handleQuit``.  The loop treats ``QuitMsg`` as terminate.
    Exposed as a callable value so it can be used like ``tea.Quit`` (passed by
    reference, batched, sequenced).
    """
    return QuitMsg()


def _current_terminal_size() -> WindowSizeMsg:
    """Query the controlling terminal's size, returning a :class:`WindowSizeMsg`.

    Tries each of stdout/stdin/stderr via ``os.get_terminal_size`` (the file
    descriptor that is actually a TTY), then falls back to
    ``shutil.get_terminal_size`` (which also honours COLUMNS/LINES env vars and
    has an 80x24 default).  This mirrors ``term.GetSize`` used by
    ``tea.WindowSize``.
    """
    for fd in (1, 0, 2):
        try:
            size = os.get_terminal_size(fd)
            return WindowSizeMsg(width=size.columns, height=size.lines)
        except OSError:
            continue
    size = shutil.get_terminal_size(fallback=(80, 24))
    return WindowSizeMsg(width=size.columns, height=size.lines)


def window_size() -> Cmd:
    """Return a Cmd emitting a fresh :class:`WindowSizeMsg` (mirrors ``tea.WindowSize``).

    Used heavily by the app to force a relayout after state transitions.  The
    returned Cmd queries the *current* terminal size each time it runs, so a
    relayout always reflects the latest dimensions.
    """

    def _cmd() -> Msg:
        return _current_terminal_size()

    return _cmd
