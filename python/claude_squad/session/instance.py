"""Port of the Go ``session/instance.go``.

Defines the :class:`Instance` type: a running or paused Claude Code session that
manages a tmux session, a git worktree, and associated metadata. Supports the
lifecycle operations start / pause / resume / kill, git diff statistics, and
tmux interaction (send prompt / keys, capture pane content, resize).

Error-convention bridge:
  * The git worktree port (``session.git``) *raises* on failure (and getters /
    predicates return values).
  * The tmux port (``session.tmux``) returns ``Optional[Exception]`` Go-style.
This module converts both into Python idioms, raising ``RuntimeError`` with the
same wrapped messages the Go source produces.

The serialization dataclasses (``InstanceData`` / ``GitWorktreeData`` /
``DiffStatsData``) and the ``Status`` enum live in :mod:`.storage`; this module
imports them from there to avoid a circular import.
"""

from __future__ import annotations

import datetime as _datetime
import os
import time
from typing import List, Optional, Tuple

import pyperclip

from claude_squad import log
from claude_squad.session import git
from claude_squad.session import tmux
from claude_squad.session.storage import (
    DiffStatsData,
    GitWorktreeData,
    InstanceData,
    Loading,
    Paused,
    Ready,
    Running,
    Status,
)

__all__ = [
    "Status",
    "Running",
    "Ready",
    "Loading",
    "Paused",
    "Instance",
    "InstanceOptions",
    "NewInstance",
    "new_instance",
    "FromInstanceData",
    "from_instance_data",
]


def _err_text(err: BaseException) -> str:
    """Render an exception like Go's ``err.Error()`` (its message only)."""
    return str(err)


class InstanceOptions:
    """Options for creating a new instance (Go ``InstanceOptions``).

    ``Branch`` is an existing branch name to start the session on; empty means a
    new branch from HEAD. ``AutoYes`` is currently ignored (the instance is
    created with ``AutoYes=False``), matching the Go source.
    """

    def __init__(
        self,
        title: str = "",
        path: str = "",
        program: str = "",
        auto_yes: bool = False,
        branch: str = "",
    ) -> None:
        self.title = title
        self.path = path
        self.program = program
        self.auto_yes = auto_yes
        self.branch = branch


