"""Port of the Go ``daemon`` package (claude-squad/daemon).

Implements the background process that loads all sessions and runs AutoYes mode
on them:

* :func:`RunDaemon` -- the poll loop (at ``daemon_poll_interval`` ms), forcing
  every loaded instance into AutoYes mode, tapping Enter on pending prompts and
  refreshing diff stats, with graceful SIGINT/SIGTERM handling.
* :func:`LaunchDaemon` -- spawn ``<execpath> --daemon`` as a detached child and
  record its PID in ``~/.claude-squad/daemon.pid``.
* :func:`StopDaemon` -- read the PID file, kill the process, and clean up.

The Go source spans three files (``daemon.go``, ``daemon_unix.go``,
``daemon_windows.go``); the platform-specific ``getSysProcAttr`` is folded into
this module behind an ``os.name`` guard.

External contracts preserved byte-for-byte:

* PID file ``~/.claude-squad/daemon.pid`` contents are the decimal PID with **no
  trailing newline**, written with mode ``0o644``.
* The CLI flag is exactly ``--daemon``.
* Error/log strings are identical to the Go source -- including the typo
  ``failed to load instacnes: %w``.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
from typing import List, Optional

from claude_squad import config
from claude_squad import log
from claude_squad import session

__all__ = [
    "RunDaemon",
    "run_daemon",
    "LaunchDaemon",
    "launch_daemon",
    "StopDaemon",
    "stop_daemon",
    "get_sys_proc_attr",
]


# ---------------------------------------------------------------------------
# RunDaemon
# ---------------------------------------------------------------------------
def RunDaemon(cfg: "config.Config") -> None:
    """Run the daemon: poll all sessions and run AutoYes mode on them.

    Mirrors Go's ``RunDaemon(cfg *config.Config) error``. It is expected that the
    main process kills the daemon when the main process starts.

    Raises ``RuntimeError`` for storage/load failures (the Go ``%w``-wrapped
    early returns); polling and save errors are logged, not raised, matching the
    Go control flow which always returns ``nil`` once the loop starts.
    """
    log.InfoLog.Printf("starting daemon")
    state = config.LoadState()
    try:
        storage = session.NewStorage(state)
    except Exception as err:  # noqa: BLE001
        raise RuntimeError("failed to initialize storage: {}".format(err)) from err

    try:
        instances: List["session.Instance"] = storage.LoadInstances()
    except Exception as err:  # noqa: BLE001
        raise RuntimeError("failed to load instacnes: {}".format(err)) from err

    for instance in instances:
        # Assume AutoYes is true if the daemon is running.
        instance.AutoYes = True

    # cfg.DaemonPollInterval is in milliseconds; time.sleep takes seconds.
    poll_interval = cfg.DaemonPollInterval / 1000.0

    # If we get an error for a session, it's likely that we'll keep getting the
    # error. Log every 60 seconds.
    every_n = log.NewEvery(60)

    # stopCh broadcasts shutdown to the polling thread; the WaitGroup is a join.
    stop_ch = threading.Event()

    def _poll_loop() -> None:
        while True:
            for instance in instances:
                # We only store started instances, but check anyway.
                if instance.Started() and not instance.Paused():
                    _updated, has_prompt = instance.HasUpdated()
                    if has_prompt:
                        instance.TapEnter()
                        try:
                            instance.UpdateDiffStats()
                        except Exception as err:  # noqa: BLE001
                            if every_n.ShouldLog():
                                log.WarningLog.Printf(
                                    "could not update diff stats for %s: %v",
                                    instance.Title,
                                    err,
                                )

            # Handle stop before ticker.
            if stop_ch.is_set():
                return

            # Wait one poll interval (Go: <-ticker.C; ticker.Reset(pollInterval)).
            # Event.wait returns early if stop is signalled, which is fine: the
            # next loop iteration's stop check returns immediately.
            stop_ch.wait(poll_interval)

    wg = threading.Thread(target=_poll_loop, daemon=True)
    wg.start()

    # Notify on SIGINT (Ctrl+C) and SIGTERM. Save instances before exiting.
    sig = _wait_for_signal((signal.SIGINT, signal.SIGTERM))
    log.InfoLog.Printf("received signal %s", _signal_string(sig))

    # Stop the goroutine so we don't race.
    stop_ch.set()
    wg.join()

    try:
        storage.SaveInstances(instances)
    except Exception as err:  # noqa: BLE001
        log.ErrorLog.Printf(
            "failed to save instances when terminating daemon: %v", err
        )
    return None


def _wait_for_signal(signals) -> int:
    """Block until one of ``signals`` is received and return its number.

    Mirrors Go's ``signal.Notify(sigChan, SIGINT, SIGTERM); sig := <-sigChan``
    (buffered channel, capacity 1). Uses a threading.Event set from the signal
    handlers so this works regardless of whether the daemon runs on the main
    thread. Previous handlers are restored before returning.
    """
    received: dict = {"sig": None}
    done = threading.Event()
    previous = {}

    def _handler(signum, _frame):
        if received["sig"] is None:
            received["sig"] = signum
        done.set()

    for s in signals:
        try:
            previous[s] = signal.signal(s, _handler)
        except (ValueError, OSError, RuntimeError):
            # signal.signal only works on the main thread; if it can't be
            # installed we simply skip it (the other signal may still arrive).
            previous[s] = None

    try:
        # Wait without a timeout. A bare wait() blocks the interpreter from
        # delivering signals on some platforms, so poll with a short timeout.
        while not done.is_set():
            done.wait(0.5)
    finally:
        for s, prev in previous.items():
            if prev is not None:
                try:
                    signal.signal(s, prev)
                except (ValueError, OSError, RuntimeError):
                    pass

    return received["sig"]


def _signal_string(signum: Optional[int]) -> str:
    """Render a signal the way Go's ``os.Signal.String()`` does.

    Go prints names like ``interrupt`` (SIGINT) and ``terminated`` (SIGTERM).
    """
    if signum is None:
        return ""
    names = {
        getattr(signal, "SIGINT", None): "interrupt",
        getattr(signal, "SIGTERM", None): "terminated",
    }
    name = names.get(signum)
    if name is not None:
        return name
    try:
        return signal.Signals(signum).name
    except (ValueError, AttributeError):
        return str(signum)


# ---------------------------------------------------------------------------
# LaunchDaemon
# ---------------------------------------------------------------------------
def LaunchDaemon() -> None:
    """Launch the daemon process (Go ``LaunchDaemon``).

    Spawns ``<execpath> --daemon`` detached from the parent, records its PID in
    ``~/.claude-squad/daemon.pid`` (decimal, no trailing newline, mode 0o644),
    and returns without waiting for the child.

    Raises ``RuntimeError`` (the Go ``%w``-wrapped errors) on failure.
    """
    # Find the claude squad binary. Go uses os.Executable() (the running binary);
    # the Python equivalent is the interpreter running this program.
    try:
        exec_path = _executable()
    except Exception as err:  # noqa: BLE001
        raise RuntimeError("failed to get executable path: {}".format(err)) from err

    # exec.Command(execPath, "--daemon") with stdio detached.
    try:
        proc = subprocess.Popen(
            [exec_path, "--daemon"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **get_sys_proc_attr(),
        )
    except Exception as err:  # noqa: BLE001
        raise RuntimeError("failed to start child process: {}".format(err)) from err

    log.InfoLog.Printf("started daemon child process with PID: %d", proc.pid)

    # Save PID to a file for later management.
    try:
        pid_dir = config.GetConfigDir()
    except Exception as err:  # noqa: BLE001
        raise RuntimeError("failed to get config directory: {}".format(err)) from err

    pid_file = os.path.join(pid_dir, "daemon.pid")
    try:
        _write_pid_file(pid_file, proc.pid)
    except Exception as err:  # noqa: BLE001
        raise RuntimeError("failed to write PID file: {}".format(err)) from err

    # Don't wait for the child to exit, it's detached.
    return None


def _executable() -> str:
    """Return the path of the running executable (Go ``os.Executable``).

    ``sys.executable`` is the interpreter; that is the right analogue for a
    Python deployment of claude-squad, since the daemon is re-launched via the
    same interpreter with the ``--daemon`` flag.
    """
    exe = sys.executable
    if not exe:
        raise OSError("executable path is empty")
    return exe


def _write_pid_file(pid_file: str, pid: int) -> None:
    """Write the decimal PID to ``pid_file`` with mode 0o644 and no newline.

    Mirrors ``os.WriteFile(pidFile, []byte(fmt.Sprintf("%d", pid)), 0644)``.
    """
    data = "{:d}".format(pid).encode("ascii")
    fd = os.open(pid_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    # os.open honors the mode only on creation; ensure 0o644 even if it existed.
    try:
        os.chmod(pid_file, 0o644)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# StopDaemon
# ---------------------------------------------------------------------------
def StopDaemon() -> None:
    """Stop a running daemon if one exists (Go ``StopDaemon``).

    Returns without error if the daemon is not found (no PID file). Reads the
    PID, kills the process, removes the PID file, and logs success.

    Raises ``RuntimeError`` (the Go ``%w``-wrapped errors) on failure.
    """
    try:
        pid_dir = config.GetConfigDir()
    except Exception as err:  # noqa: BLE001
        raise RuntimeError("failed to get config directory: {}".format(err)) from err

    pid_file = os.path.join(pid_dir, "daemon.pid")
    try:
        with open(pid_file, "rb") as f:
            data = f.read()
    except FileNotFoundError:
        # os.IsNotExist(err) -> assume the daemon does not exist.
        return None
    except OSError as err:
        raise RuntimeError("failed to read PID file: {}".format(err)) from err

    pid = _sscanf_int(data)
    if pid is None:
        raise RuntimeError(
            "invalid PID file format: expected integer in PID file"
        )

    proc = _find_process(pid)
    if proc is None:
        raise RuntimeError("failed to find daemon process: process not found")

    try:
        _kill_process(pid)
    except Exception as err:  # noqa: BLE001
        raise RuntimeError("failed to stop daemon process: {}".format(err)) from err

    # Clean up PID file.
    try:
        os.remove(pid_file)
    except OSError as err:
        raise RuntimeError("failed to remove PID file: {}".format(err)) from err

    log.InfoLog.Printf("daemon process (PID: %d) stopped successfully", pid)
    return None


def _sscanf_int(data: bytes) -> Optional[int]:
    """Parse a leading decimal integer from ``data`` (Go ``fmt.Sscanf("%d")``).

    Go's ``Sscanf`` reads an optional sign and digits, skipping leading
    whitespace, and ignores trailing content. Returns ``None`` if no integer is
    present (Go would return an error).
    """
    try:
        text = data.decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return None
    text = text.lstrip()
    if not text:
        return None
    i = 0
    if text[0] in "+-":
        i = 1
    start_digits = i
    while i < len(text) and text[i].isdigit():
        i += 1
    if i == start_digits:
        return None
    try:
        return int(text[:i])
    except ValueError:
        return None


def _find_process(pid: int):
    """Analogue of ``os.FindProcess(pid)``.

    On Unix, ``os.FindProcess`` never fails; we mirror that by returning the PID
    itself (a truthy sentinel) so the caller proceeds to kill it.
    """
    return pid


def _kill_process(pid: int) -> None:
    """Kill the process by PID (Go ``proc.Kill()``)."""
    if os.name == "nt":
        # On Windows, terminate via TerminateProcess equivalent.
        subprocess.run(
            ["taskkill", "/F", "/PID", str(pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
        return
    os.kill(pid, signal.SIGKILL)


# ---------------------------------------------------------------------------
# getSysProcAttr (platform-specific detach attributes)
# ---------------------------------------------------------------------------
def get_sys_proc_attr() -> dict:
    """Return platform-specific ``subprocess.Popen`` kwargs to detach the child.

    Mirrors the Go ``getSysProcAttr`` split across ``daemon_unix.go`` /
    ``daemon_windows.go`` behind an ``os.name`` guard:

    * Unix (``daemon_unix.go``): ``SysProcAttr{Setsid: true}`` -> ``start_new_session``
      (which calls ``setsid`` in the child, creating a new session).
    * Windows (``daemon_windows.go``):
      ``CreationFlags = CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS``.
    """
    if os.name == "nt":
        create_new_process_group = getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200
        )
        detached_process = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        return {"creationflags": create_new_process_group | detached_process}
    # Unix: new session, detaching from the controlling terminal.
    return {"start_new_session": True}


# snake_case aliases for Pythonic call sites.
run_daemon = RunDaemon
launch_daemon = LaunchDaemon
stop_daemon = StopDaemon
