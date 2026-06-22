"""Core message types, enums, and the :class:`Model` protocol for the tea runtime.

Faithful port of the Bubble Tea (``github.com/charmbracelet/bubbletea``) Elm
architecture as used by claude-squad.  The Go program drives a single ``Model``
through ``Init -> Update -> View``, dispatching ``Msg`` values produced by
``Cmd``s and the terminal input reader.  This module defines the data side of
that contract:

* :data:`Msg` / :data:`Cmd` type aliases.
* The :class:`Model` ``Protocol`` (``init`` / ``update`` / ``view``).
* The concrete message dataclasses the runtime itself delivers
  (:class:`KeyMsg`, :class:`WindowSizeMsg`, :class:`MouseMsg`, :class:`QuitMsg`).
* The key/mouse enums (:class:`KeyType`, :class:`MouseAction`,
  :class:`MouseButton`).

Everything here is pure data / typing with no I/O, so it is safe to import from
anywhere (the runtime, the app, and tests).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, Callable, Optional, Protocol, Tuple, runtime_checkable

__all__ = [
    "Msg",
    "Cmd",
    "Model",
    "KeyType",
    "MouseAction",
    "MouseButton",
    "KeyMsg",
    "WindowSizeMsg",
    "MouseMsg",
    "QuitMsg",
]

# ---------------------------------------------------------------------------
# Type aliases (mirror ``tea.Msg`` = interface{} and ``tea.Cmd`` = func() Msg)
# ---------------------------------------------------------------------------

# A Msg is any value; dispatch is by isinstance (mirrors the Go type switch in
# home.Update).
Msg = Any

# A Cmd is a zero-arg callable run off the main loop; its return value is
# re-injected as a Msg.  A ``None`` return means "no message".
Cmd = Callable[[], "Optional[Msg]"]


# ---------------------------------------------------------------------------
# Model protocol (mirrors the tea.Model interface)
# ---------------------------------------------------------------------------


@runtime_checkable
class Model(Protocol):
    """The Elm-architecture model interface.

    Mirrors Go's ``tea.Model``:

        Init() Cmd
        Update(Msg) (Model, Cmd)
        View() string

    ``update`` returns ``(self_or_new_model, cmd_or_None)``.  A returned ``None``
    Cmd means "do nothing further".
    """

    def init(self) -> "Optional[Cmd]":  # pragma: no cover - protocol
        ...

    def update(self, msg: Msg) -> "Tuple[Model, Optional[Cmd]]":  # pragma: no cover
        ...

    def view(self) -> str:  # pragma: no cover - protocol
        ...


# ---------------------------------------------------------------------------
# Key types  (§1.2)
# ---------------------------------------------------------------------------


class KeyType(IntEnum):
    """The subset of ``tea`` key types referenced by claude-squad.

    Members and ordinals mirror the Go usage.  ``ESCAPE`` is an alias for
    ``ESC`` (Go exposes both ``KeyEsc`` and ``KeyEscape`` for the same value).
    """

    RUNES = 0
    ENTER = 1
    ESC = 2
    BACKSPACE = 3
    SPACE = 4
    TAB = 5
    SHIFT_TAB = 6
    UP = 7
    DOWN = 8
    LEFT = 9
    RIGHT = 10
    SHIFT_UP = 11
    SHIFT_DOWN = 12
    SHIFT_LEFT = 13
    SHIFT_RIGHT = 14
    CTRL_C = 15
    CTRL_Q = 16


# ``KeyEscape`` alias (Go: KeyEsc == KeyEscape).
KeyType.ESCAPE = KeyType.ESC  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# Mouse types  (§1.3)
# ---------------------------------------------------------------------------


class MouseAction(IntEnum):
    """Mouse action, mirroring ``tea.MouseAction``."""

    PRESS = 0
    RELEASE = 1
    MOTION = 2


class MouseButton(IntEnum):
    """Mouse button, mirroring ``tea.MouseButton``."""

    NONE = 0
    LEFT = 1
    MIDDLE = 2
    RIGHT = 3
    WHEEL_UP = 4
    WHEEL_DOWN = 5


# ---------------------------------------------------------------------------
# Message dataclasses
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class KeyMsg:
    """A key press, mirroring ``tea.KeyMsg``.

    ``home.Update`` and the overlays switch on both ``msg.type`` (enum) and
    ``msg.string()`` (canonical string).  Both must be supported.

    ``_str`` carries the precomputed canonical string; :meth:`string` returns
    it.  For :data:`KeyType.RUNES` keys ``_str`` is the literal typed
    characters (e.g. ``"q"``, ``"N"``, ``"J"``).  For named keys it is the
    canonical token (e.g. ``"shift+up"``, ``"ctrl+c"``, ``" "`` for space).
    """

    type: KeyType
    runes: list = field(default_factory=list)
    _str: str = ""

    def string(self) -> str:
        """Return the canonical, case-sensitive key string."""
        return self._str

    # Convenience so ``str(key)`` and f-strings behave like Go's String().
    def __str__(self) -> str:  # pragma: no cover - trivial
        return self._str


@dataclass(frozen=True)
class WindowSizeMsg:
    """A terminal resize, mirroring ``tea.WindowSizeMsg``.

    ``width`` and ``height`` are in cells (columns x rows).
    """

    width: int
    height: int


@dataclass(frozen=True)
class MouseMsg:
    """A mouse event, mirroring ``tea.MouseMsg``.

    Only ``action`` and ``button`` are consumed by claude-squad (diff/preview
    wheel scrolling).
    """

    action: MouseAction
    button: MouseButton


@dataclass(frozen=True)
class QuitMsg:
    """The sentinel returned by :data:`tea.quit`.

    When the runtime's main loop pops a ``QuitMsg`` it tears down and returns.
    Mirrors the message produced by ``tea.Quit``.
    """