class Instance:
    """A running (or paused) instance of Claude Code (Go ``Instance``).

    Exported fields mirror the Go struct; unexported state (``_started``,
    ``_tmux_session``, ``_git_worktree``, ``_diff_stats``, ``_selected_branch``)
    is initialized during :meth:`Start` / :func:`FromInstanceData`.
    """

    def __init__(self) -> None:
        # Exported fields.
        self.Title: str = ""
        self.Path: str = ""
        self.Branch: str = ""
        self.Status: Status = Status.Running
        self.Program: str = ""
        self.Height: int = 0
        self.Width: int = 0
        self.CreatedAt: _datetime.datetime = None  # type: ignore[assignment]
        self.UpdatedAt: _datetime.datetime = None  # type: ignore[assignment]
        self.AutoYes: bool = False
        self.Prompt: str = ""

        # Unexported fields.
        self._diff_stats: Optional[git.DiffStats] = None
        self._selected_branch: str = ""
        self._started: bool = False
        self._tmux_session: Optional[tmux.TmuxSession] = None
        self._git_worktree: Optional[git.GitWorktree] = None

    # --- Serialization ------------------------------------------------------
    def ToInstanceData(self) -> InstanceData:
        """Convert to the serializable :class:`InstanceData` (Go ``ToInstanceData``).

        ``updated_at`` is set to *now* (overriding the stored value). The
        ``worktree`` block is filled from the git worktree only if one is
        initialized; ``diff_stats`` only if diff stats exist. Otherwise each is
        left as a zero-value object (always present in JSON).
        """
        data = InstanceData(
            title=self.Title,
            path=self.Path,
            branch=self.Branch,
            status=self.Status,
            height=self.Height,
            width=self.Width,
            created_at=self.CreatedAt,
            updated_at=_datetime.datetime.now(_datetime.timezone.utc).astimezone(),
            program=self.Program,
            auto_yes=self.AutoYes,
        )

        if self._git_worktree is not None:
            data.worktree = GitWorktreeData(
                repo_path=self._git_worktree.GetRepoPath(),
                worktree_path=self._git_worktree.GetWorktreePath(),
                session_name=self.Title,
                branch_name=self._git_worktree.GetBranchName(),
                base_commit_sha=self._git_worktree.GetBaseCommitSHA(),
                is_existing_branch=self._git_worktree.IsExistingBranch(),
            )

        if self._diff_stats is not None:
            data.diff_stats = DiffStatsData(
                added=self._diff_stats.Added,
                removed=self._diff_stats.Removed,
                content=self._diff_stats.Content,
            )

        return data

    # --- Lifecycle ----------------------------------------------------------
    def RepoName(self) -> str:
        """Return the repository name (Go ``RepoName``).

        Raises if the instance has not been started.
        """
        if not self._started:
            raise RuntimeError(
                "cannot get repo name for instance that has not been started"
            )
        return self._git_worktree.GetRepoName()

    def SetStatus(self, status: Status) -> None:
        """Set the instance status (Go ``SetStatus``)."""
        self.Status = status

    def SetSelectedBranch(self, branch: str) -> None:
        """Set the existing branch to use at :meth:`Start` (Go ``SetSelectedBranch``)."""
        self._selected_branch = branch

    def Start(self, first_time_setup: bool) -> None:
        """Initialize the git worktree and tmux session (Go ``Start``).

        ``first_time_setup=True`` creates a fresh worktree (from the selected
        branch, or a new branch off HEAD) and starts a new tmux session.
        ``False`` restores an existing session. On success ``_started`` is set
        and the status becomes ``Running``. On failure all resources are cleaned
        up (via :meth:`Kill`) and a ``RuntimeError`` is raised; cleanup errors
        are chained as ``"<orig> (cleanup error: <cleanup>)"``.
        """
        if self.Title == "":
            raise RuntimeError("instance title cannot be empty")

        if self._tmux_session is not None:
            # Use existing tmux session (useful for testing).
            tmux_session = self._tmux_session
        else:
            tmux_session = tmux.NewTmuxSession(self.Title, self.Program)
        self._tmux_session = tmux_session

        if first_time_setup:
            if self._selected_branch != "":
                try:
                    git_worktree = git.NewGitWorktreeFromBranch(
                        self.Path, self._selected_branch, self.Title
                    )
                except Exception as err:  # noqa: BLE001
                    raise RuntimeError(
                        "failed to create git worktree from branch: {}".format(err)
                    ) from err
                self._git_worktree = git_worktree
                self.Branch = self._selected_branch
            else:
                try:
                    git_worktree, branch_name = git.NewGitWorktree(
                        self.Path, self.Title
                    )
                except Exception as err:  # noqa: BLE001
                    raise RuntimeError(
                        "failed to create git worktree: {}".format(err)
                    ) from err
                self._git_worktree = git_worktree
                self.Branch = branch_name

        # Mirror Go's deferred error handler: run cleanup on failure, set
        # _started only on complete success.
        setup_err: Optional[BaseException] = None
        try:
            if not first_time_setup:
                err = tmux_session.restore()
                if err is not None:
                    setup_err = RuntimeError(
                        "failed to restore existing session: {}".format(
                            _err_text(err)
                        )
                    )
                    raise setup_err
            else:
                # Setup git worktree first.
                try:
                    self._git_worktree.Setup()
                except Exception as err:  # noqa: BLE001
                    setup_err = RuntimeError(
                        "failed to setup git worktree: {}".format(_err_text(err))
                    )
                    raise setup_err from err

                # Create new tmux session.
                start_err = self._tmux_session.start(
                    self._git_worktree.GetWorktreePath()
                )
                if start_err is not None:
                    # Cleanup git worktree if tmux session creation fails.
                    try:
                        self._git_worktree.Cleanup()
                    except Exception as cleanup_err:  # noqa: BLE001
                        start_err = Exception(
                            "{} (cleanup error: {})".format(
                                _err_text(start_err), _err_text(cleanup_err)
                            )
                        )
                    setup_err = RuntimeError(
                        "failed to start new session: {}".format(
                            _err_text(start_err)
                        )
                    )
                    raise setup_err

            self.SetStatus(Status.Running)
        except BaseException as raised:  # noqa: BLE001
            if setup_err is None:
                setup_err = raised
            try:
                self.Kill()
            except Exception as cleanup_err:  # noqa: BLE001
                setup_err = RuntimeError(
                    "{} (cleanup error: {})".format(
                        _err_text(setup_err), _err_text(cleanup_err)
                    )
                )
            raise setup_err
        else:
            self._started = True

    def Kill(self) -> None:
        """Terminate the instance and clean up all resources (Go ``Kill``).

        Both the tmux session and git worktree are cleaned up even if one fails;
        errors are combined via :meth:`_combine_errors` and raised. A no-op if
        the instance was never started.
        """
        if not self._started:
            return

        errs: List[BaseException] = []

        # Clean up tmux session first (it is using the git worktree).
        if self._tmux_session is not None:
            err = self._tmux_session.close()
            if err is not None:
                errs.append(
                    RuntimeError(
                        "failed to close tmux session: {}".format(_err_text(err))
                    )
                )

        # Then clean up the git worktree.
        if self._git_worktree is not None:
            try:
                self._git_worktree.Cleanup()
            except Exception as err:  # noqa: BLE001
                errs.append(
                    RuntimeError(
                        "failed to cleanup git worktree: {}".format(_err_text(err))
                    )
                )

        combined = self._combine_errors(errs)
        if combined is not None:
            raise combined

    def _combine_errors(self, errs: List[BaseException]) -> Optional[BaseException]:
        """Combine multiple errors into one (Go ``combineErrors``).

        Returns None for an empty list, the single error for one, and a
        ``RuntimeError`` with the header ``"multiple cleanup errors occurred:"``
        followed by ``"\\n  - <err>"`` per error otherwise.
        """
        if len(errs) == 0:
            return None
        if len(errs) == 1:
            return errs[0]

        err_msg = "multiple cleanup errors occurred:"
        for err in errs:
            err_msg += "\n  - " + _err_text(err)
        return RuntimeError(err_msg)

    def Preview(self) -> str:
        """Return the current tmux pane content (Go ``Preview``).

        Returns an empty string if the instance is not started or is paused.
        """
        if not self._started or self.Status == Status.Paused:
            return ""
        content, err = self._tmux_session.capture_pane_content()
        if err is not None:
            raise RuntimeError(_err_text(err))
        return content

    def HasUpdated(self) -> Tuple[bool, bool]:
        """Return ``(updated, has_prompt)`` for the session (Go ``HasUpdated``).

        Returns ``(False, False)`` if not started.
        """
        if not self._started:
            return False, False
        return self._tmux_session.has_updated()

    def CheckAndHandleTrustPrompt(self) -> bool:
        """Dismiss the trust prompt for supported programs (Go ``CheckAndHandleTrustPrompt``).

        Returns False if not started, the tmux session is missing, or the
        program is not claude/aider/gemini (matched by suffix).
        """
        if not self._started or self._tmux_session is None:
            return False
        program = self.Program
        if (
            not program.endswith(tmux.ProgramClaude)
            and not program.endswith(tmux.ProgramAider)
            and not program.endswith(tmux.ProgramGemini)
        ):
            return False
        return self._tmux_session.check_and_handle_trust_prompt()

    def TapEnter(self) -> None:
        """Send Enter to the session if AutoYes is enabled (Go ``TapEnter``).

        Fire-and-forget: errors are logged, not raised.
        """
        if not self._started or not self.AutoYes:
            return
        err = self._tmux_session.tap_enter()
        if err is not None and log.ErrorLog is not None:
            log.ErrorLog.Printf("error tapping enter: %v", err)

    def Attach(self):
        """Attach to the live session (Go ``Attach``).

        Returns the detach channel/event from the tmux session. Raises if the
        instance has not been started.
        """
        if not self._started:
            raise RuntimeError("cannot attach instance that has not been started")
        ch, err = self._tmux_session.attach()
        if err is not None:
            raise RuntimeError(_err_text(err))
        return ch

    def SetPreviewSize(self, width: int, height: int) -> None:
        """Resize the detached pane (Go ``SetPreviewSize``).

        Raises if the instance is not started or is paused.
        """
        if not self._started or self.Status == Status.Paused:
            raise RuntimeError(
                "cannot set preview size for instance that has not been started or "
                "is paused"
            )
        err = self._tmux_session.set_detached_size(width, height)
        if err is not None:
            raise RuntimeError(_err_text(err))

    def GetGitWorktree(self) -> git.GitWorktree:
        """Return the git worktree (Go ``GetGitWorktree``).

        Raises if the instance has not been started.
        """
        if not self._started:
            raise RuntimeError(
                "cannot get git worktree for instance that has not been started"
            )
        return self._git_worktree

    def GetWorktreePath(self) -> str:
        """Return the worktree path, or "" if unavailable (Go ``GetWorktreePath``)."""
        if self._git_worktree is None:
            return ""
        return self._git_worktree.GetWorktreePath()

    def Started(self) -> bool:
        """Return whether :meth:`Start` has completed (Go ``Started``)."""
        return self._started

    def SetTitle(self, title: str) -> None:
        """Set the title (Go ``SetTitle``).

        Raises if the instance has already started (the title backs the tmux
        session name and cannot change afterward).
        """
        if self._started:
            raise RuntimeError("cannot change title of a started instance")
        self.Title = title

    def Paused(self) -> bool:
        """Return whether the status is ``Paused`` (Go ``Paused``)."""
        return self.Status == Status.Paused

    def TmuxAlive(self) -> bool:
        """Return whether the tmux session exists (Go ``TmuxAlive``)."""
        return self._tmux_session.does_session_exist()

    def Pause(self) -> None:
        """Stop the tmux session and remove the worktree, keeping the branch.

        Mirrors Go ``Pause`` exactly, including the orphaned-worktree fast path,
        the dirty-changes commit (message uses RFC822 time), early returns on
        commit/remove/prune failure, and copying the branch name to the
        clipboard before returning.
        """
        if not self._started:
            raise RuntimeError("cannot pause instance that has not been started")
        if self.Status == Status.Paused:
            raise RuntimeError("instance is already paused")

        errs: List[BaseException] = []

        # Orphaned-worktree handling: if the path or .git is missing, git can't
        # operate on it. Skip dirty check + Remove, prune metadata, then pause.
        valid = None
        try:
            valid = self._git_worktree.IsValidWorktree()
        except Exception as err:  # noqa: BLE001
            errs.append(RuntimeError("failed to validate worktree: {}".format(err)))
            if log.ErrorLog is not None:
                log.ErrorLog.Print(err)

        if valid is False:
            if log.WarningLog is not None:
                log.WarningLog.Printf(
                    "worktree at %s is orphaned; skipping dirty check and remove",
                    self._git_worktree.GetWorktreePath(),
                )
            derr = self._tmux_session.detach_safely()
            if derr is not None:
                errs.append(
                    RuntimeError(
                        "failed to detach tmux session: {}".format(_err_text(derr))
                    )
                )
                if log.ErrorLog is not None:
                    log.ErrorLog.Print(derr)
            # Drop any leftover directory so a future Resume's `git worktree
            # add` won't conflict.
            try:
                _remove_all(self._git_worktree.GetWorktreePath())
            except Exception as err:  # noqa: BLE001
                errs.append(
                    RuntimeError(
                        "failed to remove orphaned worktree directory: {}".format(err)
                    )
                )
                if log.ErrorLog is not None:
                    log.ErrorLog.Print(err)
            try:
                self._git_worktree.Prune()
            except Exception as err:  # noqa: BLE001
                errs.append(
                    RuntimeError("failed to prune git worktrees: {}".format(err))
                )
                if log.ErrorLog is not None:
                    log.ErrorLog.Print(err)
            self.SetStatus(Status.Paused)
            _clipboard_write(self._git_worktree.GetBranchName())
            combined = self._combine_errors(errs)
            if combined is not None:
                raise combined
            return

        # Check if there are any changes to commit.
        dirty = None
        try:
            dirty = self._git_worktree.IsDirty()
        except Exception as err:  # noqa: BLE001
            errs.append(
                RuntimeError("failed to check if worktree is dirty: {}".format(err))
            )
            if log.ErrorLog is not None:
                log.ErrorLog.Print(err)

        if dirty:
            # Commit changes locally (without pushing to GitHub).
            commit_msg = "[claudesquad] update from '{}' on {} (paused)".format(
                self.Title, _format_rfc822(_datetime.datetime.now().astimezone())
            )
            try:
                self._git_worktree.CommitChanges(commit_msg)
            except Exception as err:  # noqa: BLE001
                errs.append(RuntimeError("failed to commit changes: {}".format(err)))
                if log.ErrorLog is not None:
                    log.ErrorLog.Print(err)
                # Return early if we can't commit to avoid corrupted state.
                combined = self._combine_errors(errs)
                if combined is not None:
                    raise combined
                return

        # Detach from tmux instead of closing to preserve session output.
        derr = self._tmux_session.detach_safely()
        if derr is not None:
            errs.append(
                RuntimeError(
                    "failed to detach tmux session: {}".format(_err_text(derr))
                )
            )
            if log.ErrorLog is not None:
                log.ErrorLog.Print(derr)
            # Continue with pause process even if detach fails.

        # Check if worktree exists before trying to remove it.
        path_exists = True
        try:
            os.stat(self._git_worktree.GetWorktreePath())
        except OSError:
            path_exists = False
        if path_exists:
            # Remove worktree but keep branch.
            try:
                self._git_worktree.Remove()
            except Exception as err:  # noqa: BLE001
                errs.append(
                    RuntimeError("failed to remove git worktree: {}".format(err))
                )
                if log.ErrorLog is not None:
                    log.ErrorLog.Print(err)
                combined = self._combine_errors(errs)
                if combined is not None:
                    raise combined
                return

            # Only prune if remove was successful.
            try:
                self._git_worktree.Prune()
            except Exception as err:  # noqa: BLE001
                errs.append(
                    RuntimeError("failed to prune git worktrees: {}".format(err))
                )
                if log.ErrorLog is not None:
                    log.ErrorLog.Print(err)
                combined = self._combine_errors(errs)
                if combined is not None:
                    raise combined
                return

        self.SetStatus(Status.Paused)
        _clipboard_write(self._git_worktree.GetBranchName())

        combined = self._combine_errors(errs)
        if combined is not None:
            if log.ErrorLog is not None:
                log.ErrorLog.Print(combined)
            raise combined

    def Resume(self) -> None:
        """Recreate the worktree and restart the tmux session (Go ``Resume``).

        Raises if not started, not paused, or the branch is already checked out.
        Attempts to restore the existing tmux session, falling back to starting
        a new one (cleaning up the worktree on failure).
        """
        if not self._started:
            raise RuntimeError("cannot resume instance that has not been started")
        if self.Status != Status.Paused:
            raise RuntimeError("can only resume paused instances")

        # Check if branch is checked out.
        try:
            checked = self._git_worktree.IsBranchCheckedOut()
        except Exception as err:  # noqa: BLE001
            if log.ErrorLog is not None:
                log.ErrorLog.Print(err)
            raise RuntimeError(
                "failed to check if branch is checked out: {}".format(err)
            ) from err
        if checked:
            raise RuntimeError(
                "cannot resume: branch is checked out, please switch to a "
                "different branch"
            )

        # Setup git worktree.
        try:
            self._git_worktree.Setup()
        except Exception as err:  # noqa: BLE001
            if log.ErrorLog is not None:
                log.ErrorLog.Print(err)
            raise RuntimeError("failed to setup git worktree: {}".format(err)) from err

        # Restore existing tmux session if it exists, otherwise create new one.
        if self._tmux_session.does_session_exist():
            rerr = self._tmux_session.restore()
            if rerr is not None:
                if log.ErrorLog is not None:
                    log.ErrorLog.Print(rerr)
                # If restore fails, fall back to creating new session.
                self._start_tmux_or_cleanup()
        else:
            self._start_tmux_or_cleanup()

        self.SetStatus(Status.Running)

    def _start_tmux_or_cleanup(self) -> None:
        """Start a new tmux session, cleaning up the worktree on failure.

        Helper for :meth:`Resume`'s two start paths (which are identical in Go).
        Raises ``"failed to start new session: ..."`` chaining any cleanup error.
        """
        start_err = self._tmux_session.start(self._git_worktree.GetWorktreePath())
        if start_err is not None:
            if log.ErrorLog is not None:
                log.ErrorLog.Print(start_err)
            try:
                self._git_worktree.Cleanup()
            except Exception as cleanup_err:  # noqa: BLE001
                start_err = Exception(
                    "{} (cleanup error: {})".format(
                        _err_text(start_err), _err_text(cleanup_err)
                    )
                )
                if log.ErrorLog is not None:
                    log.ErrorLog.Print(start_err)
            raise RuntimeError(
                "failed to start new session: {}".format(_err_text(start_err))
            )

    # --- Diff stats ---------------------------------------------------------
    def UpdateDiffStats(self) -> None:
        """Compute and store git diff stats (Go ``UpdateDiffStats``).

        Clears stats if not started, no-ops if paused, and treats a "base commit
        SHA not set" error as not-yet-setup (clears stats, no error).
        """
        if not self._started:
            self._diff_stats = None
            return

        if self.Status == Status.Paused:
            # Keep the previous diff stats if the instance is paused.
            return

        stats = self._git_worktree.Diff()
        if stats.Error is not None:
            if "base commit SHA not set" in _err_text(stats.Error):
                # Worktree is not fully set up yet, not an error.
                self._diff_stats = None
                return
            raise RuntimeError(
                "failed to get diff stats: {}".format(_err_text(stats.Error))
            )

        self._diff_stats = stats

    def ComputeDiff(self) -> Optional[git.DiffStats]:
        """Compute the full diff without mutating state (Go ``ComputeDiff``).

        Returns None if not started or paused. Safe to call off the main thread.
        """
        if not self._started or self.Status == Status.Paused:
            return None
        return self._git_worktree.Diff()

    def ComputeDiffNumstat(self) -> Optional[git.DiffStats]:
        """Compute lightweight numstat diff (Go ``ComputeDiffNumstat``).

        Returns only added/removed counts (Content empty); None if not started
        or paused. Safe to call off the main thread.
        """
        if not self._started or self.Status == Status.Paused:
            return None
        return self._git_worktree.DiffNumstat()

    def SetDiffStats(self, stats: Optional[git.DiffStats]) -> None:
        """Set the diff stats (Go ``SetDiffStats``). Call from the main loop."""
        self._diff_stats = stats

    def GetDiffStats(self) -> Optional[git.DiffStats]:
        """Return the current diff stats, possibly None (Go ``GetDiffStats``)."""
        return self._diff_stats

    # --- Prompt / keys ------------------------------------------------------
    def SendPrompt(self, prompt: str) -> None:
        """Send a prompt then Enter to the session (Go ``SendPrompt``)."""
        if not self._started:
            raise RuntimeError("instance not started")
        if self._tmux_session is None:
            raise RuntimeError("tmux session not initialized")
        err = self._tmux_session.send_keys(prompt)
        if err is not None:
            raise RuntimeError(
                "error sending keys to tmux session: {}".format(_err_text(err))
            )

        # Brief pause to prevent carriage return from being interpreted as
        # newline.
        time.sleep(0.1)
        err = self._tmux_session.tap_enter()
        if err is not None:
            raise RuntimeError("error tapping enter: {}".format(_err_text(err)))

    def PreviewFullHistory(self) -> str:
        """Capture the entire pane output including scrollback (Go ``PreviewFullHistory``).

        Returns "" if not started or paused.
        """
        if not self._started or self.Status == Status.Paused:
            return ""
        content, err = self._tmux_session.capture_pane_content_with_options("-", "-")
        if err is not None:
            raise RuntimeError(_err_text(err))
        return content

    def SetTmuxSession(self, session: tmux.TmuxSession) -> None:
        """Inject a tmux session (testing hook; Go ``SetTmuxSession``)."""
        self._tmux_session = session

    def SendKeys(self, keys: str) -> None:
        """Send raw keys to the session (Go ``SendKeys``).

        Raises if not started or paused. Unlike :meth:`SendPrompt`, does not add
        Enter or sleep.
        """
        if not self._started or self.Status == Status.Paused:
            raise RuntimeError(
                "cannot send keys to instance that has not been started or is paused"
            )
        err = self._tmux_session.send_keys(keys)
        if err is not None:
            raise RuntimeError(_err_text(err))

    # snake_case aliases
    to_instance_data = ToInstanceData
    repo_name = RepoName
    set_status = SetStatus
    set_selected_branch = SetSelectedBranch
    start = Start
    kill = Kill
    preview = Preview
    has_updated = HasUpdated
    check_and_handle_trust_prompt = CheckAndHandleTrustPrompt
    tap_enter = TapEnter
    attach = Attach
    set_preview_size = SetPreviewSize
    get_git_worktree = GetGitWorktree
    get_worktree_path = GetWorktreePath
    started = Started
    set_title = SetTitle
    paused = Paused
    tmux_alive = TmuxAlive
    pause = Pause
    resume = Resume
    update_diff_stats = UpdateDiffStats
    compute_diff = ComputeDiff
    compute_diff_numstat = ComputeDiffNumstat
    set_diff_stats = SetDiffStats
    get_diff_stats = GetDiffStats
    send_prompt = SendPrompt
    preview_full_history = PreviewFullHistory
    set_tmux_session = SetTmuxSession
    send_keys = SendKeys


