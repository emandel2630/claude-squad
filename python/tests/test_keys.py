"""Pin down the ``claude_squad.keys`` package (contracts.md §g, specs/keys.md).

The Go ``keys/keys.go`` has no ``*_test.go``; this is the self-test mandated by
the porting contract.  It verifies the byte-exact contract:

* :class:`KeyName` iota values 0..18 (incl. unused ``KeyReview``/``KeyPush``);
* :data:`GlobalKeyStringsMap` has exactly the 19 case-sensitive entries;
* :data:`GlobalkeyBindings` has the 16 bound entries + ``KeySubmitName``
  (17 total), each carrying the exact Unicode help strings (``↑``/``↓``/``↵``);
* ``KeyReview``/``KeyPush`` are absent from both maps;
* ``KeySubmitName`` is present only in ``GlobalkeyBindings``.
"""

import pytest

from claude_squad import keys
from claude_squad.keys import GlobalKeyStringsMap, GlobalkeyBindings, KeyName


# ===========================================================================
# KeyName iota values (wire contract: 0..18)
# ===========================================================================

EXPECTED_IOTA = {
    "KeyUp": 0,
    "KeyDown": 1,
    "KeyEnter": 2,
    "KeyNew": 3,
    "KeyKill": 4,
    "KeyQuit": 5,
    "KeyReview": 6,
    "KeyPush": 7,
    "KeySubmit": 8,
    "KeyTab": 9,
    "KeySubmitName": 10,
    "KeyCheckout": 11,
    "KeyResume": 12,
    "KeyPrompt": 13,
    "KeyHelp": 14,
    "KeyShiftUp": 15,
    "KeyShiftDown": 16,
    "KeyMoveUp": 17,
    "KeyMoveDown": 18,
}


@pytest.mark.parametrize("name,value", list(EXPECTED_IOTA.items()))
def test_keyname_iota_values(name, value):
    assert int(KeyName[name]) == value
    # Module-level alias mirrors Go package-level constant.
    assert int(getattr(keys, name)) == value


def test_keyname_is_int_comparable():
    # Go: `type KeyName int`; IntEnum members compare equal to plain ints.
    assert KeyName.KeyEnter == 2
    assert keys.KeyEnter == 2
    name = GlobalKeyStringsMap["enter"]
    assert name == keys.KeyEnter


def test_keyname_member_count():
    assert len(KeyName) == 19


# ===========================================================================
# GlobalKeyStringsMap (exactly 19 case-sensitive entries)
# ===========================================================================

EXPECTED_STRINGS = {
    "up": KeyName.KeyUp,
    "k": KeyName.KeyUp,
    "down": KeyName.KeyDown,
    "j": KeyName.KeyDown,
    "shift+up": KeyName.KeyShiftUp,
    "shift+down": KeyName.KeyShiftDown,
    "J": KeyName.KeyMoveDown,
    "K": KeyName.KeyMoveUp,
    "N": KeyName.KeyPrompt,
    "enter": KeyName.KeyEnter,
    "o": KeyName.KeyEnter,
    "n": KeyName.KeyNew,
    "D": KeyName.KeyKill,
    "q": KeyName.KeyQuit,
    "tab": KeyName.KeyTab,
    "c": KeyName.KeyCheckout,
    "r": KeyName.KeyResume,
    "p": KeyName.KeySubmit,
    "?": KeyName.KeyHelp,
}


def test_strings_map_has_exactly_19_entries():
    assert len(GlobalKeyStringsMap) == 19


def test_strings_map_exact_contents():
    assert GlobalKeyStringsMap == EXPECTED_STRINGS


@pytest.mark.parametrize(
    "s,expected",
    [
        ("J", KeyName.KeyMoveDown),  # capital J -> MoveDown (not Down!)
        ("K", KeyName.KeyMoveUp),  # capital K -> MoveUp (not Up!)
        ("N", KeyName.KeyPrompt),  # capital N -> Prompt (not New!)
        ("j", KeyName.KeyDown),
        ("k", KeyName.KeyUp),
        ("n", KeyName.KeyNew),
        ("D", KeyName.KeyKill),
        ("enter", KeyName.KeyEnter),
        ("o", KeyName.KeyEnter),
    ],
)
def test_strings_map_spot_checks(s, expected):
    assert GlobalKeyStringsMap[s] == expected


