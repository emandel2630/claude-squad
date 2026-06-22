"""Port of the Go ``main.go`` (claude-squad entry point).

Mirrors the cobra CLI with :mod:`argparse` (see foundation.md §4.4): a root
command with three subcommands (``reset``, ``debug``, ``version``) and the root
flags ``--program/-p`` (string), ``--autoyes/-y`` (bool) and the hidden
``--daemon`` (bool). The help / usage / error rendering is overridden so the
output is byte-identical to cobra's (contracts §g), while argparse keeps the
parsing logic.

Each cobra ``RunE``/``Run`` maps to a Python handler. ``Execute()`` maps to
``parse_args`` + dispatch; the top-level ``if err := rootCmd.Execute(); err !=
nil { fmt.Println(err) }`` is reproduced by catching the dispatch error and
printing it via :func:`print` (no ANSI), matching ``fmt.Println(err)``.

The ``cs`` / ``claude-squad`` console entry points resolve to :func:`main`.
"""

from __future__ import annotations

import argparse
import json
import os
import os.path
import sys

from claude_squad import config
from claude_squad import daemon
from claude_squad import log
from claude_squad import session
from claude_squad import cmd as cmd2
from claude_squad.app import app
from claude_squad.session import git
from claude_squad.session import tmux

# ---------------------------------------------------------------------------
# Global state (mirrors main.go's package-level vars)
# ---------------------------------------------------------------------------

# var version = "1.0.19"
version = "1.0.19"

# var binName string  (populated in main(); used by error strings + help).
binName = "claude-squad"

# Static cobra metadata (contracts §g).
_ROOT_SHORT = (
    "Claude Squad - Manage multiple AI agents like Claude Code, Aider, Codex, and Amp."
)
_FLAG_PROGRAM_HELP = (
    "Program to run in new instances (e.g. 'aider --model ollama_chat/gemma3:1b')"
)
_FLAG_AUTOYES_HELP = (
    "[experimental] If enabled, all instances will automatically accept prompts"
)
_FLAG_DAEMON_HELP = (
    "Run a program that loads all sessions and runs autoyes mode on them."
)

_SUB_DEBUG_SHORT = "Print debug information like config paths"
_SUB_VERSION_SHORT = "Print the version number"
_SUB_RESET_SHORT = "Reset all stored instances"


# ---------------------------------------------------------------------------
# Command handlers (cobra RunE / Run equivalents)
# ---------------------------------------------------------------------------


def _root_run(program_flag: str, autoyes_flag: bool, daemon_flag: bool):
    """Root command handler (cobra ``rootCmd.RunE``).

    Returns ``None`` on success or an ``Exception`` on a fatal error (mirrors
    Go's ``error`` return). Non-fatal errors are logged, not returned.
    """
    # ctx := context.Background()
    ctx = None  # context.Background() has no Python analogue; app.run ignores it.

    log.Initialize(daemon_flag)
    try:
        if daemon_flag:
            cfg = config.LoadConfig()
            err = None
            try:
                daemon.RunDaemon(cfg)
            except Exception as e:  # noqa: BLE001
                err = e
            # log.ErrorLog.Printf("failed to start daemon %v", err)
            log.ErrorLog.Printf("failed to start daemon %v", err)
            return err

        # Check if we're in a git repository
        try:
            current_dir = os.path.abspath(".")
        except OSError as err:
            return _wrap("failed to get current directory: %w", err)

        if not git.IsGitRepo(current_dir):
            return _err(
                "error: %s must be run from within a git repository" % binName
            )

        cfg = config.LoadConfig()

        # Program flag overrides config
        program = cfg.GetProgram()
        if program_flag != "":
            program = program_flag
        # AutoYes flag overrides config
        auto_yes = cfg.auto_yes
        if autoyes_flag:
            auto_yes = True

        launch_daemon_deferred = auto_yes

        # Kill any daemon that's running.
        try:
            daemon.StopDaemon()
        except Exception as e:  # noqa: BLE001
            log.ErrorLog.Printf("failed to stop daemon: %v", e)

        try:
            return app.Run(ctx, program, auto_yes)
        finally:
            # defer func() { if err := daemon.LaunchDaemon(); err != nil {...} }()
            if launch_daemon_deferred:
                try:
                    daemon.LaunchDaemon()
                except Exception as e:  # noqa: BLE001
                    log.ErrorLog.Printf("failed to launch daemon: %v", e)
    finally:
        # defer log.Close()
        log.Close()


