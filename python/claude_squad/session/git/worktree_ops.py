"""Port of the Go ``session/git`` package's ``worktree_ops.go``.

Holds the worktree lifecycle methods of ``GitWorktree`` (exposed via
:class:`GitWorktreeOpsMixin`): ``Setup`` and its ``setup_from_existing_branch``
/ ``setup_new_worktree`` helpers, ``Cleanup``, ``Remove`` and ``Prune`` — plus
the free function ``CleanupWorktrees``.

Command argv, error strings, HEAD-detection substrings and the
``branch -D ... not found`` skip behavior match the Go source byte-for-byte.
"""

from __future__ import annotations

import os
import shutil
import subprocess

from claude_squad import log

__all__ = [
    "GitWorktreeOpsMixin",
    "CleanupWorktrees",
    "cleanup_worktrees",
]


class GitWorktreeOpsMixin:
    """Worktree lifecycle methods of ``GitWorktree`` (from ``worktree_ops.go``).

    Requires the host class to provide ``repoPath``, ``worktreePath``,
    ``branchName``, ``isExistingBranch``, ``baseCommitSHA`` attributes,
    ``run_git_command(path, *args)``, ``combine_errors(errs)`` and the (lazily
    imported) ``get_worktree_directory()`` helper.
    """

    # --- Setup ------------------------------------------------------------
    def Setup(self) -> None:
        """Create a new worktree for the session.

        Ensures the worktrees directory exists, then either sets up from an
        existing branch (if ``isExistingBranch`` is set, or a local
        ``refs/heads/<branch>`` exists) or creates a brand-new worktree from
        HEAD.
        """
        from claude_squad.session.git.worktree import get_worktree_directory

        # Ensure worktrees directory exists early.
        try:
            worktrees_dir = get_worktree_directory()
        except Exception as err:  # noqa: BLE001
            raise RuntimeError(
                "failed to get worktree directory: {}".format(err)
            ) from err

        os.makedirs(worktrees_dir, mode=0o755, exist_ok=True)

        # If this worktree uses a pre-existing branch, always set up from that
        # branch (it may exist locally or only on the remote).
        if self.isExistingBranch:
            return self.setup_from_existing_branch()

        # Check if branch exists using git CLI (much faster than go-git).
        try:
            self.run_git_command(
                self.repoPath,
                "show-ref",
                "--verify",
                "refs/heads/{}".format(self.branchName),
            )
            branch_exists = True
        except Exception:  # noqa: BLE001
            branch_exists = False

        if branch_exists:
            return self.setup_from_existing_branch()
        return self.setup_new_worktree()

    # --- setupFromExistingBranch ------------------------------------------
    def setup_from_existing_branch(self) -> None:
        """Create a worktree from an existing branch (local or remote)."""
        # Directory already created in Setup(), skip duplicate creation.

        # Clean up any existing worktree first (ignore error if absent).
        try:
            self.run_git_command(
                self.repoPath, "worktree", "remove", "-f", self.worktreePath
            )
        except Exception:  # noqa: BLE001
            pass
        # If the directory is still there (orphaned, not registered with git),
        # drop it so `git worktree add` won't fail.
        shutil.rmtree(self.worktreePath, ignore_errors=True)

        # Check if the local branch exists.
        try:
            self.run_git_command(
                self.repoPath,
                "show-ref",
                "--verify",
                "refs/heads/{}".format(self.branchName),
            )
            local_ok = True
        except Exception:  # noqa: BLE001
            local_ok = False

        if not local_ok:
            # Local branch doesn't exist — check if remote tracking branch does.
            try:
                self.run_git_command(
                    self.repoPath,
                    "show-ref",
                    "--verify",
                    "refs/remotes/origin/{}".format(self.branchName),
                )
                remote_ok = True
            except Exception:  # noqa: BLE001
                remote_ok = False

            if not remote_ok:
                raise RuntimeError(
                    "branch {} not found locally or on remote".format(self.branchName)
                )
            # Create a local tracking branch via worktree add -b.
            try:
                self.run_git_command(
                    self.repoPath,
                    "worktree",
                    "add",
                    "-b",
                    self.branchName,
                    self.worktreePath,
                    "origin/{}".format(self.branchName),
                )
            except Exception as err:  # noqa: BLE001
                raise RuntimeError(
                    "failed to create worktree from remote branch {}: {}".format(
                        self.branchName, err
                    )
                ) from err
            return

        # Create a new worktree from the existing local branch.
        try:
            self.run_git_command(
                self.repoPath, "worktree", "add", self.worktreePath, self.branchName
            )
        except Exception as err:  # noqa: BLE001
            raise RuntimeError(
                "failed to create worktree from branch {}: {}".format(
                    self.branchName, err
                )
            ) from err

    # --- setupNewWorktree -------------------------------------------------
    def setup_new_worktree(self) -> None:
        """Create a new worktree from the current HEAD commit."""
        # Clean up any existing worktree first (ignore error if absent).
        try:
            self.run_git_command(
                self.repoPath, "worktree", "remove", "-f", self.worktreePath
            )
        except Exception:  # noqa: BLE001
            pass
        # If the directory is still there (orphaned), drop it.
        shutil.rmtree(self.worktreePath, ignore_errors=True)

        # Clean up any existing branch (ignore error if it doesn't exist).
        try:
            self.run_git_command(self.repoPath, "branch", "-D", self.branchName)
        except Exception:  # noqa: BLE001
            pass

        try:
            output = self.run_git_command(self.repoPath, "rev-parse", "HEAD")
        except Exception as err:  # noqa: BLE001
            msg = str(err)
            if (
                "fatal: ambiguous argument 'HEAD'" in msg
                or "fatal: not a valid object name" in msg
                or "fatal: HEAD: not a valid object name" in msg
            ):
                raise RuntimeError(
                    "this appears to be a brand new repository: please create an "
                    "initial commit before creating an instance"
                ) from err
            raise RuntimeError(
                "failed to get HEAD commit hash: {}".format(err)
            ) from err

        head_commit = output.strip()
        self.baseCommitSHA = head_commit

        # Create a new worktree from the HEAD commit so we start clean (no
        # uncommitted changes inherited from the previous worktree).
        try:
            self.run_git_command(
                self.repoPath,
                "worktree",
                "add",
                "-b",
                self.branchName,
                self.worktreePath,
                head_commit,
            )
        except Exception as err:  # noqa: BLE001
            raise RuntimeError(
                "failed to create worktree from commit {}: {}".format(head_commit, err)
            ) from err

    # --- Cleanup ----------------------------------------------------------
    def Cleanup(self) -> None:
        """Remove the worktree and (unless pre-existing) its branch, then prune.

        Collects errors and joins them via ``combine_errors`` so multiple
        failures surface together.
        """
        errs = []

        # Check if worktree path exists before attempting removal.
        path_exists = True
        stat_err = None
        try:
            os.stat(self.worktreePath)
        except FileNotFoundError:
            path_exists = False
        except OSError as err:
            path_exists = False
            stat_err = err

        if path_exists:
            try:
                self.run_git_command(
                    self.repoPath, "worktree", "remove", "-f", self.worktreePath
                )
            except Exception as err:  # noqa: BLE001
                errs.append(err)
        elif stat_err is not None:
            # Only append error if it's not a "not exists" error.
            errs.append(
                RuntimeError("failed to check worktree path: {}".format(stat_err))
            )

        # Delete the branch using git CLI, but skip if pre-existing.
        if not self.isExistingBranch:
            try:
                self.run_git_command(self.repoPath, "branch", "-D", self.branchName)
            except Exception as err:  # noqa: BLE001
                # Only record if it's not a "branch not found" error.
                if "not found" not in str(err):
                    errs.append(
                        RuntimeError(
                            "failed to remove branch {}: {}".format(
                                self.branchName, err
                            )
                        )
                    )

        # Prune the worktree to clean up any remaining references.
        try:
            self.Prune()
        except Exception as err:  # noqa: BLE001
            errs.append(err)

        if len(errs) > 0:
            raise self.combine_errors(errs)

    # --- Remove -----------------------------------------------------------
    def Remove(self) -> None:
        """Remove the worktree but keep the branch."""
        try:
            self.run_git_command(
                self.repoPath, "worktree", "remove", "-f", self.worktreePath
            )
        except Exception as err:  # noqa: BLE001
            raise RuntimeError("failed to remove worktree: {}".format(err)) from err

    # --- Prune ------------------------------------------------------------
    def Prune(self) -> None:
        """Remove all working-tree administrative files via ``worktree prune``."""
        try:
            self.run_git_command(self.repoPath, "worktree", "prune")
        except Exception as err:  # noqa: BLE001
            raise RuntimeError("failed to prune worktrees: {}".format(err)) from err

    # snake_case aliases
    setup = Setup
    cleanup = Cleanup
    remove = Remove
    prune = Prune


