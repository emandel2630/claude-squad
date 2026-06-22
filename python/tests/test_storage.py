"""Tests for the Python port of ``session/storage.go`` + ``session/instance.go``.

There is no Go ``*_test.go`` for these files, so these are behavioral pins
derived from the contract catalog (§d, §i) and verified against a Go oracle for
the JSON layout:

  * InstanceData <-> JSON round-trip: exact field *names*, *order*, and *values*
    (byte-for-byte against ``json.Marshal`` output captured from Go).
  * ``Status`` integer values (Running=0, Ready=1, Loading=2, Paused=3).
  * ``SaveInstances`` filters out unstarted instances.
  * Instance ``to_instance_data`` / ``from_instance_data`` round-trip with a
    fake git worktree + fake tmux session (no subprocess), including the paused
    fast-path and the running ``Start(False)`` restore path.
"""

from __future__ import annotations

import datetime
import json

import pytest

from claude_squad.config.state import State
from claude_squad.session import (
    DiffStatsData,
    GitWorktreeData,
    Instance,
    InstanceData,
    InstanceOptions,
    NewInstance,
    NewStorage,
    Paused,
    Running,
    Status,
    Storage,
)
from claude_squad.session import instance as instance_mod
from claude_squad.session.storage import format_rfc3339, parse_rfc3339, ZERO_TIME


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    """Redirect ``$HOME`` to a temp dir so ``State.SaveInstances`` (which writes
    ``~/.claude-squad/state.json`` via ``SaveState``) never touches the real
    user config."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    yield


# ---------------------------------------------------------------------------
# Fakes (no subprocess): a fake git worktree + fake tmux session.
# ---------------------------------------------------------------------------
class FakeGitWorktree:
    """Minimal stand-in for ``git.GitWorktree`` exposing only the getters that
    ``ToInstanceData`` and ``Start(False)`` touch."""

    def __init__(
        self,
        repo_path="",
        worktree_path="",
        branch_name="",
        base_commit_sha="",
        is_existing_branch=False,
    ):
        self._repo_path = repo_path
        self._worktree_path = worktree_path
        self._branch_name = branch_name
        self._base_commit_sha = base_commit_sha
        self._is_existing_branch = is_existing_branch

    def GetRepoPath(self):
        return self._repo_path

    def GetWorktreePath(self):
        return self._worktree_path

    def GetBranchName(self):
        return self._branch_name

    def GetBaseCommitSHA(self):
        return self._base_commit_sha

    def IsExistingBranch(self):
        return self._is_existing_branch


class FakeTmuxSession:
    """Fake tmux session: ``restore`` succeeds; nothing else is used by the
    restore path of ``Start(False)``."""

    def __init__(self):
        self.restored = False

    def restore(self):
        self.restored = True
        return None  # Go-style: nil error.


# ---------------------------------------------------------------------------
# Status values (wire contract)
# ---------------------------------------------------------------------------
def test_status_integer_values():
    assert int(Status.Running) == 0
    assert int(Status.Ready) == 1
    assert int(Status.Loading) == 2
    assert int(Status.Paused) == 3
    # Module-level aliases mirror the Go package constants.
    assert int(Running) == 0
    assert int(Paused) == 3


# ---------------------------------------------------------------------------
# InstanceData <-> JSON round-trip (exact field names, order, values)
# ---------------------------------------------------------------------------
def _sample_instance_data():
    created = datetime.datetime(
        2025, 6, 18, 14, 30, 45, 123456, tzinfo=datetime.timezone.utc
    )
    ny = datetime.timezone(datetime.timedelta(hours=-5))
    updated = datetime.datetime(2026, 1, 2, 9, 5, 0, 0, tzinfo=ny)
    return InstanceData(
        title="my-session",
        path="/abs/path",
        branch="ethan/my-session",
        status=Status.Paused,
        height=24,
        width=80,
        created_at=created,
        updated_at=updated,
        auto_yes=True,
        program="claude",
        worktree=GitWorktreeData(
            repo_path="/repo",
            worktree_path="/wt",
            session_name="my-session",
            branch_name="ethan/my-session",
            base_commit_sha="abc123",
            is_existing_branch=False,
        ),
        diff_stats=DiffStatsData(added=5, removed=2, content="diff"),
    )


def test_instance_data_field_order_and_names():
    d = _sample_instance_data()
    obj = d.to_dict()
    assert list(obj.keys()) == [
        "title",
        "path",
        "branch",
        "status",
        "height",
        "width",
        "created_at",
        "updated_at",
        "auto_yes",
        "program",
        "worktree",
        "diff_stats",
    ]
    assert list(obj["worktree"].keys()) == [
        "repo_path",
        "worktree_path",
        "session_name",
        "branch_name",
        "base_commit_sha",
        "is_existing_branch",
    ]
    assert list(obj["diff_stats"].keys()) == ["added", "removed", "content"]


def test_instance_data_json_matches_go_oracle():
    """Byte-exact against ``json.Marshal`` output captured from Go.

    Go oracle (microsecond-precision created_at to match Python datetime
    resolution; the trimming algorithm is identical for full-ns inputs)::

        {"title":"my-session",...,"created_at":"2025-06-18T14:30:45.123456Z",
         "updated_at":"2026-01-02T09:05:00-05:00",...}
    """
    d = _sample_instance_data()
    got = json.dumps(d.to_dict(), separators=(",", ":"), ensure_ascii=False)
    expected = (
        '{"title":"my-session","path":"/abs/path","branch":"ethan/my-session",'
        '"status":3,"height":24,"width":80,'
        '"created_at":"2025-06-18T14:30:45.123456Z",'
        '"updated_at":"2026-01-02T09:05:00-05:00","auto_yes":true,'
        '"program":"claude","worktree":{"repo_path":"/repo",'
        '"worktree_path":"/wt","session_name":"my-session",'
        '"branch_name":"ethan/my-session","base_commit_sha":"abc123",'
        '"is_existing_branch":false},"diff_stats":{"added":5,"removed":2,'
        '"content":"diff"}}'
    )
    assert got == expected


def test_instance_data_zero_value_json():
    """Zero-value InstanceData matches Go's zero-value marshaling exactly."""
    z = InstanceData(title="z")
    got = json.dumps(z.to_dict(), separators=(",", ":"), ensure_ascii=False)
    expected = (
        '{"title":"z","path":"","branch":"","status":0,"height":0,"width":0,'
        '"created_at":"0001-01-01T00:00:00Z",'
        '"updated_at":"0001-01-01T00:00:00Z","auto_yes":false,"program":"",'
        '"worktree":{"repo_path":"","worktree_path":"","session_name":"",'
        '"branch_name":"","base_commit_sha":"","is_existing_branch":false},'
        '"diff_stats":{"added":0,"removed":0,"content":""}}'
    )
    assert got == expected


