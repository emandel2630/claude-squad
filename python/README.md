# Claude Squad — Python port

A faithful, **drop-in-compatible** Python port of [claude-squad](https://github.com/smtg-ai/claude-squad)
(`cs`), the terminal app that manages multiple AI agents (Claude Code, Codex, Gemini, Aider, …)
in isolated tmux sessions and git worktrees.

This port reproduces the original Go application's behavior, on-disk formats, CLI surface,
and terminal UI. It reads and writes the **same** `~/.claude-squad/config.json`,
`state.json`, worktrees, and tmux sessions as the Go build, so the two are interchangeable.

## Architecture

The Go packages map 1:1 onto Python packages. The Charm TUI stack (Bubble Tea, Lip Gloss,
Bubbles) has no faithful PyPI equivalent, so it is vendored as a minimal, behavior-matched
runtime built on `rich` + `wcwidth`.

```
python/
├── ansi/         # printable-width / truncate / cut (ANSI- & wide-char-aware) — reflow/runewidth/muesli-ansi
├── lipgloss/     # styling + box-layout shim over rich (Style, Border, Join*, Place, Color)
├── tea/          # Bubble Tea Elm runtime (Model/Msg/Cmd, Program loop, key/mouse decoder, raw mode)
├── bubbles/      # key, viewport, spinner, textarea (only the subset claude-squad uses)
├── claude_squad/
│   ├── log/  keys/  cmd/            # leaf packages
│   ├── config/                     # config.json + state.json (exact schema/defaults)
│   ├── session/
│   │   ├── git/                    # worktrees, diff, branch ops (exact git/gh argv)
│   │   ├── tmux/                   # sessions, pty, capture (exact tmux argv)
│   │   ├── instance.py storage.py  # instance lifecycle + JSON persistence
│   ├── daemon/                     # autoyes background daemon
│   ├── ui/  ui/overlay/            # panes (list/menu/diff/preview/terminal/tabbed) + overlays
│   ├── app/app.py app/help.py      # the `home` Bubble Tea model + help screens
│   └── main.py __main__.py         # `cs` CLI (argparse, mirrors cobra)
├── web/                            # the marketing site, ported Next.js → FastAPI + Jinja2
└── tests/                          # pytest mirror of the Go *_test.go suites + parity tests
```

## Install

```bash
cd python
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/cs            # or: .venv/bin/python -m claude_squad
```

Prerequisites (same as upstream): `tmux` and `gh` on PATH.

## CLI

```
cs                 # run the TUI (from within a git repo)
cs -p "<program>"  # set the program for new instances (default: claude)
cs -y              # experimental auto-accept (autoyes) mode
cs reset           # reset all stored instances + tmux sessions + worktrees
cs debug           # print config path + config JSON
cs version         # print version
```

## Tests

```bash
cd python
.venv/bin/python -m pytest tests/ -q     # core port: 604 tests
.venv/bin/python -m pytest web/ -q       # web port:  40 tests
```

The test suite ports every Go `*_test.go` (config, git, tmux, ui/list, ui/preview,
ui/terminal, app) with the same assertions, plus parity tests for the vendored runtime
and the JSON wire formats. Behavior was validated against the original Go binary as a live
oracle (its full suite is green and produces identical CLI/wire output).

## Fidelity notes

- **Wire formats** (config.json, state.json, instances, daemon.pid), **file paths**,
  **git/gh/tmux command argv**, **error/format strings**, and **keybindings** are matched
  byte-for-byte (see the contract catalog used during the port).
- **TUI rendering** targets *appearance* parity (visible layout, dimensions, colors), not
  byte-identical ANSI escape sequences — the vendored `lipgloss` emits SGR via `rich`, which
  differs from Go's `termenv` in escape ordering but renders identically on screen.
- The Elm runtime runs each `Cmd` on its own worker thread (mirroring Go's goroutine-per-Cmd),
  so blocking git/tmux/sleep commands never stall the UI.
