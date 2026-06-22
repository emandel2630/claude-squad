"""Port of the Go ``config`` package (claude-squad/config).

Re-exports the public surface of ``config.go`` and ``state.go`` so the package
namespace mirrors the Go package, e.g.::

    from claude_squad import config
    cfg = config.LoadConfig()
    config.SaveConfig(cfg)
    state = config.LoadState()
    state.SetHelpScreensSeen(1)
"""

from __future__ import annotations

from claude_squad.config.config import (
    Config,
    ConfigFileName,
    DEFAULT_PROGRAM,
    DefaultConfig,
    GetClaudeCommand,
    GetConfigDir,
    LoadConfig,
    Profile,
    SaveConfig,
    default_config,
    get_claude_command,
    get_config_dir,
    load_config,
    marshal_indent,
    save_config,
)
from claude_squad.config.state import (
    AppState,
    DefaultState,
    InstanceStorage,
    InstancesFileName,
    LoadState,
    RawMessage,
    SaveState,
    State,
    StateFileName,
    StateManager,
    default_state,
    load_state,
    save_state,
)

__all__ = [
    # config.go
    "ConfigFileName",
    "DEFAULT_PROGRAM",
    "Profile",
    "Config",
    "GetConfigDir",
    "get_config_dir",
    "GetClaudeCommand",
    "get_claude_command",
    "DefaultConfig",
    "default_config",
    "LoadConfig",
    "load_config",
    "SaveConfig",
    "save_config",
    "marshal_indent",
    # state.go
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
