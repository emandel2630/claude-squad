"""Port of the Go ``daemon`` package (claude-squad/daemon).

Re-exports the public surface so the package namespace mirrors the Go package,
e.g.::

    from claude_squad import daemon

    daemon.StopDaemon()
    daemon.LaunchDaemon()
    daemon.RunDaemon(cfg)

The platform-specific ``getSysProcAttr`` (Go's ``daemon_unix.go`` /
``daemon_windows.go``) is folded into :mod:`.daemon` behind an ``os.name`` guard
and exposed as ``get_sys_proc_attr``.
"""

from __future__ import annotations

from claude_squad.daemon.daemon import (
    LaunchDaemon,
    RunDaemon,
    StopDaemon,
    get_sys_proc_attr,
    launch_daemon,
    run_daemon,
    stop_daemon,
)

__all__ = [
    "RunDaemon",
    "run_daemon",
    "LaunchDaemon",
    "launch_daemon",
    "StopDaemon",
    "stop_daemon",
    "get_sys_proc_attr",
]