def _reset_run():
    """``resetCmd.RunE`` handler. Returns ``None`` or an ``Exception``."""
    log.Initialize(False)
    try:
        state = config.LoadState()
        try:
            storage = session.NewStorage(state)
        except Exception as err:  # noqa: BLE001
            return _wrap("failed to initialize storage: %w", err)

        try:
            storage.DeleteAllInstances()
        except Exception as err:  # noqa: BLE001
            return _wrap("failed to reset storage: %w", err)
        print("Storage has been reset successfully")

        cleanup_err = tmux.CleanupSessions(cmd2.make_executor())
        if cleanup_err is not None:
            return _wrap("failed to cleanup tmux sessions: %w", cleanup_err)
        print("Tmux sessions have been cleaned up")

        try:
            git.CleanupWorktrees()
        except Exception as err:  # noqa: BLE001
            return _wrap("failed to cleanup worktrees: %w", err)
        print("Worktrees have been cleaned up")

        # Kill any daemon that's running.
        try:
            daemon.StopDaemon()
        except Exception as err:  # noqa: BLE001
            return err
        print("daemon has been stopped")

        return None
    finally:
        log.Close()


def _debug_run():
    """``debugCmd.Run`` handler. Returns ``None`` or an ``Exception``.

    The Go command is declared with ``Run`` (not ``RunE``); the inner closure
    nonetheless returns an error which cobra discards for a plain ``Run``. We
    return it so the caller can surface it the same way (it never does in
    practice because ``GetConfigDir`` only fails when ``$HOME`` is unset).
    """
    log.Initialize(False)
    try:
        cfg = config.LoadConfig()

        try:
            config_dir = config.GetConfigDir()
        except Exception as err:  # noqa: BLE001
            return _wrap("failed to get config directory: %w", err)

        # configJson, _ := json.MarshalIndent(cfg, "", "  ")  (error ignored)
        try:
            config_json = cfg.marshal_indent()
        except Exception:  # noqa: BLE001
            config_json = b""

        # fmt.Printf("Config: %s\n%s\n", filepath.Join(...), configJson)
        path = os.path.join(config_dir, config.ConfigFileName)
        sys.stdout.write(
            "Config: %s\n%s\n" % (path, config_json.decode("utf-8"))
        )

        return None
    finally:
        log.Close()


def _version_run():
    """``versionCmd.Run`` handler (cannot error)."""
    # fmt.Printf("%s version %s\n", binName, version)
    sys.stdout.write("%s version %s\n" % (binName, version))
    # fmt.Printf("https://github.com/smtg-ai/claude-squad/releases/tag/v%s\n", version)
    sys.stdout.write(
        "https://github.com/smtg-ai/claude-squad/releases/tag/v%s\n" % version
    )


# ---------------------------------------------------------------------------
# Cobra-exact help / usage / error rendering on top of argparse
# ---------------------------------------------------------------------------


class _CobraExit(Exception):
    """Internal signal carrying the process exit code (mirrors cobra/os.Exit)."""

    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code