# ---------------------------------------------------------------------------
# Constructors
# ---------------------------------------------------------------------------
def new_instance(opts: InstanceOptions) -> Instance:
    """Create a new (unstarted) :class:`Instance` (Go ``NewInstance``).

    Captures the current time for ``CreatedAt``/``UpdatedAt``, resolves the path
    to absolute, sets ``Status=Ready`` and ``AutoYes=False`` (opts.AutoYes is
    intentionally ignored, matching Go), and stores ``opts.Branch`` as the
    selected branch.
    """
    t = _datetime.datetime.now().astimezone()

    try:
        abs_path = os.path.abspath(opts.path)
    except (OSError, ValueError) as err:
        raise RuntimeError("failed to get absolute path: {}".format(err)) from err

    inst = Instance()
    inst.Title = opts.title
    inst.Status = Status.Ready
    inst.Path = abs_path
    inst.Program = opts.program
    inst.Height = 0
    inst.Width = 0
    inst.CreatedAt = t
    inst.UpdatedAt = t
    inst.AutoYes = False
    inst._selected_branch = opts.branch
    return inst


def from_instance_data(data: InstanceData) -> Instance:
    """Reconstruct an :class:`Instance` from serialized data (Go ``FromInstanceData``).

    Builds the git worktree from the stored worktree fields and the diff stats
    from the stored diff fields. If the instance is paused, marks it started and
    creates (without starting) a tmux session; otherwise restores the running
    session via ``Start(False)``.
    """
    inst = Instance()
    inst.Title = data.title
    inst.Path = data.path
    inst.Branch = data.branch
    inst.Status = data.status
    inst.Height = data.height
    inst.Width = data.width
    inst.CreatedAt = data.created_at
    inst.UpdatedAt = data.updated_at
    inst.Program = data.program
    inst.AutoYes = data.auto_yes
    inst._git_worktree = git.NewGitWorktreeFromStorage(
        data.worktree.repo_path,
        data.worktree.worktree_path,
        data.worktree.session_name,
        data.worktree.branch_name,
        data.worktree.base_commit_sha,
        data.worktree.is_existing_branch,
    )
    inst._diff_stats = git.DiffStats(
        added=data.diff_stats.added,
        removed=data.diff_stats.removed,
        content=data.diff_stats.content,
    )

    if inst.Paused():
        inst._started = True
        inst._tmux_session = tmux.NewTmuxSession(inst.Title, inst.Program)
    else:
        inst.Start(False)

    return inst


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _remove_all(path: str) -> None:
    """Equivalent of Go's ``os.RemoveAll``: remove a path tree, ignoring absence."""
    import shutil

    if os.path.islink(path) or os.path.isfile(path):
        os.remove(path)
        return
    if os.path.isdir(path):
        shutil.rmtree(path)


