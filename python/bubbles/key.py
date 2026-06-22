"""``bubbles.key`` -- key binding *metadata* (no matching logic).

Faithful, minimal port of the subset of
``github.com/charmbracelet/bubbles/key`` that claude-squad actually uses.  In
the Go app, ``key.Binding`` values are built once in ``keys/keys.go`` purely to
carry **help metadata** (a display key + a description) which ``ui/menu.go``
reads back via ``binding.Help().Key`` / ``binding.Help().Desc``.  The actual
key *matching* is done elsewhere through the plain-string
``keys.GlobalKeyStringsMap``, so this module deliberately omits ``Matches``,
``SetEnabled``, ``Enabled``, etc.

Call-site surface (the entire API needed):

    key.NewBinding(key.WithKeys("up", "k"), key.WithHelp("↑/k", "up"))
    binding.Help().Key      # -> "↑/k"
    binding.Help().Desc     # -> "up"
    binding.Keys            # -> ["up", "k"]

Python mirror::

    from bubbles import key
    b = key.new_binding(key.with_keys("up", "k"), key.with_help("↑/k", "up"))
    b.help().key            # "↑/k"
    b.help().desc           # "up"
    b.keys                  # ["up", "k"]

For Go-name parity the attribute ``Keys`` and methods ``Help`` are also exposed
as aliases.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, List

__all__ = [
    "Help",
    "Binding",
    "new_binding",
    "with_keys",
    "with_help",
    "NewBinding",
    "WithKeys",
    "WithHelp",
]


@dataclass(frozen=True)
class Help:
    """Help metadata for a binding (mirrors ``key.Help``).

    ``key`` is the *display* string shown in the menu (e.g. ``"↑/k"``,
    ``"shift+↑"``) -- not necessarily the literal key tokens.  ``desc`` is the
    human-readable description (e.g. ``"up"``, ``"new with prompt"``).
    """

    key: str = ""
    desc: str = ""

    # Go-name aliases (``Help().Key`` / ``Help().Desc``).
    @property
    def Key(self) -> str:  # noqa: N802 - Go-name alias
        return self.key

    @property
    def Desc(self) -> str:  # noqa: N802 - Go-name alias
        return self.desc


@dataclass
class Binding:
    """A key binding carrying help metadata (mirrors ``key.Binding``).

    Only ``keys`` (the literal key tokens) and the help metadata are stored.
    There is intentionally no matching logic -- claude-squad matches keys via
    plain strings, and uses ``Binding`` purely for its ``Help()``.
    """

    keys: List[str] = field(default_factory=list)
    _help_key: str = ""
    _help_desc: str = ""

    def help(self) -> Help:
        """Return the :class:`Help` metadata (mirrors ``binding.Help()``)."""
        return Help(key=self._help_key, desc=self._help_desc)

    # Go-name aliases so call sites can use ``binding.Help()`` / ``binding.Keys``.
    def Help(self) -> Help:  # noqa: N802 - Go-name alias
        return self.help()

    @property
    def Keys(self) -> List[str]:  # noqa: N802 - Go-name alias
        return self.keys


# A functional option mutates a Binding in place during construction.
BindingOpt = Callable[[Binding], None]


def with_keys(*keys: str) -> BindingOpt:
    """Functional option setting the binding's literal key tokens.

    Mirrors ``key.WithKeys(keys ...string)``.
    """

    def _opt(b: Binding) -> None:
        b.keys = list(keys)

    return _opt


def with_help(key: str, desc: str) -> BindingOpt:
    """Functional option setting the binding's help key/description.

    Mirrors ``key.WithHelp(key, desc string)``.
    """

    def _opt(b: Binding) -> None:
        b._help_key = key
        b._help_desc = desc

    return _opt


def new_binding(*opts: BindingOpt) -> Binding:
    """Construct a :class:`Binding`, applying each functional option.

    Mirrors ``key.NewBinding(opts ...BindingOpt)``.
    """
    b = Binding()
    for opt in opts:
        opt(b)
    return b


# Go-name aliases for the constructor / options.
NewBinding = new_binding
WithKeys = with_keys
WithHelp = with_help
