"""Tests for the List component (``claude_squad/ui/list.py``).

Ported from ``ui/list_test.go``.  The Go tests exercise the reordering logic
(``MoveUp`` / ``MoveDown``) and assert on ``selectedIdx`` and instance ``Title``
ordering -- pure state assertions with no ANSI involved, so they port directly
(no observable-property translation needed).

Per the porting ground rules, lipgloss renders ANSI via Rich, so byte-identical
SGR with Go is NOT the goal -- APPEARANCE parity is.  The extra rendering tests
below therefore assert on OBSERVABLE properties: ANSI-stripped visible text,
``lipgloss`` width/height dimensions, line counts, and the presence/position of
key elements (icons, diff stats, branch glyph, title banner).
"""

import pytest

import ansi
import bubbles.spinner as spinner
import lipgloss
from claude_squad import log as _log
from claude_squad.session import instance as session
from claude_squad.session.instance import InstanceOptions, NewInstance
from claude_squad.session.storage import Status
from claude_squad.session.git.diff import DiffStats
from claude_squad.ui.list import (
    AdjustPreviewWidth,
    InstanceRenderer,
    List,
    NewList,
    branchIcon,
    pausedIcon,
    readyIcon,
)


@pytest.fixture(autouse=True)
def _init_logging(tmp_path):
    """Provide a working ``log.ErrorLog`` for every test in this module.

    ``List.Kill`` / the ``AddInstance`` finalizer log (and continue) when
    operating on an unstarted instance, and the module-level loggers are
    ``None`` until ``log.Initialize`` is called (mirrors the app calling it at
    startup).  We redirect the log file to a per-test ``tmp_path`` and
    initialise fresh each test, because other test modules (``test_log.py``)
    reload the module and mutate / point ``logFileName`` at bogus paths, which
    would otherwise leave ``ErrorLog`` unusable here.  The original
    ``logFileName`` is restored on teardown so we don't perturb other modules.
    """
    saved_path = _log.logFileName
    _log.logFileName = str(tmp_path / "claudesquad.log")
    _log.Initialize(False)
    yield
    if _log.globalLogFile is not None:
        try:
            _log.globalLogFile.close()
        except Exception:
            pass
    _log.logFileName = saved_path


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def new_test_list(*titles: str) -> List:
    """Mirror Go ``newTestList``: build a List with unstarted instances.

    Go::

        func newTestList(titles ...string) *List {
            s := spinner.New()
            l := NewList(&s, false)
            for _, t := range titles {
                inst, _ := session.NewInstance(session.InstanceOptions{
                    Title: t, Path: ".", Program: "echo",
                })
                l.AddInstance(inst)
            }
            return l
        }
    """
    s = spinner.new()
    l = NewList(s, False)
    for t in titles:
        inst = NewInstance(InstanceOptions(title=t, path=".", program="echo"))
        l.AddInstance(inst)
    return l


# ---------------------------------------------------------------------------
# Ported Go tests: reordering
# ---------------------------------------------------------------------------


def test_move_up():
    """Port of ``TestMoveUp``: MoveUp swaps selected with previous, decrements idx."""
    l = new_test_list("a", "b", "c")
    l.SetSelectedInstance(1)  # select "b"

    moved = l.MoveUp()
    assert moved is True
    assert l.selectedIdx == 0
    assert l.items[0].Title == "b"
    assert l.items[1].Title == "a"
    assert l.items[2].Title == "c"


def test_move_up_at_top():
    """Port of ``TestMoveUp_AtTop``: no-op (returns False) when selectedIdx == 0."""
    l = new_test_list("a", "b", "c")
    l.SetSelectedInstance(0)

    moved = l.MoveUp()
    assert moved is False
    assert l.selectedIdx == 0
    assert l.items[0].Title == "a"


def test_move_down():
    """Port of ``TestMoveDown``: MoveDown swaps selected with next, increments idx."""
    l = new_test_list("a", "b", "c")
    l.SetSelectedInstance(1)  # select "b"

    moved = l.MoveDown()
    assert moved is True
    assert l.selectedIdx == 2
    assert l.items[0].Title == "a"
    assert l.items[1].Title == "c"
    assert l.items[2].Title == "b"


def test_move_down_at_bottom():
    """Port of ``TestMoveDown_AtBottom``: no-op when selectedIdx == len-1."""
    l = new_test_list("a", "b", "c")
    l.SetSelectedInstance(2)

    moved = l.MoveDown()
    assert moved is False
    assert l.selectedIdx == 2
    assert l.items[2].Title == "c"