def _clipboard_write(text: str) -> None:
    """Equivalent of Go's ``clipboard.WriteAll``: best-effort, errors ignored."""
    try:
        pyperclip.copy(text)
    except Exception:  # noqa: BLE001
        pass


_RFC822_MONTHS = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]


def _format_rfc822(t: _datetime.datetime) -> str:
    """Format ``t`` as Go's ``time.RFC822`` (layout ``"02 Jan 06 15:04 MST"``).

    Verified against the Go oracle, this is two-digit day, three-letter month,
    *two-digit* year, ``HH:MM`` (no seconds, no weekday), then the zone. Go uses
    the zone's abbreviation when the location is named (``EST``, ``UTC``) and a
    numeric offset (``-0500``) for an unnamed / fixed-offset zone.

    Python's ``datetime.tzname()`` returns a real abbreviation for the system
    local zone but a synthetic ``"UTC-05:00"`` for a fixed-offset ``timezone``;
    we treat the synthetic form (and ``None``) as "unnamed" and emit Go's
    numeric offset so the output matches byte-for-byte.
    """
    month = _RFC822_MONTHS[t.month - 1]
    base = "{dd:02d} {mon} {yy:02d} {hh:02d}:{mm:02d}".format(
        dd=t.day,
        mon=month,
        yy=t.year % 100,
        hh=t.hour,
        mm=t.minute,
    )

    zone = t.tzname()
    offset = t.utcoffset()
    # Treat None or a synthetic "UTC±HH:MM"/"UTC" fixed-offset name as unnamed.
    is_named = bool(zone) and not zone.startswith("UTC")
    if not is_named:
        if offset is None:
            zone = "UTC"
        elif offset == _datetime.timedelta(0):
            zone = "UTC"
        else:
            total_minutes = int(offset.total_seconds() // 60)
            sign = "+" if total_minutes >= 0 else "-"
            total_minutes = abs(total_minutes)
            zone = "{}{:02d}{:02d}".format(
                sign, total_minutes // 60, total_minutes % 60
            )
    return base + " " + zone


# Go-name aliases.
NewInstance = new_instance
FromInstanceData = from_instance_data