def _root_help() -> str:
    """Reproduce ``claude-squad --help`` byte-for-byte (cobra layout)."""
    return (
        "%s\n"
        "\n"
        "Usage:\n"
        "  %s [flags]\n"
        "  %s [command]\n"
        "\n"
        "Available Commands:\n"
        "  completion  Generate the autocompletion script for the specified shell\n"
        "  debug       Print debug information like config paths\n"
        "  help        Help about any command\n"
        "  reset       Reset all stored instances\n"
        "  version     Print the version number\n"
        "\n"
        "Flags:\n"
        "  -y, --autoyes          [experimental] If enabled, all instances will "
        "automatically accept prompts\n"
        "  -h, --help             help for %s\n"
        "  -p, --program string   Program to run in new instances "
        "(e.g. 'aider --model ollama_chat/gemma3:1b')\n"
        "\n"
        'Use "%s [command] --help" for more information about a command.\n'
        % (_ROOT_SHORT, binName, binName, binName, binName)
    )


def _sub_help(use: str, short: str) -> str:
    """Reproduce ``claude-squad <sub> --help`` byte-for-byte (cobra layout)."""
    return (
        "%s\n"
        "\n"
        "Usage:\n"
        "  %s %s [flags]\n"
        "\n"
        "Flags:\n"
        "  -h, --help   help for %s\n" % (short, binName, use, use)
    )


def _unknown_command(name: str) -> None:
    """Reproduce cobra's unknown-command path (stderr + returned error)."""
    sys.stderr.write(
        'Error: unknown command "%s" for "%s"\n' % (name, binName)
    )
    sys.stderr.write("Run '%s --help' for usage.\n" % binName)
    # cobra returns the error from Execute(); main.go prints it via fmt.Println.
    print('unknown command "%s" for "%s"' % (name, binName))


def _root_usage_block() -> str:
    """The cobra usage block printed after ``Error:`` on a root RunE failure.

    Identical to :func:`_root_help` minus the leading ``Short`` line (cobra
    appends only the usage template, not the long description, to a RunE error).
    """
    return (
        "Usage:\n"
        "  %s [flags]\n"
        "  %s [command]\n"
        "\n"
        "Available Commands:\n"
        "  completion  Generate the autocompletion script for the specified shell\n"
        "  debug       Print debug information like config paths\n"
        "  help        Help about any command\n"
        "  reset       Reset all stored instances\n"
        "  version     Print the version number\n"
        "\n"
        "Flags:\n"
        "  -y, --autoyes          [experimental] If enabled, all instances will "
        "automatically accept prompts\n"
        "  -h, --help             help for %s\n"
        "  -p, --program string   Program to run in new instances "
        "(e.g. 'aider --model ollama_chat/gemma3:1b')\n"
        "\n"
        'Use "%s [command] --help" for more information about a command.\n'
        % (binName, binName, binName, binName)
    )


def _sub_usage_block(use: str) -> str:
    """The cobra usage block printed after ``Error:`` on a subcommand RunE failure."""
    return (
        "Usage:\n"
        "  %s %s [flags]\n"
        "\n"
        "Flags:\n"
        "  -h, --help   help for %s\n" % (binName, use, use)
    )


def _emit_runE_error(err: Exception, usage_block: str) -> None:
    """Reproduce cobra's default RunE error handler.

    With ``SilenceErrors``/``SilenceUsage`` both false (the claude-squad
    default), cobra writes ``Error: <err>\n`` followed by the command's usage
    template to **stderr** before returning the error to ``Execute()``. main.go
    then prints the bare error to **stdout** via ``fmt.Println(err)``.
    """
    sys.stderr.write("Error: %s\n" % err)
    # cobra's RunE error path appends one extra newline after the usage template
    # (the help path does not), so the block ends with a blank line.
    sys.stderr.write(usage_block + "\n")