def test_instance_data_dict_round_trip():
    d = _sample_instance_data()
    obj = d.to_dict()
    back = InstanceData.from_dict(json.loads(json.dumps(obj)))
    assert back.title == d.title
    assert back.path == d.path
    assert back.branch == d.branch
    assert back.status == d.status
    assert int(back.status) == 3
    assert back.height == d.height
    assert back.width == d.width
    assert back.auto_yes is True
    assert back.program == d.program
    # Timestamps preserved (microsecond precision).
    assert back.created_at == d.created_at
    assert back.updated_at == d.updated_at
    # Nested objects preserved.
    assert back.worktree == d.worktree
    assert back.diff_stats == d.diff_stats


def test_rfc3339_helpers():
    # Trailing-zero trimming and Z/offset handling (matches Go).
    assert (
        format_rfc3339(
            datetime.datetime(2025, 6, 18, 14, 30, 45, 0, tzinfo=datetime.timezone.utc)
        )
        == "2025-06-18T14:30:45Z"
    )
    assert (
        format_rfc3339(
            datetime.datetime(
                2025, 6, 18, 14, 30, 45, 500000, tzinfo=datetime.timezone.utc
            )
        )
        == "2025-06-18T14:30:45.5Z"
    )
    assert format_rfc3339(ZERO_TIME) == "0001-01-01T00:00:00Z"
    # parse round-trips Go's full-ns form (truncated to micros by datetime).
    t = parse_rfc3339("2025-06-18T14:30:45.123456789Z")
    assert format_rfc3339(t) == "2025-06-18T14:30:45.123456Z"
    t2 = parse_rfc3339("2026-01-02T09:05:00-05:00")
    assert format_rfc3339(t2) == "2026-01-02T09:05:00-05:00"


