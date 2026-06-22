"""Port of the Go ``session/git`` package's ``worktree_git.go``.

Holds the git-and-gh-driven methods of ``GitWorktree`` (exposed via
:class:`GitWorktreeGitMixin`), plus the free functions ``FetchBranches`` /
``SearchBranches`` and the constant ``MaxBranchSearchResults``.

Command argv and error strings are byte-for-byte identical to the Go source.
Notably, the push fallback runs a **bare** ``git push -u origin <branch>`` with
``cwd`` set to the worktree path (no ``-C``), exactly as Go does.
"""

from __future__ import annotations

import os
import subprocess

from claude_squad import log
from claude_squad.session.git.util import check_gh_cli

__all__ = [
    "MaxBranchSearchResults",
    "FetchBranches",
    "fetch_branches",
    "SearchBranches",
    "search_branches",
    "GitWorktreeGitMixin",
]

# MaxBranchSearchResults is the maximum number of branches returned by
# SearchBranches.
MaxBranchSearchResults: int = 50


def fetch_branches(repo_path: str) -> None:
    """Fetch and prune remote-tracking branches (best-effort).

    Runs ``git -C <repoPath> fetch --prune`` and ignores any failure so the
    caller never breaks when offline (Go: ``_ = cmd.Run()``).
    """
    subprocess.run(
        ["git", "-C", repo_path, "fetch", "--prune"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def search_branches(repo_path: str, filter: str):
    """Search for branches whose name contains ``filter`` (case-insensitive),
    ordered most-recently-updated first; at most ``MaxBranchSearchResults``.

    If ``filter`` is empty, returns all branches up to the limit. Strips the
    ``origin/`` prefix before de-duplicating and keeps the first occurrence.
    Lines containing ``HEAD`` are skipped.

    Raises ``RuntimeError("failed to list branches: <output> (<err>)")`` on a
    git failure (matches Go's combined-output error format).
    """
    cmd = subprocess.run(
        [
            "git",
            "-C",
            repo_path,
            "branch",
            "-a",
            "--sort=-committerdate",
            "--format=%(refname:short)",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,  # CombinedOutput()
    )
    output = cmd.stdout
    if cmd.returncode != 0:
        raise RuntimeError(
            "failed to list branches: {} ({})".format(
                _decode(output), _exit_error(cmd.returncode)
            )
        )

    seen = {}
    branches = []
    lower = filter.lower()
    for line in _decode(output).strip().split("\n"):
        line = line.strip()
        if line == "" or "HEAD" in line:
            continue
        name = _trim_prefix(line, "origin/")
        if seen.get(name):
            continue
        seen[name] = True
        if filter != "" and lower not in name.lower():
            continue
        branches.append(name)
        if len(branches) >= MaxBranchSearchResults:
            break
    return branches


class GitWorktreeGitMixin:
    """Git/gh-driven methods of ``GitWorktree`` (from Go's ``worktree_git.go``).

    Requires the host class to provide ``repoPath``, ``worktreePath`` and
    ``branchName`` attributes.
    """

    # --- runGitCommand ----------------------------------------------------
    def run_git_command(self, path: str, *args: str) -> str:
        """Execute ``git -C <path> <args...>`` and return combined output.

        On a non-zero exit raises ``RuntimeError`` with Go's exact format
        ``git command failed: <output> (<err>)``.
        """
        base_args = ["-C", path]
        cmd = subprocess.run(
            ["git", *base_args, *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,  # CombinedOutput()
        )
        output = cmd.stdout
        if cmd.returncode != 0:
            raise RuntimeError(
                "git command failed: {} ({})".format(
                    _decode(output), _exit_error(cmd.returncode)
                )
            )
        return _decode(output)

    # --- PushChanges ------------------------------------------------------
    def PushChanges(self, commit_message: str, open: bool) -> None:
        """Commit and push changes in the worktree to the remote branch.

        Steps: verify gh is available, commit dirty changes, ensure the branch
        exists on the remote (``gh repo sync --source`` then fall back to a bare
        ``git push -u origin <branch>``), then ``gh repo sync`` to sync. If
        ``open`` is set, open the branch URL (failures there are logged only).
        """
        check_gh_cli()

        # Check if there are any changes to commit.
        try:
            is_dirty = self.IsDirty()
        except Exception as err:  # noqa: BLE001
            raise RuntimeError("failed to check for changes: {}".format(err)) from err

        if is_dirty:
            # Stage all changes.
            try:
                self.run_git_command(self.worktreePath, "add", ".")
            except Exception as err:  # noqa: BLE001
                if log.ErrorLog is not None:
                    log.ErrorLog.Print(err)
                raise RuntimeError("failed to stage changes: {}".format(err)) from err

            # Create commit.
            try:
                self.run_git_command(
                    self.worktreePath,
                    "commit",
                    "-m",
                    commit_message,
                    "--no-verify",
                )
            except Exception as err:  # noqa: BLE001
                if log.ErrorLog is not None:
                    log.ErrorLog.Print(err)
                raise RuntimeError("failed to commit changes: {}".format(err)) from err

        # First push the branch to remote to ensure it exists.
        push_cmd = subprocess.run(
            ["gh", "repo", "sync", "--source", "-b", self.branchName],
            cwd=self.worktreePath,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if push_cmd.returncode != 0:
            # If sync fails, try creating the branch on remote first.
            # NOTE: bare `git push` (no -C); cwd is the worktree path.
            git_push_cmd = subprocess.run(
                ["git", "push", "-u", "origin", self.branchName],
                cwd=self.worktreePath,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,  # CombinedOutput()
            )
            if git_push_cmd.returncode != 0:
                push_err = _exit_error(git_push_cmd.returncode)
                if log.ErrorLog is not None:
                    log.ErrorLog.Print(push_err)
                raise RuntimeError(
                    "failed to push branch: {} ({})".format(
                        _decode(git_push_cmd.stdout), push_err
                    )
                )

        # Now sync with remote.
        sync_cmd = subprocess.run(
            ["gh", "repo", "sync", "-b", self.branchName],
            cwd=self.worktreePath,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,  # CombinedOutput()
        )
        if sync_cmd.returncode != 0:
            err = _exit_error(sync_cmd.returncode)
            if log.ErrorLog is not None:
                log.ErrorLog.Print(err)
            raise RuntimeError(
                "failed to sync changes: {} ({})".format(_decode(sync_cmd.stdout), err)
            )

        # Open the branch in the browser.
        if open:
            try:
                self.OpenBranchURL()
            except Exception as err:  # noqa: BLE001
                # Just log the error but don't fail the push operation.
                if log.ErrorLog is not None:
                    log.ErrorLog.Printf("failed to open branch URL: %v", err)

    # --- CommitChanges ----------------------------------------------------
    def CommitChanges(self, commit_message: str) -> None:
        """Commit changes locally without pushing to remote."""
        # Check if there are any changes to commit.
        try:
            is_dirty = self.IsDirty()
        except Exception as err:  # noqa: BLE001
            raise RuntimeError("failed to check for changes: {}".format(err)) from err

        if is_dirty:
            # Stage all changes.
            try:
                self.run_git_command(self.worktreePath, "add", ".")
            except Exception as err:  # noqa: BLE001
                if log.ErrorLog is not None:
                    log.ErrorLog.Print(err)
                raise RuntimeError("failed to stage changes: {}".format(err)) from err

            # Create commit (local only).
            try:
                self.run_git_command(
                    self.worktreePath,
                    "commit",
                    "-m",
                    commit_message,
                    "--no-verify",
                )
            except Exception as err:  # noqa: BLE001
                if log.ErrorLog is not None:
                    log.ErrorLog.Print(err)
                raise RuntimeError("failed to commit changes: {}".format(err)) from err

    # --- IsDirty ----------------------------------------------------------
    def IsDirty(self) -> bool:
        """Return whether the worktree has uncommitted changes.

        Dirty iff ``git -C <wt> status --porcelain`` produces non-empty output.
        """
        try:
            output = self.run_git_command(self.worktreePath, "status", "--porcelain")
        except Exception as err:  # noqa: BLE001
            raise RuntimeError(
                "failed to check worktree status: {}".format(err)
            ) from err
        return len(output) > 0

    # --- IsValidWorktree --------------------------------------------------
    def IsValidWorktree(self) -> bool:
        """Return whether the worktree path exists and contains a ``.git`` entry.

        Returns ``False`` if the worktree is orphaned (path or ``.git``
        missing). Raises ``RuntimeError`` for other stat errors with Go's exact
        messages (``failed to stat worktree path``/``... .git``).
        """
        try:
            os.stat(self.worktreePath)
        except FileNotFoundError:
            return False
        except OSError as err:
            raise RuntimeError("failed to stat worktree path: {}".format(err)) from err

        try:
            os.stat(os.path.join(self.worktreePath, ".git"))
        except FileNotFoundError:
            return False
        except OSError as err:
            raise RuntimeError("failed to stat worktree .git: {}".format(err)) from err

        return True

    # --- IsBranchCheckedOut -----------------------------------------------
    def IsBranchCheckedOut(self) -> bool:
        """Return whether this instance's branch is currently checked out.

        Compares ``git -C <repo> branch --show-current`` (trimmed) to the
        worktree's branch name.
        """
        try:
            output = self.run_git_command(self.repoPath, "branch", "--show-current")
        except Exception as err:  # noqa: BLE001
            raise RuntimeError("failed to get current branch: {}".format(err)) from err
        return output.strip() == self.branchName

    # --- OpenBranchURL ----------------------------------------------------
    def OpenBranchURL(self) -> None:
        """Open the branch URL in the default browser via ``gh browse``.

        Verifies gh is available, then runs ``gh browse --branch <branch>`` with
        ``cwd`` set to the worktree. Raises ``RuntimeError("failed to open
        branch URL: <err>")`` on failure.
        """
        # Check if GitHub CLI is available.
        check_gh_cli()

        cmd = subprocess.run(
            ["gh", "browse", "--branch", self.branchName],
            cwd=self.worktreePath,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if cmd.returncode != 0:
            raise RuntimeError(
                "failed to open branch URL: {}".format(_exit_error(cmd.returncode))
            )

    # snake_case aliases
    push_changes = PushChanges
    commit_changes = CommitChanges
    is_dirty = IsDirty
    is_valid_worktree = IsValidWorktree
    is_branch_checked_out = IsBranchCheckedOut
    open_branch_url = OpenBranchURL


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _decode(b: bytes) -> str:
    """Decode subprocess output bytes the way Go's ``string([]byte)`` would."""
    if b is None:
        return ""
    return b.decode("utf-8", "replace")


def _exit_error(returncode: int) -> str:
    """Render a process exit failure the way Go's ``*exec.ExitError`` does.

    Go's ``%w`` of a non-zero exit prints ``exit status N``; a process killed by
    signal N prints ``signal: <name>``. We approximate the common case.
    """
    if returncode is None:
        return "exit status 0"
    if returncode < 0:
        return "signal: {}".format(-returncode)
    return "exit status {}".format(returncode)


def _trim_prefix(s: str, prefix: str) -> str:
    """Mirror Go's ``strings.TrimPrefix``."""
    if s.startswith(prefix):
        return s[len(prefix):]
    return s


# Go-name aliases.
FetchBranches = fetch_branches
SearchBranches = search_branches
