"""``claude_squad.keys`` -- keybinding constants and global key maps.

Faithful port of the Go ``keys`` package (``keys/keys.go``).  It is the single
source of truth for all keyboard input handling across the claude-squad TUI.

Two immutable globals are exported and must be kept in perfect sync:

* :data:`GlobalKeyStringsMap` -- ``str -> KeyName`` (parses raw key strings).
* :data:`GlobalkeyBindings`   -- ``KeyName -> key.Binding`` (UI help metadata).

The :class:`KeyName` integer values are a wire contract: they are compared and
used as dict keys throughout the app, so the ``iota`` ordering 0..18 is
preserved exactly.  ``KeyName`` subclasses :class:`enum.IntEnum` so members
compare equal to their plain integer values (mirroring Go's ``type KeyName
int``) and can be used interchangeably as map keys.

Usage mirrors the Go call sites::

    from claude_squad import keys
    name = keys.GlobalKeyStringsMap.get(msg_string)   # name, ok := map[...]
    if name is not None:
        binding = keys.GlobalkeyBindings[name]
        binding.help().key   # e.g. "↑/k"
        binding.help().desc  # e.g. "up"
"""

from __future__ import annotations

from enum import IntEnum
from typing import Dict

from bubbles import key

__all__ = [
    "KeyName",
    "KeyUp",
    "KeyDown",
    "KeyEnter",
    "KeyNew",
    "KeyKill",
    "KeyQuit",
    "KeyReview",
    "KeyPush",
    "KeySubmit",
    "KeyTab",
    "KeySubmitName",
    "KeyCheckout",
    "KeyResume",
    "KeyPrompt",
    "KeyHelp",
    "KeyShiftUp",
    "KeyShiftDown",
    "KeyMoveUp",
    "KeyMoveDown",
    "GlobalKeyStringsMap",
    "GlobalkeyBindings",
]


class KeyName(IntEnum):
    """Enumeration of all keyboard actions recognized by the application.

    Integer values follow the Go ``iota`` sequence exactly (0..18).  They are a
    contract: values are compared (``name == KeyName.KeyEnter``) and used as
    keys in :data:`GlobalkeyBindings`.
    """

    KeyUp = 0
    KeyDown = 1
    KeyEnter = 2
    KeyNew = 3
    KeyKill = 4
    KeyQuit = 5
    KeyReview = 6  # Declared but UNUSED -- no string mapping, no binding.
    KeyPush = 7  # Declared but UNUSED -- no string mapping, no binding.
    KeySubmit = 8

    KeyTab = 9  # Special keybinding for switching between panes.
    KeySubmitName = 10  # Special keybinding for submitting the name of a new instance.

    KeyCheckout = 11
    KeyResume = 12
    KeyPrompt = 13  # New key for entering a prompt
    KeyHelp = 14  # Key for showing help screen

    # Diff keybindings
    KeyShiftUp = 15
    KeyShiftDown = 16

    # Reorder keybindings
    KeyMoveUp = 17
    KeyMoveDown = 18


# Module-level aliases so call sites can use ``keys.KeyEnter`` directly,
# mirroring the Go package-level constants.
KeyUp = KeyName.KeyUp
KeyDown = KeyName.KeyDown
KeyEnter = KeyName.KeyEnter
KeyNew = KeyName.KeyNew
KeyKill = KeyName.KeyKill
KeyQuit = KeyName.KeyQuit
KeyReview = KeyName.KeyReview
KeyPush = KeyName.KeyPush
KeySubmit = KeyName.KeySubmit
KeyTab = KeyName.KeyTab
KeySubmitName = KeyName.KeySubmitName
KeyCheckout = KeyName.KeyCheckout
KeyResume = KeyName.KeyResume
KeyPrompt = KeyName.KeyPrompt
KeyHelp = KeyName.KeyHelp
KeyShiftUp = KeyName.KeyShiftUp
KeyShiftDown = KeyName.KeyShiftDown
KeyMoveUp = KeyName.KeyMoveUp
KeyMoveDown = KeyName.KeyMoveDown


# GlobalKeyStringsMap is a global, immutable map string to keybinding.
GlobalKeyStringsMap: Dict[str, KeyName] = {
    "up": KeyUp,
    "k": KeyUp,
    "down": KeyDown,
    "j": KeyDown,
    "shift+up": KeyShiftUp,
    "shift+down": KeyShiftDown,
    "J": KeyMoveDown,
    "K": KeyMoveUp,
    "N": KeyPrompt,
    "enter": KeyEnter,
    "o": KeyEnter,
    "n": KeyNew,
    "D": KeyKill,
    "q": KeyQuit,
    "tab": KeyTab,
    "c": KeyCheckout,
    "r": KeyResume,
    "p": KeySubmit,
    "?": KeyHelp,
}

# GlobalkeyBindings is a global, immutable map of KeyName to keybinding.
GlobalkeyBindings: Dict[KeyName, key.Binding] = {
    KeyUp: key.NewBinding(
        key.WithKeys("up", "k"),
        key.WithHelp("↑/k", "up"),
    ),
    KeyDown: key.NewBinding(
        key.WithKeys("down", "j"),
        key.WithHelp("↓/j", "down"),
    ),
    KeyShiftUp: key.NewBinding(
        key.WithKeys("shift+up"),
        key.WithHelp("shift+↑", "scroll"),
    ),
    KeyShiftDown: key.NewBinding(
        key.WithKeys("shift+down"),
        key.WithHelp("shift+↓", "scroll"),
    ),
    KeyEnter: key.NewBinding(
        key.WithKeys("enter", "o"),
        key.WithHelp("↵/o", "open"),
    ),
    KeyNew: key.NewBinding(
        key.WithKeys("n"),
        key.WithHelp("n", "new"),
    ),
    KeyKill: key.NewBinding(
        key.WithKeys("D"),
        key.WithHelp("D", "kill"),
    ),
    KeyHelp: key.NewBinding(
        key.WithKeys("?"),
        key.WithHelp("?", "help"),
    ),
    KeyQuit: key.NewBinding(
        key.WithKeys("q"),
        key.WithHelp("q", "quit"),
    ),
    KeySubmit: key.NewBinding(
        key.WithKeys("p"),
        key.WithHelp("p", "push branch"),
    ),
    KeyPrompt: key.NewBinding(
        key.WithKeys("N"),
        key.WithHelp("N", "new with prompt"),
    ),
    KeyCheckout: key.NewBinding(
        key.WithKeys("c"),
        key.WithHelp("c", "checkout"),
    ),
    KeyTab: key.NewBinding(
        key.WithKeys("tab"),
        key.WithHelp("tab", "switch tab"),
    ),
    KeyResume: key.NewBinding(
        key.WithKeys("r"),
        key.WithHelp("r", "resume"),
    ),
    KeyMoveUp: key.NewBinding(
        key.WithKeys("K"),
        key.WithHelp("K", "move up"),
    ),
    KeyMoveDown: key.NewBinding(
        key.WithKeys("J"),
        key.WithHelp("J", "move down"),
    ),
    # -- Special keybindings --
    KeySubmitName: key.NewBinding(
        key.WithKeys("enter"),
        key.WithHelp("enter", "submit name"),
    ),
}
