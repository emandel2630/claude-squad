"""Faithful port of Go's ``session/git/diff_test.go``.

Same cases and same expected literals as ``TestParseNumstat``, verified against
the Go oracle.
"""

from __future__ import annotations

import pytest

from claude_squad.session.git import parse_numstat


# Mirrors the Go table-driven test: (name, input, wantAdded, wantRemoved).
_NUMSTAT_CASES = [
    ("empty output", "", 0, 0),
    ("single file", "3\t1\tfoo.go\n", 3, 1),
    ("multiple files sum correctly", "3\t1\tfoo.go\n10\t2\tbar/baz.go\n", 13, 3),
    ("binary files are skipped", "5\t0\tfoo.go\n-\t-\timage.png\n2\t2\tbar.go\n", 7, 2),
    ("path with tabs is preserved via SplitN", "4\t4\tpath\twith\ttabs.go\n", 4, 4),
    ("trailing newlines do not add garbage", "1\t0\ta.go\n\n\n", 1, 0),
]


@pytest.mark.parametrize(
    "input_value,want_added,want_removed",
    [(c[1], c[2], c[3]) for c in _NUMSTAT_CASES],
    ids=[c[0] for c in _NUMSTAT_CASES],
)
def test_parse_numstat(input_value, want_added, want_removed):
    got_added, got_removed = parse_numstat(input_value)
    assert (got_added, got_removed) == (want_added, want_removed), (
        "parseNumstat({!r}) = ({}, {}), want ({}, {})".format(
            input_value, got_added, got_removed, want_added, want_removed
        )
    )
