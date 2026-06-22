"""Faithful port of Go's ``session/git/util_test.go``.

Same cases and same expected literals as ``TestSanitizeBranchName``, verified
against the Go oracle.
"""

from __future__ import annotations

import pytest

from claude_squad.session.git import sanitize_branch_name


# Mirrors the Go table-driven test: (name, input, expected).
_SANITIZE_CASES = [
    ("simple lowercase string", "feature", "feature"),
    ("string with spaces", "new feature branch", "new-feature-branch"),
    ("mixed case string", "FeAtUrE BrAnCh", "feature-branch"),
    ("string with special characters", "feature!@#$%^&*()", "feature"),
    (
        "string with allowed special characters",
        "feature/sub_branch.v1",
        "feature/sub_branch.v1",
    ),
    ("string with multiple dashes", "feature---branch", "feature-branch"),
    ("string with leading and trailing dashes", "-feature-branch-", "feature-branch"),
    ("string with leading and trailing slashes", "/feature/branch/", "feature/branch"),
    ("empty string", "", ""),
    (
        "complex mixed case with special chars",
        "USER/Feature Branch!@#$%^&*()/v1.0",
        "user/feature-branch/v1.0",
    ),
]


@pytest.mark.parametrize(
    "input_value,expected",
    [(c[1], c[2]) for c in _SANITIZE_CASES],
    ids=[c[0] for c in _SANITIZE_CASES],
)
def test_sanitize_branch_name(input_value, expected):
    got = sanitize_branch_name(input_value)
    assert got == expected, "sanitizeBranchName({!r}) = {!r}, want {!r}".format(
        input_value, got, expected
    )
