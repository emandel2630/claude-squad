"""Port of the Go ``session/git`` package (claude-squad/session/git).

Re-exports the public surface of ``util.go``, ``diff.go`` and the
``worktree*.go`` files so the package namespace mirrors the Go package, e.g.::

    from claude_squad.session import git

    if git.is_git_repo(path):
        wt, branch = git.NewGitWorktree(path, "my-session")
        wt.Setup()
        stats = wt.Diff()

``GitWorktree`` is a single class (as in Go) whose methods are composed from the
per-file mixins; free functions live in the module that mirrors their Go file.
"""

from __future__ import annotations

from claude_squad.session.git.diff import (
    DiffStats,
    GitWorktreeDiffMixin,
    parse_numstat,
    parseNumstat,
)
from claude_squad.session.git.util import (
    IsGitRepo,
    check_gh_cli,
    checkGHCLI,
    find_git_repo_root,
    findGitRepoRoot,
    is_git_repo,
    sanitize_branch_name,
    sanitizeBranchName,
)
from claude_squad.session.git.worktree import (
    GitWorktree,
    NewGitWorktree,
    NewGitWorktreeFromBranch,
    NewGitWorktreeFromStorage,
    get_worktree_directory,
    getWorktreeDirectory,
    new_git_worktree,
    new_git_worktree_from_branch,
    new_git_worktree_from_storage,
    resolve_worktree_paths,
    resolveWorktreePaths,
)
from claude_squad.session.git.worktree_branch import GitWorktreeBranchMixin
from claude_squad.session.git.worktree_git import (
    FetchBranches,
    GitWorktreeGitMixin,
    MaxBranchSearchResults,
    SearchBranches,
    fetch_branches,
    search_branches,
)
from claude_squad.session.git.worktree_ops import (
    CleanupWorktrees,
    GitWorktreeOpsMixin,
    cleanup_worktrees,
)

__all__ = [
    # util.go
    "sanitize_branch_name",
    "sanitizeBranchName",
    "check_gh_cli",
    "checkGHCLI",
    "IsGitRepo",
    "is_git_repo",
    "find_git_repo_root",
    "findGitRepoRoot",
    # diff.go
    "DiffStats",
    "parse_numstat",
    "parseNumstat",
    "GitWorktreeDiffMixin",
    # worktree.go
    "GitWorktree",
    "NewGitWorktree",
    "new_git_worktree",
    "NewGitWorktreeFromBranch",
    "new_git_worktree_from_branch",
    "NewGitWorktreeFromStorage",
    "new_git_worktree_from_storage",
    "get_worktree_directory",
    "getWorktreeDirectory",
    "resolve_worktree_paths",
    "resolveWorktreePaths",
    # worktree_git.go
    "MaxBranchSearchResults",
    "FetchBranches",
    "fetch_branches",
    "SearchBranches",
    "search_branches",
    "GitWorktreeGitMixin",
    # worktree_ops.go
    "CleanupWorktrees",
    "cleanup_worktrees",
    "GitWorktreeOpsMixin",
    # worktree_branch.go
    "GitWorktreeBranchMixin",
]
