"""Port of the Go ``config`` package's ``state.go``.

Manages persistent application state:

* ``help_screens_seen`` -- a uint32 bitmask of which help screens the user has
  already seen.
* ``instances`` -- the serialized instance data, stored as raw JSON (Go's
  ``json.RawMessage``) embedded inside ``state.json``.

The ``State`` class implements the ``StateManager`` interface (the union of
``InstanceStorage`` and ``AppState``). State is persisted to
``~/.claude-squad/state.json`` with the same 2-space-indented byte layout as
Go's ``json.MarshalIndent(state, "", "  ")``.
"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod

from claude_squad import log
from claude_squad.config.config import (
    GetConfigDir,
    _write_file,
)

__all__ = [
    "StateFileName",
    "InstancesFileName",
    "RawMessage",
    "InstanceStorage",
    "AppState",
    "StateManager",
    "State",
    "DefaultState",
    "default_state",
    "LoadState",
    "load_state",
    "SaveState",
    "save_state",
]

# const (
#     StateFileName     = "state.json"
#     InstancesFileName = "instances.json"
# )
StateFileName: str = "state.json"
# Declared in Go but unused (instances live inside state.json). Kept for parity.
InstancesFileName: str = "instances.json"


# json.RawMessage analogue: raw JSON bytes preserved verbatim across round-trips.
RawMessage = bytes


# ---------------------------------------------------------------------------
# Interfaces (Go interface types -> ABCs)
# ---------------------------------------------------------------------------
class InstanceStorage(ABC):
    """Handles instance-related operations."""

    @abstractmethod
    def SaveInstances(self, instances_json: RawMessage) -> None:
        """Save the raw instance data."""

    @abstractmethod
    def GetInstances(self) -> RawMessage:
        """Return the raw instance data."""

    @abstractmethod
    def DeleteAllInstances(self) -> None:
        """Remove all stored instances."""


class AppState(ABC):
    """Handles application-level state."""

    @abstractmethod
    def GetHelpScreensSeen(self) -> int:
        """Return the bitmask of seen help screens."""

    @abstractmethod
    def SetHelpScreensSeen(self, seen: int) -> None:
        """Update the bitmask of seen help screens."""


class StateManager(InstanceStorage, AppState, ABC):
    """Combines instance storage and app-state management."""


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------
class State(StateManager):
    """Application state that persists between sessions.

    JSON:
        ``{"help_screens_seen": <uint32>, "instances": <raw JSON>}``

    ``help_screens_seen`` is a bitmask; ``instances`` holds the raw JSON bytes
    (default ``b"[]"``).
    """

    def __init__(self, help_screens_seen: int = 0, instances_data: RawMessage = b"[]"):
        # HelpScreensSeen uint32
        self.help_screens_seen: int = help_screens_seen
        # InstancesData json.RawMessage
        self.instances_data: RawMessage = instances_data

    # --- JSON ----------------------------------------------------------------
    def _to_serializable(self):
        """Build a plain object suitable for :func:`config.marshal_indent`.

        Go marshals ``InstancesData`` (a ``json.RawMessage``) inline, so the
        embedded array is re-indented as part of ``state.json``. We replicate
        that by parsing the raw bytes back into a Python value before dumping.
        """
        import json

        raw = self.instances_data
        if raw is None or len(raw) == 0:
            # Go would emit `null` for a nil RawMessage; default is "[]".
            instances_value = None
        else:
            instances_value = json.loads(raw)
        return {
            "help_screens_seen": self.help_screens_seen,
            "instances": instances_value,
        }

    def marshal_indent(self) -> bytes:
        from claude_squad.config.config import marshal_indent

        return marshal_indent(self._to_serializable())

    @classmethod
    def from_bytes(cls, data: bytes) -> "State":
        """Parse a ``state.json`` document into a :class:`State`.

        Mirrors ``json.Unmarshal(data, &state)``: ``instances`` is preserved as
        raw JSON bytes (compact, like Go's ``json.RawMessage``).
        """
        import json

        obj = json.loads(data)
        if not isinstance(obj, dict):
            raise ValueError("state root is not an object")

        seen = obj.get("help_screens_seen", 0)
        if not isinstance(seen, int) or isinstance(seen, bool):
            raise ValueError("help_screens_seen is not an integer")

        if "instances" in obj and obj["instances"] is not None:
            # Re-serialize the parsed value to compact raw JSON (RawMessage).
            instances = json.dumps(
                obj["instances"], separators=(",", ":"), ensure_ascii=False
            ).encode("utf-8")
        else:
            instances = b""

        return cls(help_screens_seen=seen, instances_data=instances)

    # --- InstanceStorage -----------------------------------------------------
    def SaveInstances(self, instances_json: RawMessage) -> None:
        """Store the raw instance data and persist the state."""
        self.instances_data = instances_json
        SaveState(self)

    def GetInstances(self) -> RawMessage:
        """Return the in-memory raw instance data."""
        return self.instances_data

    def DeleteAllInstances(self) -> None:
        """Reset instances to ``[]`` and persist."""
        self.instances_data = b"[]"
        SaveState(self)

    # --- AppState ------------------------------------------------------------
    def GetHelpScreensSeen(self) -> int:
        """Return the bitmask of seen help screens."""
        return self.help_screens_seen

    def SetHelpScreensSeen(self, seen: int) -> None:
        """Overwrite the bitmask of seen help screens and persist."""
        self.help_screens_seen = seen
        SaveState(self)

    # snake_case aliases
    save_instances = SaveInstances
    get_instances = GetInstances
    delete_all_instances = DeleteAllInstances
    get_help_screens_seen = GetHelpScreensSeen
    set_help_screens_seen = SetHelpScreensSeen


# ---------------------------------------------------------------------------
# Module-level functions
# ---------------------------------------------------------------------------
def DefaultState() -> State:
    """Return the default state: ``help_screens_seen=0``, ``instances=[]``."""
    return State(help_screens_seen=0, instances_data=b"[]")


def LoadState() -> State:
    """Load the state from disk, or return the default state on any error.

    * config dir cannot be resolved -> log error, return ``DefaultState()``.
    * file missing -> write a default state (logging a warning on save failure)
      and return it.
    * other read error -> log warning, return ``DefaultState()``.
    * parse error -> log error, return ``DefaultState()`` (no write).
    """
    try:
        config_dir = GetConfigDir()
    except OSError as err:
        if log.ErrorLog is not None:
            log.ErrorLog.Printf("failed to get config directory: %v", err)
        return DefaultState()

    state_path = os.path.join(config_dir, StateFileName)
    try:
        with open(state_path, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        # Create and save default state if file doesn't exist.
        default_state_value = DefaultState()
        try:
            SaveState(default_state_value)
        except Exception as save_err:  # noqa: BLE001
            if log.WarningLog is not None:
                log.WarningLog.Printf("failed to save default state: %v", save_err)
        return default_state_value
    except OSError as err:
        if log.WarningLog is not None:
            log.WarningLog.Printf("failed to get state file: %v", err)
        return DefaultState()

    try:
        return State.from_bytes(data)
    except Exception as err:  # noqa: BLE001 - JSON parse failure
        if log.ErrorLog is not None:
            log.ErrorLog.Printf("failed to parse state file: %v", err)
        return DefaultState()


def SaveState(state: State) -> None:
    """Save the state to disk.

    Creates ``~/.claude-squad`` (mode 0755) if needed and writes ``state.json``
    (mode 0644) as 2-space-indented JSON. Raises on error with Go's exact
    wrapping messages.
    """
    try:
        config_dir = GetConfigDir()
    except OSError as err:
        raise OSError("failed to get config directory: {}".format(err)) from err

    try:
        os.makedirs(config_dir, mode=0o755, exist_ok=True)
    except OSError as err:
        raise OSError("failed to create config directory: {}".format(err)) from err

    state_path = os.path.join(config_dir, StateFileName)
    data = state.marshal_indent()
    _write_file(state_path, data, 0o644)


# snake_case aliases for Pythonic call sites.
default_state = DefaultState
load_state = LoadState
save_state = SaveState