# ---------------------------------------------------------------------------
# CleanupWorktrees (free function)
# ---------------------------------------------------------------------------
def cleanup_worktrees() -> None:
    """Remove all worktrees and their associated branches.

    Reads the worktrees directory, maps registered worktrees to their branch
    names via ``git worktree list --porcelain`` (bare git, process CWD), deletes
    each directory's branch and the directory itself, then ``git worktree
    prune``. Branch-delete failures are logged but do not abort.
    """
    from claude_squad.session.git.worktree import get_worktree_directory

    try:
        worktrees_dir = get_worktree_directory()
    except Exception as err:  # noqa: BLE001
        raise RuntimeError(
            "failed to get worktree directory: {}".format(err)
        ) from err

    try:
        entries = list(os.scandir(worktrees_dir))
    except OSError as err:
        raise RuntimeError(
            "failed to read worktree directory: {}".format(err)
        ) from err

    # Get a list of all branches associated with worktrees (bare git).
    cmd = subprocess.run(
        ["git", "worktree", "list", "--porcelain"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if cmd.returncode != 0:
        raise RuntimeError(
            "failed to list worktrees: {}".format(_exit_error(cmd.returncode))
        )
    output = cmd.stdout.decode("utf-8", "replace")

    # Parse the output to extract branch names.
    worktree_branches = {}
    current_worktree = ""
    for line in output.split("\n"):
        if line.startswith("worktree "):
            current_worktree = _trim_prefix(line, "worktree ")
        elif line.startswith("branch "):
            branch_path = _trim_prefix(line, "branch ")
            # Extract branch name from refs/heads/branch-name.
            branch_name = _trim_prefix(branch_path, "refs/heads/")
            if current_worktree != "":
                worktree_branches[current_worktree] = branch_name

    for entry in entries:
        if entry.is_dir():
            worktree_path = os.path.join(worktrees_dir, entry.name)

            # Delete the branch associated with this worktree if found.
            for path, branch in worktree_branches.items():
                if entry.name in path:
                    delete_cmd = subprocess.run(
                        ["git", "branch", "-D", branch],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                    if delete_cmd.returncode != 0:
                        # Log the error but continue with other worktrees.
                        if log.ErrorLog is not None:
                            log.ErrorLog.Printf(
                                "failed to delete branch %s: %v",
                                branch,
                                _exit_error(delete_cmd.returncode),
                            )
                    break

            # Remove the worktree directory.
            shutil.rmtree(worktree_path, ignore_errors=True)

    # You have to prune the cleaned up worktrees.
    cmd = subprocess.run(
        ["git", "worktree", "prune"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if cmd.returncode != 0:
        raise RuntimeError(
            "failed to prune worktrees: {}".format(_exit_error(cmd.returncode))
        )


def _trim_prefix(s: str, prefix: str) -> str:
    if s.startswith(prefix):
        return s[len(prefix):]
    return s


def _exit_error(returncode: int) -> str:
    if returncode is None:
        return "exit status 0"
    if returncode < 0:
        return "signal: {}".format(-returncode)
    return "exit status {}".format(returncode)


# Go-name alias.
CleanupWorktrees = cleanup_worktrees