# ---------------------------------------------------------------------------
# Instance.ToInstanceData
# ---------------------------------------------------------------------------
def test_to_instance_data_sets_updated_at_to_now():
    inst = NewInstance(InstanceOptions(title="x", path="."))
    inst._git_worktree = FakeGitWorktree(
        repo_path="/repo",
        worktree_path="/wt",
        branch_name="ethan/x",
        base_commit_sha="deadbeef",
        is_existing_branch=True,
    )
    before = datetime.datetime.now().astimezone()
    data = inst.ToInstanceData()
    after = datetime.datetime.now().astimezone()

    # updated_at is "now" (not the created_at captured at construction).
    assert before <= data.updated_at <= after
    # created_at carries through unchanged.
    assert data.created_at == inst.CreatedAt
    # Worktree block populated from the (fake) git worktree.
    assert data.worktree.repo_path == "/repo"
    assert data.worktree.worktree_path == "/wt"
    assert data.worktree.session_name == "x"  # == Instance.Title
    assert data.worktree.branch_name == "ethan/x"
    assert data.worktree.base_commit_sha == "deadbeef"
    assert data.worktree.is_existing_branch is True
    # diff_stats stays zero-value (no diff stats set) but is always present.
    assert data.diff_stats == DiffStatsData(added=0, removed=0, content="")


def test_to_instance_data_zero_value_blocks_when_no_worktree():
    inst = NewInstance(InstanceOptions(title="y", path="."))
    data = inst.ToInstanceData()
    # No git worktree / diff stats => zero-value blocks (always present).
    assert data.worktree == GitWorktreeData()
    assert data.diff_stats == DiffStatsData()
    assert data.status == Status.Ready  # NewInstance hardcodes Ready.


# ---------------------------------------------------------------------------
# Instance to/from round-trip (fake git + tmux, no subprocess)
# ---------------------------------------------------------------------------
def test_from_instance_data_paused_fast_path(monkeypatch):
    """A paused instance round-trips without starting tmux (Start not called)."""
    started_calls = {"n": 0}
    real_start = Instance.Start

    def spy_start(self, first_time_setup):
        started_calls["n"] += 1
        return real_start(self, first_time_setup)

    monkeypatch.setattr(Instance, "Start", spy_start)
    # NewTmuxSession is invoked for the paused branch; make it cheap/fake.
    monkeypatch.setattr(
        instance_mod.tmux, "NewTmuxSession", lambda title, program: FakeTmuxSession()
    )

    data = _sample_instance_data()  # status = Paused
    inst = instance_mod.FromInstanceData(data)

    assert inst.Paused() is True
    assert inst.Started() is True
    # Start() must NOT be called for the paused fast-path.
    assert started_calls["n"] == 0
    # A tmux session object was created (fake).
    assert isinstance(inst._tmux_session, FakeTmuxSession)

    # Round-trip preserves all serialized fields (updated_at re-stamped to now).
    out = inst.ToInstanceData()
    assert out.title == data.title
    assert out.path == data.path
    assert out.branch == data.branch
    assert out.status == data.status
    assert out.height == data.height
    assert out.width == data.width
    assert out.auto_yes == data.auto_yes
    assert out.program == data.program
    assert out.created_at == data.created_at
    assert out.worktree == data.worktree
    assert out.diff_stats == data.diff_stats


def test_from_instance_data_running_restore_path(monkeypatch):
    """A running (non-paused) instance restores via Start(False) -> tmux.restore."""
    fake_session = FakeTmuxSession()
    monkeypatch.setattr(
        instance_mod.tmux, "NewTmuxSession", lambda title, program: fake_session
    )

    data = _sample_instance_data()
    data.status = Status.Running

    inst = instance_mod.FromInstanceData(data)

    # Start(False) restored the existing tmux session and set Running.
    assert fake_session.restored is True
    assert inst.Started() is True
    assert inst.Status == Status.Running
    # Git worktree reconstructed from storage fields.
    assert inst.GetWorktreePath() == "/wt"


# ---------------------------------------------------------------------------
# Storage: started-filter, save/load round-trip, delete, update
# ---------------------------------------------------------------------------
def _make_started_instance(title, program="claude"):
    """Build an Instance that reports Started()==True with a fake worktree, but
    without running any subprocess."""
    inst = NewInstance(InstanceOptions(title=title, path="/abs", program=program))
    inst._started = True
    inst.Status = Status.Running
    inst.Branch = "ethan/" + title
    inst._git_worktree = FakeGitWorktree(
        repo_path="/repo",
        worktree_path="/wt/" + title,
        branch_name="ethan/" + title,
        base_commit_sha="sha-" + title,
        is_existing_branch=False,
    )
    return inst