def test_strings_map_case_sensitive():
    # "J" != "j", "K" != "k", "N" != "n", "D" != "d".
    assert "d" not in GlobalKeyStringsMap
    assert GlobalKeyStringsMap["J"] != GlobalKeyStringsMap["j"]
    assert GlobalKeyStringsMap["K"] != GlobalKeyStringsMap["k"]
    assert GlobalKeyStringsMap["N"] != GlobalKeyStringsMap["n"]


def test_review_and_push_absent_from_strings_map():
    assert KeyName.KeyReview not in GlobalKeyStringsMap.values()
    assert KeyName.KeyPush not in GlobalKeyStringsMap.values()


def test_submit_name_absent_from_strings_map():
    # KeySubmitName lives only in GlobalkeyBindings.
    assert KeyName.KeySubmitName not in GlobalKeyStringsMap.values()


# ===========================================================================
# GlobalkeyBindings (16 bound + KeySubmitName = 17), exact help strings
# ===========================================================================

EXPECTED_BINDINGS = {
    KeyName.KeyUp: (["up", "k"], "↑/k", "up"),
    KeyName.KeyDown: (["down", "j"], "↓/j", "down"),
    KeyName.KeyShiftUp: (["shift+up"], "shift+↑", "scroll"),
    KeyName.KeyShiftDown: (["shift+down"], "shift+↓", "scroll"),
    KeyName.KeyEnter: (["enter", "o"], "↵/o", "open"),
    KeyName.KeyNew: (["n"], "n", "new"),
    KeyName.KeyKill: (["D"], "D", "kill"),
    KeyName.KeyHelp: (["?"], "?", "help"),
    KeyName.KeyQuit: (["q"], "q", "quit"),
    KeyName.KeySubmit: (["p"], "p", "push branch"),
    KeyName.KeyPrompt: (["N"], "N", "new with prompt"),
    KeyName.KeyCheckout: (["c"], "c", "checkout"),
    KeyName.KeyTab: (["tab"], "tab", "switch tab"),
    KeyName.KeyResume: (["r"], "r", "resume"),
    KeyName.KeyMoveUp: (["K"], "K", "move up"),
    KeyName.KeyMoveDown: (["J"], "J", "move down"),
    KeyName.KeySubmitName: (["enter"], "enter", "submit name"),
}


def test_bindings_total_count_is_17():
    # 16 bound + KeySubmitName (special).
    assert len(GlobalkeyBindings) == 17


@pytest.mark.parametrize("name,spec", list(EXPECTED_BINDINGS.items()))
def test_bindings_keys_and_help(name, spec):
    expected_keys, help_key, help_desc = spec
    binding = GlobalkeyBindings[name]
    assert binding.keys == expected_keys
    assert binding.help().key == help_key
    assert binding.help().desc == help_desc
    # Go-name aliases used by menu.go.
    assert binding.Help().Key == help_key
    assert binding.Help().Desc == help_desc


def test_bindings_exact_keyset():
    assert set(GlobalkeyBindings.keys()) == set(EXPECTED_BINDINGS.keys())


def test_review_and_push_absent_from_bindings():
    assert KeyName.KeyReview not in GlobalkeyBindings
    assert KeyName.KeyPush not in GlobalkeyBindings


def test_submit_name_present_in_bindings():
    assert KeyName.KeySubmitName in GlobalkeyBindings


def test_unicode_help_codepoints():
    # Guard against accidental ASCII substitution of the arrows.
    assert GlobalkeyBindings[KeyName.KeyUp].help().key == "↑/k"
    assert GlobalkeyBindings[KeyName.KeyDown].help().key == "↓/j"
    assert GlobalkeyBindings[KeyName.KeyShiftUp].help().key == "shift+↑"
    assert GlobalkeyBindings[KeyName.KeyShiftDown].help().key == "shift+↓"
    assert GlobalkeyBindings[KeyName.KeyEnter].help().key == "↵/o"
