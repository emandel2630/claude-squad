"""``bubbles`` -- the Bubble Tea component library for the claude-squad port.

Faithful, minimal Python reimplementation of the subset of
``github.com/charmbracelet/bubbles`` that claude-squad depends on.  Only the
components actually used by the Go app are provided, each as a submodule that
mirrors the upstream package name:

* :mod:`bubbles.key`      -- key-binding help metadata (``key.NewBinding`` etc.)
* :mod:`bubbles.viewport` -- scrollable content window (diff / preview / terminal)
* :mod:`bubbles.spinner`  -- animated loading indicator (list rows)
* :mod:`bubbles.textarea` -- multi-line text input (prompt overlay)

These depend on :mod:`tea` (runtime types / Cmds), :mod:`lipgloss` (styling) and
:mod:`ansi` (width math).  Components deliberately **not** ported (out of scope
per the foundation spec): ``help``, ``list``, ``textinput`` (single-line),
``table``, ``paginator``, ``progress``, ``stopwatch``, ``timer``.

Usage mirrors the Go import style::

    from bubbles import key, viewport, spinner, textarea

    vp = viewport.new(0, 0)
    s = spinner.new(spinner.with_spinner(spinner.MINI_DOT))
    ti = textarea.new()
    b = key.new_binding(key.with_keys("up", "k"), key.with_help("↑/k", "up"))
"""

from __future__ import annotations

from . import key, spinner, textarea, viewport

__all__ = ["key", "viewport", "spinner", "textarea"]