def test_save_instances_filters_unstarted():
    state = State()
    storage = NewStorage(state)

    started = _make_started_instance("alpha")
    unstarted = NewInstance(InstanceOptions(title="beta", path="/abs"))
    assert unstarted.Started() is False

    storage.SaveInstances([started, unstarted])

    raw = state.GetInstances()
    arr = json.loads(raw if isinstance(raw, str) else bytes(raw).decode())
    titles = [item["title"] for item in arr]
    assert titles == ["alpha"]  # only the started instance persisted.


def test_save_instances_empty():
    state = State()
    storage = NewStorage(state)
    storage.SaveInstances([])
    raw = state.GetInstances()
    arr = json.loads(raw if isinstance(raw, str) else bytes(raw).decode())
    assert arr == []


def test_storage_save_load_round_trip(monkeypatch):
    # Loading reconstructs instances; restore via fake tmux (no subprocess).
    monkeypatch.setattr(
        instance_mod.tmux, "NewTmuxSession", lambda title, program: FakeTmuxSession()
    )

    state = State()
    storage = NewStorage(state)
    a = _make_started_instance("alpha")
    b = _make_started_instance("beta")
    storage.SaveInstances([a, b])

    loaded = storage.LoadInstances()
    assert [i.Title for i in loaded] == ["alpha", "beta"]
    assert loaded[0].Branch == "ethan/alpha"
    assert loaded[0].GetWorktreePath() == "/wt/alpha"
    assert loaded[0].Started() is True


def test_delete_instance(monkeypatch):
    monkeypatch.setattr(
        instance_mod.tmux, "NewTmuxSession", lambda title, program: FakeTmuxSession()
    )
    state = State()
    storage = NewStorage(state)
    storage.SaveInstances(
        [_make_started_instance("alpha"), _make_started_instance("beta")]
    )

    storage.DeleteInstance("alpha")

    raw = state.GetInstances()
    arr = json.loads(raw if isinstance(raw, str) else bytes(raw).decode())
    assert [item["title"] for item in arr] == ["beta"]


def test_delete_instance_not_found_error():
    state = State()
    storage = NewStorage(state)
    storage.SaveInstances([_make_started_instance("alpha")])

    with pytest.raises(RuntimeError) as exc:
        storage.DeleteInstance("nope")
    # Exact error string contract.
    assert str(exc.value) == "instance not found: nope"


def test_update_instance_not_found_error():
    state = State()
    storage = NewStorage(state)
    storage.SaveInstances([_make_started_instance("alpha")])

    other = _make_started_instance("ghost")
    with pytest.raises(RuntimeError) as exc:
        storage.UpdateInstance(other)
    assert str(exc.value) == "instance not found: ghost"


def test_update_instance_preserves_order(monkeypatch):
    monkeypatch.setattr(
        instance_mod.tmux, "NewTmuxSession", lambda title, program: FakeTmuxSession()
    )
    state = State()
    storage = NewStorage(state)
    storage.SaveInstances(
        [
            _make_started_instance("alpha"),
            _make_started_instance("beta"),
            _make_started_instance("gamma"),
        ]
    )

    updated_beta = _make_started_instance("beta")
    updated_beta.Branch = "ethan/beta-renamed"
    storage.UpdateInstance(updated_beta)

    raw = state.GetInstances()
    arr = json.loads(raw if isinstance(raw, str) else bytes(raw).decode())
    assert [item["title"] for item in arr] == ["alpha", "beta", "gamma"]
    # beta replaced in place with the updated branch.
    assert arr[1]["branch"] == "ethan/beta-renamed"


def test_delete_all_instances():
    state = State()
    storage = NewStorage(state)
    storage.SaveInstances([_make_started_instance("alpha")])
    storage.DeleteAllInstances()
    raw = state.GetInstances()
    arr = json.loads(raw if isinstance(raw, str) else bytes(raw).decode())
    assert arr == []


def test_load_instances_unmarshal_error():
    state = State()
    state.instances_data = b"{not valid json"
    storage = NewStorage(state)
    with pytest.raises(RuntimeError) as exc:
        storage.LoadInstances()
    assert str(exc.value).startswith("failed to unmarshal instances: ")


def test_new_storage_infallible():
    state = State()
    storage = NewStorage(state)
    assert isinstance(storage, Storage)
    assert storage.state is state