def test_move_with_single_item():
    """Port of ``TestMoveWithSingleItem``: both moves fail when len < 2."""
    l = new_test_list("only")
    l.SetSelectedInstance(0)

    assert l.MoveUp() is False
    assert l.MoveDown() is False
    assert l.selectedIdx == 0


# ---------------------------------------------------------------------------
# Construction / basic state (behavioural parity with the Go source)
# ---------------------------------------------------------------------------


def test_new_list_empty():
    l = NewList(spinner.new(), False)
    assert l.items == []
    assert l.repos == {}
    assert l.selectedIdx == 0
    assert l.NumInstances() == 0
    assert l.GetSelectedInstance() is None
    assert l.autoyes is False


def test_num_instances():
    l = new_test_list("a", "b", "c")
    assert l.NumInstances() == 3
    assert len(l.GetInstances()) == 3


def test_adjust_preview_width():
    # int(width * 0.9) with integer truncation.
    assert AdjustPreviewWidth(100) == 90
    assert AdjustPreviewWidth(0) == 0
    assert AdjustPreviewWidth(11) == 9  # 11 * 0.9 = 9.9 -> 9


# ---------------------------------------------------------------------------
# Navigation (Down/Up wraparound) + empty-list no-ops
# ---------------------------------------------------------------------------


def test_down_wraps():
    l = new_test_list("a", "b", "c")
    assert l.selectedIdx == 0
    l.Down()
    assert l.selectedIdx == 1
    l.Down()
    assert l.selectedIdx == 2
    l.Down()  # wrap to 0
    assert l.selectedIdx == 0


def test_up_wraps():
    l = new_test_list("a", "b", "c")
    assert l.selectedIdx == 0
    l.Up()  # wrap to last
    assert l.selectedIdx == 2
    l.Up()
    assert l.selectedIdx == 1


def test_down_up_empty_noop():
    l = NewList(spinner.new(), False)
    l.Down()
    assert l.selectedIdx == 0
    l.Up()
    assert l.selectedIdx == 0


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------


def test_get_selected_instance():
    l = new_test_list("a", "b", "c")
    l.SetSelectedInstance(2)
    assert l.GetSelectedInstance().Title == "c"


def test_set_selected_instance_out_of_bounds_noop():
    l = new_test_list("a", "b")
    l.SetSelectedInstance(1)
    l.SetSelectedInstance(5)  # out of bounds -> no-op
    assert l.selectedIdx == 1


def test_select_instance_by_identity():
    l = new_test_list("a", "b", "c")
    target = l.items[2]
    l.SelectInstance(target)
    assert l.selectedIdx == 2
    # A foreign instance is a no-op.
    foreign = NewInstance(InstanceOptions(title="x", path=".", program="echo"))
    l.SelectInstance(foreign)
    assert l.selectedIdx == 2


# ---------------------------------------------------------------------------
# AddInstance / finalizer
# ---------------------------------------------------------------------------


def test_add_instance_returns_finalizer():
    l = NewList(spinner.new(), False)
    inst = NewInstance(InstanceOptions(title="a", path=".", program="echo"))
    finalize = l.AddInstance(inst)
    assert callable(finalize)
    assert l.NumInstances() == 1
    # The finalizer on an unstarted instance logs and returns (RepoName raises);
    # the repos map stays empty.
    finalize()
    assert l.repos == {}


# ---------------------------------------------------------------------------
# Rendering (observable-property assertions: stripped text, dims, elements)
# ---------------------------------------------------------------------------


def _make_renderer(width: int = 100) -> InstanceRenderer:
    r = InstanceRenderer(spinner=spinner.new())
    r.set_width(width)
    return r


def test_renderer_ready_icon_and_title_visible():
    r = _make_renderer(100)
    inst = NewInstance(InstanceOptions(title="My Session", path=".", program="echo"))
    inst.Status = Status.Ready
    inst.Branch = "main"
    out = r.render(inst, 1, False, False)
    plain = ansi.strip_ansi(out)
    # Title text, the 1-based index prefix, the ready bullet, and the branch glyph.
    assert "My Session" in plain
    assert "1." in plain
    assert readyIcon.strip() in plain
    assert branchIcon in plain
    assert "main" in plain
    # Four lines: title style pads 1 line on top (Padding(1,1,0,1)) above the
    # title content, and the desc style pads 1 line on the bottom
    # (Padding(0,1,1,1)) below the branch content -> 1 + title + branch + 1.
    assert lipgloss.height(out) == 4


