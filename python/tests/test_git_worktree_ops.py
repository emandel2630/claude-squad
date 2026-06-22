"""Faithful port of Go's ``session/git/worktree_ops_test.go``.

Ports ``TestSetupFromExistingBranch_RemovesOrphanedDirectory`` (and the
``mustRunGit`` helper) verbatim: it inits a real git repo, plants an orphaned
worktree directory under ``$HOME/.claude-squad/worktrees``, and asserts that
``Setup()`` clears the orphan and recreates a valid worktree on the existing
branch.

Requires a real ``git`` binary on PATH (same as the Go test).
"""

from __future__ import annotations

import os
import shutil
import subprocess

import pytest

from claude_squad.session.git import GitWorktree


def _git_available() -> bool:
    return shutil.which("git") is not None


pytestmark = pytest.mark.skipif(not _git_available(), reason="git not available")


def must_run_git(dir: str, *args: str) -> str:
    """Mirror Go's ``mustRunGit``: run git (optionally with ``-C <dir>``) and
    return its combined output, failing the test on a non-zero exit.
    """
    cmd_args = list(args)
    if dir != "":
        cmd_args = ["-C", dir, *args]

    cmd = subprocess.run(
        ["git", *cmd_args],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    output = cmd.stdout.decode("utf-8", "replace")
    if cmd.returncode != 0:
        pytest.fail("git {} failed: exit {}\n{}".format(list(args), cmd.returncode, output))
    return output


def test_setup_from_existing_branch_removes_orphaned_directory(tmp_path, monkeypatch):
    # t.TempDir() for HOME + os.Setenv("HOME", tempHome).
    temp_home = tmp_path / "home"
    temp_home.mkdir()
    monkeypatch.setenv("HOME", str(temp_home))

    # repoPath := filepath.Join(t.TempDir(), "repo")
    repo_path = str(tmp_path / "repo")
    must_run_git("", "init", repo_path)
    must_run_git(repo_path, "config", "user.name", "Test User")
    must_run_git(repo_path, "config", "user.email", "test@example.com")

    readme_path = os.path.join(repo_path, "README.md")
    with open(readme_path, "w", encoding="utf-8") as f:
        f.write("hello\n")

    must_run_git(repo_path, "add", "README.md")
    must_run_git(repo_path, "commit", "-m", "initial")
    must_run_git(repo_path, "branch", "feature/test")

    worktree_path = os.path.join(
        str(temp_home), ".claude-squad", "worktrees", "feature-test"
    )
    os.makedirs(worktree_path, mode=0o755, exist_ok=True)

    junk_path = os.path.join(worktree_path, "orphan.txt")
    with open(junk_path, "w", encoding="utf-8") as f:
        f.write("orphaned\n")

    g = GitWorktree(
        repoPath=repo_path,
        worktreePath=worktree_path,
        branchName="feature/test",
        isExistingBranch=True,
    )

    # Setup() must succeed (raises on error in the Python port).
    g.Setup()

    # The orphan marker must be gone.
    assert not os.path.exists(junk_path), "orphan marker still exists after Setup"

    # IsValidWorktree() must report True.
    assert g.IsValidWorktree() is True, "expected Setup() to recreate a valid worktree"

    current_branch = must_run_git(worktree_path, "branch", "--show-current")
    assert current_branch == "feature/test\n", "current branch = {!r}, want {!r}".format(
        current_branch, "feature/test\n"
    )
