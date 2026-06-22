"""``bubbles.spinner`` -- an animated loading indicator.

Faithful, minimal port of the subset of
``github.com/charmbracelet/bubbles/spinner`` used by claude-squad.  In the Go
app a single ``spinner.Model`` is created in ``app/app.go``
(``spinner.New(spinner.WithSpinner(spinner.MiniDot))``), its ``Tick`` Cmd is
scheduled from ``Init``, ``spinner.TickMsg`` is handled in ``Update`` via
``m.spinner, cmd = m.spinner.Update(msg)`` (self-perpetuating animation), and
``r.spinner.View()`` is rendered per-row by the list renderer (ui/list.go).

Call-site surface (the entire API needed):

    s := spinner.New(spinner.WithSpinner(spinner.MiniDot))
    cmd := s.Tick               # a Cmd: sleeps fps, returns spinner.TickMsg
    s, cmd = s.Update(msg)      # advance frame on a matching TickMsg, return next Tick
    frame := s.View()           # current frame (+ trailing styling, none here)

Animation model (matching bubbletea exactly for this subset):

* A :class:`Spinner` owns a :class:`SpinnerStyle` (frames + fps) and a frame
  index plus a unique ``id``.
* :meth:`tick` is a **Cmd** (zero-arg callable) that sleeps ``fps`` seconds then
  returns a :class:`TickMsg` carrying this spinner's ``id``.  It is exposed as a
  bound method value (``m.spinner.tick``) so it can be scheduled like Go's
  ``m.spinner.Tick``.
* :meth:`update` advances the frame index (wrapping) **only** for a
  :class:`TickMsg` whose ``id`` matches this spinner, and returns the *next*
  :meth:`tick` Cmd -- this is what makes the animation perpetuate itself.  A
  non-matching / non-tick msg leaves the frame unchanged and returns ``None``.
* :meth:`view` returns the current frame string.

The spinner is shared by pointer and rendered per row, so ``view`` is a pure
read of the current frame; advancing happens in ``update``.
"""

from __future__ import annotations

import itertools
import time
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

__all__ = [
    "SpinnerStyle",
    "MINI_DOT",
    "MiniDot",
    "TickMsg",
    "Spinner",
    "new",
    "New",
    "with_spinner",
    "WithSpinner",
]


# Process-wide monotonically increasing id source so every Spinner gets a
# distinct id (mirrors bubbles' ``nextID()`` using an atomic counter).  This
# lets ``Update`` ignore TickMsgs that belong to a different spinner.
_id_counter = itertools.count(1)


@dataclass(frozen=True)
class SpinnerStyle:
    """A spinner animation definition (mirrors ``spinner.Spinner``).

    ``frames`` is the ordered list of glyphs cycled through; ``fps`` is the
    delay (in seconds) between frames.  In bubbles this is ``Frames []string``
    plus ``FPS time.Duration``; here ``fps`` is a float number of seconds (so
    ``time.Second / 12`` becomes ``1 / 12``).
    """

    frames: List[str]
    fps: float


# The MiniDot preset (mirrors ``spinner.MiniDot``): 10 braille frames at
# ~12 fps (one frame every 1/12 s).
MINI_DOT = SpinnerStyle(
    frames=["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"],
    fps=1.0 / 12.0,
)

# Go-name alias.
MiniDot = MINI_DOT


@dataclass(frozen=True)
class TickMsg:
    """A spinner tick (mirrors ``spinner.TickMsg``).

    ``id`` identifies which spinner the tick belongs to; ``Update`` only acts on
    ticks whose ``id`` matches the receiver, so multiple spinners (and stale
    ticks) don't cross-drive each other.  ``tag`` mirrors the upstream
    sequence-tag field used to drop superseded ticks; it is carried for parity
    but the single-spinner app never needs to inspect it.
    """

    id: int = 0
    tag: int = 0


# A functional option mutates a Spinner during construction.
SpinnerOpt = Callable[["Spinner"], None]


class Spinner:
    """An animated spinner model (mirrors ``spinner.Model``)."""

    __slots__ = ("style", "_frame", "id", "_tag")

    def __init__(self, style: SpinnerStyle = MINI_DOT):
        self.style: SpinnerStyle = style
        self._frame: int = 0
        self.id: int = next(_id_counter)
        self._tag: int = 0

    # -- the Tick Cmd ----------------------------------------------------
    def tick(self) -> Optional[TickMsg]:
        """Cmd: sleep ``fps`` seconds, then emit a :class:`TickMsg`.

        Mirrors ``spinner.Model.Tick`` (a Cmd value).  Because Cmds are run off
        the main loop on their own worker, the blocking ``time.sleep`` here does
        not stall the UI -- this matches Go's goroutine-per-Cmd.  Exposed as a
        bound-method value so call sites can pass ``m.spinner.tick`` directly.
        """
        fps = self.style.fps
        if fps and fps > 0:
            time.sleep(fps)
        return TickMsg(id=self.id, tag=self._tag)

    # -- update / advance ------------------------------------------------
    def update(self, msg) -> Tuple["Spinner", Optional[Callable[[], Optional[TickMsg]]]]:
        """Advance the frame on a matching tick; return ``(self, next_tick_cmd)``.

        Mirrors ``spinner.Model.Update``.  On a :class:`TickMsg` whose ``id``
        matches this spinner, the frame index advances (wrapping) and the next
        :meth:`tick` Cmd is returned so the animation perpetuates itself.  A
        tick for a different spinner, or any other message, is a no-op returning
        ``None``.
        """
        if isinstance(msg, TickMsg):
            if msg.id != self.id:
                # Belongs to a different spinner instance; ignore.
                return self, None
            n = len(self.style.frames)
            if n > 0:
                self._frame = (self._frame + 1) % n
            self._tag += 1
            return self, self.tick
        return self, None

    # -- rendering -------------------------------------------------------
    def view(self) -> str:
        """Return the current frame string (mirrors ``View``)."""
        frames = self.style.frames
        if not frames:
            return ""
        return frames[self._frame % len(frames)]

    # -- Go-name aliases -------------------------------------------------
    # ``m.spinner.Tick`` is used as a Cmd *value* (passed by reference), so
    # expose ``Tick`` as the bound method, not a wrapper.
    @property
    def Tick(self) -> Callable[[], Optional[TickMsg]]:  # noqa: N802 - Go-name alias
        return self.tick

    def Update(self, msg):  # noqa: N802 - Go-name alias
        return self.update(msg)

    def View(self) -> str:  # noqa: N802 - Go-name alias
        return self.view()


def with_spinner(style: SpinnerStyle) -> SpinnerOpt:
    """Functional option setting the spinner's animation style.

    Mirrors ``spinner.WithSpinner(spinner.Spinner)``.
    """

    def _opt(s: Spinner) -> None:
        s.style = style

    return _opt


def new(*opts: SpinnerOpt) -> Spinner:
    """Construct a :class:`Spinner`, applying each functional option.

    Mirrors ``spinner.New(opts ...Option)``.  With no options it defaults to the
    bubbles default (a dotted line), but claude-squad always passes
    :func:`with_spinner` with :data:`MINI_DOT`.
    """
    s = Spinner()
    for opt in opts:
        opt(s)
    return s


# Go-name aliases.
New = new
WithSpinner = with_spinner