def test_renderer_paused_icon():
    r = _make_renderer(100)
    inst = NewInstance(InstanceOptions(title="Paused One", path=".", program="echo"))
    inst.Status = Status.Paused
    inst.Branch = "feature"
    out = r.render(inst, 2, True, False)
    plain = ansi.strip_ansi(out)
    assert pausedIcon.strip() in plain
    assert "Paused One" in plain
    assert "feature" in plain


def test_renderer_diff_stats_shown():
    r = _make_renderer(100)
    inst = NewInstance(InstanceOptions(title="Has Diff", path=".", program="echo"))
    inst.Status = Status.Ready
    inst.Branch = "main"
    # Inject diff stats directly (the renderer reads GetDiffStats()).
    inst._diff_stats = DiffStats(added=10, removed=5, content="x")
    out = r.render(inst, 1, False, False)
    plain = ansi.strip_ansi(out)
    # "+10" added, "-5 " removed, comma separator.
    assert "+10" in plain
    assert "-5" in plain
    assert "," in plain
    # The added-lines colour (#51bd73) and removed-lines colour (#de613e) should
    # appear in the styled output.
    assert ("51bd73" in out) or ("\x1b[" in out)


def test_renderer_empty_diff_hidden():
    r = _make_renderer(100)
    inst = NewInstance(InstanceOptions(title="No Diff", path=".", program="echo"))
    inst.Status = Status.Ready
    inst.Branch = "main"
    inst._diff_stats = DiffStats(added=0, removed=0, content="")  # IsEmpty -> True
    out = r.render(inst, 1, False, False)
    plain = ansi.strip_ansi(out)
    assert "+0" not in plain
    assert "-0" not in plain


def test_renderer_prefix_double_digit():
    # idx >= 10 drops the leading space of the prefix; the index is still shown.
    r = _make_renderer(120)
    inst = NewInstance(InstanceOptions(title="Tenth", path=".", program="echo"))
    inst.Status = Status.Ready
    inst.Branch = "main"
    out = r.render(inst, 10, False, False)
    plain = ansi.strip_ansi(out)
    assert "10." in plain


def test_renderer_long_title_truncated():
    r = _make_renderer(60)
    long_title = "A" * 200
    inst = NewInstance(InstanceOptions(title=long_title, path=".", program="echo"))
    inst.Status = Status.Ready
    inst.Branch = "main"
    out = r.render(inst, 1, False, False)
    plain = ansi.strip_ansi(out)
    # Title was truncated with an ellipsis and is not shown in full.
    assert long_title not in plain
    assert "..." in plain


# ---------------------------------------------------------------------------
# List.String / View (header banner, dimensions)
# ---------------------------------------------------------------------------


def test_string_renders_title_banner():
    l = new_test_list("a", "b")
    l.SetSize(100, 40)
    out = l.String()
    plain = ansi.strip_ansi(out)
    assert "Instances" in plain
    # Placed into the full width x height box.
    assert lipgloss.height(out) == 40
    assert lipgloss.width(out) <= 100


def test_string_auto_yes_banner():
    l = NewList(spinner.new(), True)  # autoyes=True
    inst = NewInstance(InstanceOptions(title="a", path=".", program="echo"))
    l.AddInstance(inst)
    l.SetSize(100, 40)
    out = l.String()
    plain = ansi.strip_ansi(out)
    assert "Instances" in plain
    assert "auto-yes" in plain


def test_string_empty_list_renders_header():
    l = NewList(spinner.new(), False)
    l.SetSize(80, 20)
    out = l.String()
    plain = ansi.strip_ansi(out)
    assert "Instances" in plain
    assert lipgloss.height(out) == 20


def test_view_matches_string():
    l = new_test_list("a")
    l.SetSize(80, 20)
    assert l.View() == l.String()


# ---------------------------------------------------------------------------
# Kill (selection invariant; unstarted instances log on Kill/RepoName)
# ---------------------------------------------------------------------------


def test_kill_last_moves_selection_up():
    l = new_test_list("a", "b", "c")
    l.SetSelectedInstance(2)  # last
    l.Kill()
    # "c" removed; selection moved up to the new last index.
    assert l.NumInstances() == 2
    assert l.selectedIdx == 1
    assert [i.Title for i in l.items] == ["a", "b"]


def test_kill_middle_keeps_index():
    l = new_test_list("a", "b", "c")
    l.SetSelectedInstance(1)  # middle ("b")
    l.Kill()
    assert l.NumInstances() == 2
    assert l.selectedIdx == 1  # index stays; items shifted left
    assert [i.Title for i in l.items] == ["a", "c"]


def test_kill_empty_noop():
    l = NewList(spinner.new(), False)
    l.Kill()
    assert l.NumInstances() == 0