# ---------------------------------------------------------------------------
# Argparse construction (foundation.md §4.4) + cobra dispatch
# ---------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    """Build the argparse mirror of the cobra command tree.

    Help output is handled separately (cobra-exact) so ``add_help`` stays off;
    we register ``-h``/``--help`` as plain store_true flags to detect them.
    """
    parser = argparse.ArgumentParser(
        prog=binName, description=_ROOT_SHORT, add_help=False
    )
    parser.add_argument("-p", "--program", default="")
    parser.add_argument("-y", "--autoyes", action="store_true")
    # MarkHidden("daemon") -> argparse.SUPPRESS
    parser.add_argument("--daemon", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("-h", "--help", action="store_true", dest="help")

    sub = parser.add_subparsers(dest="command")
    for use, short in (
        ("reset", _SUB_RESET_SHORT),
        ("debug", _SUB_DEBUG_SHORT),
        ("version", _SUB_VERSION_SHORT),
    ):
        sp = sub.add_parser(use, help=short, add_help=False)
        sp.add_argument("-h", "--help", action="store_true", dest="help")
    return parser


def execute(argv) -> int:
    """Mirror of cobra ``rootCmd.Execute()``.

    Returns the process exit code. Any fatal handler error is printed via
    :func:`print` (Go's ``fmt.Println(err)``) and yields exit code 0, matching
    main.go which prints the error but does not call ``os.Exit``.
    """
    parser = _build_parser()

    # --- Unknown subcommand: replicate cobra's exact message --------------
    # argparse with subparsers errors out itself; intercept the common case of
    # a leading non-flag token that isn't a known subcommand so we can emit
    # cobra's wording instead of argparse's.
    known = {"reset", "debug", "version"}
    for tok in argv:
        if tok.startswith("-"):
            continue
        if tok not in known:
            _unknown_command(tok)
            return 0
        break

    try:
        args = parser.parse_args(argv)
    except SystemExit as e:  # argparse error/usage path
        return int(e.code or 0)

    command = getattr(args, "command", None)

    # --- Help handling (cobra-exact) --------------------------------------
    if getattr(args, "help", False):
        if command == "reset":
            sys.stdout.write(_sub_help("reset", _SUB_RESET_SHORT))
        elif command == "debug":
            sys.stdout.write(_sub_help("debug", _SUB_DEBUG_SHORT))
        elif command == "version":
            sys.stdout.write(_sub_help("version", _SUB_VERSION_SHORT))
        else:
            sys.stdout.write(_root_help())
        return 0

    # --- Dispatch ---------------------------------------------------------
    # cobra commands root/reset/debug use RunE; version uses Run (no error).
    # On a RunE failure (SilenceErrors/SilenceUsage both false) cobra prints
    # "Error: <err>\n" + the command's usage template to stderr, then returns
    # the error to Execute(); main.go prints the bare error to stdout.
    usage_block = None
    if command == "reset":
        err = _reset_run()
        usage_block = _sub_usage_block("reset")
    elif command == "debug":
        err = _debug_run()
        usage_block = _sub_usage_block("debug")
    elif command == "version":
        _version_run()
        err = None
    else:
        err = _root_run(args.program, args.autoyes, args.daemon)
        usage_block = _root_usage_block()

    # if err := rootCmd.Execute(); err != nil { fmt.Println(err) }
    if err is not None:
        if usage_block is not None:
            _emit_runE_error(err, usage_block)
        print(err)
    return 0


# ---------------------------------------------------------------------------
# Entry point (cobra main())
# ---------------------------------------------------------------------------


def main() -> int:
    """Program entry point (Go ``main()``).

    Extracts ``binName`` from ``sys.argv[0]`` (``filepath.Base(os.Args[0])``),
    sets it as the root command name, then executes. Returns the process exit
    code (cobra/main.go never calls ``os.Exit`` explicitly, so this is 0 unless
    a usage error occurred).
    """
    global binName
    binName = os.path.basename(sys.argv[0])

    code = execute(sys.argv[1:])
    return code


# ---------------------------------------------------------------------------
# Go-interop helpers (Python raise <-> Go error returns), matching app.py style
# ---------------------------------------------------------------------------


def _err(message: str) -> Exception:
    """Build an error whose ``str()`` is exactly ``message`` (Go ``errors.New``)."""
    return RuntimeError(message)


def _wrap(format_str: str, err: Exception) -> Exception:
    """Mirror ``fmt.Errorf("... %w", err)``: substitute ``%w`` with ``str(err)``."""
    return RuntimeError(format_str.replace("%w", str(err)))


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
