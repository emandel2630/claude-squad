"""``tea`` -- the Bubble Tea (Elm-architecture) runtime for the claude-squad port.

Faithful Python reimplementation of the subset of
``github.com/charmbracelet/bubbletea`` that claude-squad depends on
(app/app.go, main.go).  The runtime drives a single :class:`Model` through
``init -> update -> view``, dispatching :data:`Msg` values produced by
:data:`Cmd`s and the terminal input reader.

This package depends on :mod:`ansi` for render width math but **not** on
lipgloss or any business logic.

Public surface (everything is re-exported here so callers can ``import tea``):

Types / protocol
    :data:`Msg`, :data:`Cmd`, :class:`Model`

Message dataclasses
    :class:`KeyMsg`, :class:`WindowSizeMsg`, :class:`MouseMsg`, :class:`QuitMsg`

Enums
    :class:`KeyType`, :class:`MouseAction`, :class:`MouseButton`

Combinators / built-in Cmds
    :func:`batch`, :func:`sequence`, :data:`quit`, :func:`window_size`

Runtime
    :class:`Program`

Input decoding (for tests / advanced use)
    :class:`Decoder`, :func:`decode_bytes`

Example::

    import tea

    class Counter:
        def __init__(self): self.n = 0
        def init(self): return None
        def update(self, msg):
            if isinstance(msg, tea.KeyMsg):
                if msg.string() == "q":
                    return self, tea.quit
                if msg.string() == " ":
                    self.n += 1
            return self, None
        def view(self): return f"count: {self.n}  (space=+1, q=quit)\\n"

    final_model, err = tea.Program(Counter(), alt_screen=True).run()
"""

from __future__ import annotations

from .commands import (
    BatchCmd,
    SequenceCmd,
    batch,
    quit,
    sequence,
    window_size,
)
from .input import Decoder, decode_bytes
from .messages import (
    Cmd,
    KeyMsg,
    KeyType,
    Model,
    MouseAction,
    MouseButton,
    MouseMsg,
    Msg,
    QuitMsg,
    WindowSizeMsg,
)
from .program import Program

__all__ = [
    # types / protocol
    "Msg",
    "Cmd",
    "Model",
    # messages
    "KeyMsg",
    "WindowSizeMsg",
    "MouseMsg",
    "QuitMsg",
    # enums
    "KeyType",
    "MouseAction",
    "MouseButton",
    # combinators / built-in cmds
    "batch",
    "sequence",
    "quit",
    "window_size",
    "BatchCmd",
    "SequenceCmd",
    # runtime
    "Program",
    # input decoding
    "Decoder",
    "decode_bytes",
]
