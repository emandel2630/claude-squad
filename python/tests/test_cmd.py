"""Self-test for the ported ``claude_squad.cmd`` package.

The Go ``cmd`` package has no standalone ``*_test.go`` (``testutils.go`` is a
helper consumed by tmux tests), so these tests exercise the public surface the
tmux layer depends on:

- ``to_string`` (renders ``cmd.Args`` joined with spaces; ``"<nil>"`` for None)
- ``make_executor`` -> a real subprocess-backed ``Exec``
- ``MockCmdExec`` recording/stubbing commands the way tmux tests do
- ``ExitError.exit_code()`` (used by tmux ``CleanupSessions``)
"""

from claude_squad import cmd
from claude_squad.cmd import (
    Cmd,
    Exec,
    ExitError,
    Executor,
    MockCmdExec,
    command,
    make_executor,
    to_string,
)


def test_to_string_joins_args():
    c = command("git", "commit", "-m", "test")
    assert to_string(c) == "git commit -m test"


def test_to_string_nil_returns_angle_nil():
    assert to_string(None) == "<nil>"


def test_to_string_no_shell_escaping():
    # Naive join: spaces inside args are preserved, no quoting (matches Go).
    c = command("echo", "hello world")
    assert to_string(c) == "echo hello world"


def test_command_args_include_program_name():
    c = command("tmux", "new-session", "-d", "-s", "claudesquad_test")
    assert c.args == ["tmux", "new-session", "-d", "-s", "claudesquad_test"]
    assert c.path == "tmux"


def test_make_executor_returns_exec():
    e = make_executor()
    assert isinstance(e, Exec)
    assert isinstance(e, Executor)


def test_exec_run_success_returns_none():
    e = make_executor()
    # true exits 0 -> Run returns None (mirrors Go: err == nil).
    err = e.run(command("true"))
    assert err is None


def test_exec_run_nonzero_returns_exit_error():
    e = make_executor()
    err = e.run(command("false"))
    assert isinstance(err, ExitError)
    assert err.exit_code() == 1


def test_exec_run_missing_program_returns_error():
    e = make_executor()
    err = e.run(command("this-command-does-not-exist-xyz"))
    assert err is not None
    assert not isinstance(err, type(None))


def test_exec_output_captures_stdout():
    e = make_executor()
    out, err = e.output(command("printf", "%s", "hello"))
    assert err is None
    assert out == b"hello"


def test_exec_output_nonzero_returns_exit_error_with_exit_code():
    e = make_executor()
    out, err = e.output(command("false"))
    assert isinstance(err, ExitError)
    assert err.exit_code() == 1


def test_mock_cmd_exec_run_records_and_stubs():
    # Mirrors the tmux-test pattern: record commands and stub return values.
    recorded: list[Cmd] = []

    def run_func(c: Cmd):
        recorded.append(c)
        return None

    def output_func(c: Cmd):
        recorded.append(c)
        return b"output", None

    mock = MockCmdExec(run_func=run_func, output_func=output_func)
    assert isinstance(mock, Executor)

    c1 = command("tmux", "has-session", "-t=claudesquad_test")
    assert mock.run(c1) is None

    c2 = command("tmux", "ls")
    out, err = mock.output(c2)
    assert out == b"output"
    assert err is None

    assert recorded == [c1, c2]
    assert to_string(recorded[0]) == "tmux has-session -t=claudesquad_test"


def test_mock_cmd_exec_run_returns_injected_error():
    sentinel = ExitError(1, cmd_str="tmux has-session -t=claudesquad_x")

    mock = MockCmdExec(run_func=lambda c: sentinel)
    err = mock.run(command("tmux", "has-session", "-t=claudesquad_x"))
    assert err is sentinel
    assert err.exit_code() == 1


def test_mock_cmd_exec_unset_func_raises():
    mock = MockCmdExec()
    try:
        mock.run(command("tmux", "ls"))
    except AttributeError:
        pass
    else:  # pragma: no cover
        raise AssertionError("expected AttributeError when run_func is unset")


def test_namespace_mirroring():
    # Package namespace mirrors the Go cmd package.
    assert cmd.to_string(cmd.command("a", "b")) == "a b"
    assert isinstance(cmd.make_executor(), cmd.Exec)
