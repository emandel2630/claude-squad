"""Tests for ``claude_squad.app.app`` (faithful port of ``app/app_test.go``).

These drive the ``home`` model with synthetic messages and assert state, exactly
as the Go test does.  The Go test exercises the confirmation-modal flow:

* ``TestConfirmationModalStateTransitions`` -- manual state transitions.
* ``TestConfirmationModalKeyHandling`` -- ``handle_key_press`` in ``stateConfirm``.
* ``TestConfirmationMessageFormatting`` -- the kill-confirm message string.
* ``TestConfirmationFlowSimulation`` -- D-press simulation + overlay render.
* ``TestConfirmActionWithDifferentTypes`` -- confirm callback with nil/error/msg.
* ``TestMultipleConfirmationsDontInterfere`` -- two overlays in sequence.
* ``TestConfirmationModalVisualAppearance`` -- rendered modal content.

The Go test builds partial ``home`` structs literal-by-field; the Python
``home.__init__`` takes ``(ctx, program, autoYes)`` so we construct it that way
and then assign the same fields the Go literal sets.  The Python
``ConfirmationOverlay`` exposes ``handle_key_press`` / ``render`` (snake_case)
with PascalCase public fields ``Dismissed`` / ``OnConfirm`` / ``OnCancel`` --
matching the existing ``test_overlay_confirmation.py`` convention -- so this
file uses those, equivalent to the Go ``HandleKeyPress`` / ``Render``.

Where the Go test asserts rendered output, we assert appearance parity on the
ANSI-stripped string.
"""

from __future__ import annotations

import re
import tempfile

import pytest

import tea
from bubbles import spinner

import claude_squad.log as log
from claude_squad import config
from claude_squad import session
from claude_squad import ui
from claude_squad.ui import overlay
from claude_squad.app import app as appmod
from claude_squad.app.app import (
    home,
    instanceChangedMsg,
    stateConfirm,
    stateDefault,
)

_ANSI = re.compile("\x1b\\[[0-9;]*m")


def _strip(s: str) -> str:
    return _ANSI.sub("", s)


# ---------------------------------------------------------------------------
# TestMain: initialize the logger before any tests run (Go ``TestMain``).
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module", autouse=True)
def _logger():
    log.Initialize(False)
    try:
        yield
    finally:
        log.Close()


def _new_home() -> home:
    """A ``home`` constructed like the Go literal ``&home{...}`` minimal forms.

    Go uses ``context.Background()`` for ``ctx``; the Python runtime accepts
    ``None`` as "no cancellation context", which is the faithful analog.
    """
    h = home(ctx=None, program="", autoYes=False)
    h.state = stateDefault
    h.appConfig = config.DefaultConfig()
    return h


def _key(s: str) -> tea.KeyMsg:
    """A ``tea.KeyMsg`` for a single rune (Go ``tea.KeyMsg{Type: KeyRunes,
    Runes: []rune(s)}``)."""
    return tea.KeyMsg(type=tea.KeyType.RUNES, runes=list(s), _str=s)


def _esc() -> tea.KeyMsg:
    """A ``tea.KeyMsg`` for escape (Go ``tea.KeyMsg{Type: tea.KeyEscape}``)."""
    return tea.KeyMsg(type=tea.KeyType.ESC, runes=[], _str="esc")


# ---------------------------------------------------------------------------
# TestConfirmationModalStateTransitions
# ---------------------------------------------------------------------------


def test_confirmation_modal_state_transitions_shows_on_d_press():
    h = _new_home()

    # Simulate pressing 'D'.
    h.state = stateDefault
    h.confirmationOverlay = None

    # Manually trigger what would happen in handle_key_press for 'D'.
    h.state = stateConfirm
    h.confirmationOverlay = overlay.NewConfirmationOverlay("[!] Kill session 'test'?")

    assert h.state == stateConfirm
    assert h.confirmationOverlay is not None
    assert h.confirmationOverlay.Dismissed is False


def test_confirmation_modal_state_transitions_returns_to_default_on_y():
    h = _new_home()
    h.state = stateConfirm
    h.confirmationOverlay = overlay.NewConfirmationOverlay("Test confirmation")

    should_close = h.confirmationOverlay.handle_key_press(_key("y"))
    if should_close:
        h.state = stateDefault
        h.confirmationOverlay = None

    assert h.state == stateDefault
    assert h.confirmationOverlay is None


def test_confirmation_modal_state_transitions_returns_to_default_on_n():
    h = _new_home()
    h.state = stateConfirm
    h.confirmationOverlay = overlay.NewConfirmationOverlay("Test confirmation")

    should_close = h.confirmationOverlay.handle_key_press(_key("n"))
    if should_close:
        h.state = stateDefault
        h.confirmationOverlay = None

    assert h.state == stateDefault
    assert h.confirmationOverlay is None


def test_confirmation_modal_state_transitions_returns_to_default_on_esc():
    h = _new_home()
    h.state = stateConfirm
    h.confirmationOverlay = overlay.NewConfirmationOverlay("Test confirmation")

    should_close = h.confirmationOverlay.handle_key_press(_esc())
    if should_close:
        h.state = stateDefault
        h.confirmationOverlay = None

    assert h.state == stateDefault
    assert h.confirmationOverlay is None


# ---------------------------------------------------------------------------
# TestConfirmationModalKeyHandling -- actual key handling in confirmation state.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name,key,expected_state,expected_dismissed,expected_nil",
    [
        ("y key confirms and dismisses overlay", "y", stateDefault, True, True),
        ("n key cancels and dismisses overlay", "n", stateDefault, True, True),
        ("esc key cancels and dismisses overlay", "esc", stateDefault, True, True),
        ("other keys are ignored", "x", stateConfirm, False, False),
    ],
)
def test_confirmation_modal_key_handling(
    name, key, expected_state, expected_dismissed, expected_nil
):
    sp = spinner.New(spinner.WithSpinner(spinner.MiniDot))
    lst = ui.NewList(sp, False)

    # Enough of home to test handle_key_press in confirmation state.
    h = home(ctx=None, program="", autoYes=False)
    h.state = stateConfirm
    h.appConfig = config.DefaultConfig()
    h.list = lst
    h.menu = ui.NewMenu()
    h.confirmationOverlay = overlay.NewConfirmationOverlay("Kill session?")

    # Reset state (mirrors the Go per-case reset).
    h.state = stateConfirm
    h.confirmationOverlay = overlay.NewConfirmationOverlay("Kill session?")

    key_msg = _esc() if key == "esc" else _key(key)

    model, _cmd = h.handle_key_press(key_msg)
    home_model = model
    assert isinstance(home_model, home)

    assert home_model.state == expected_state, "State mismatch for key: %s" % key
    if expected_nil:
        assert home_model.confirmationOverlay is None, (
            "Overlay should be nil for key: %s" % key
        )
    else:
        assert home_model.confirmationOverlay is not None, (
            "Overlay should not be nil for key: %s" % key
        )
        assert home_model.confirmationOverlay.Dismissed == expected_dismissed, (
            "Dismissed mismatch for key: %s" % key
        )


# ---------------------------------------------------------------------------
# TestConfirmationMessageFormatting
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "session_title,expected_message",
    [
        ("my-feature", "[!] Kill session 'my-feature'? (y/n)"),
        (
            "very-long-feature-branch-name-here",
            "[!] Kill session 'very-long-feature-branch-name-here'? (y/n)",
        ),
        ("feature with spaces", "[!] Kill session 'feature with spaces'? (y/n)"),
        ("feature/branch-123", "[!] Kill session 'feature/branch-123'? (y/n)"),
    ],
)
def test_confirmation_message_formatting(session_title, expected_message):
    actual_message = "[!] Kill session '%s'? (y/n)" % session_title
    assert actual_message == expected_message


# ---------------------------------------------------------------------------
# TestConfirmationFlowSimulation
# ---------------------------------------------------------------------------


def test_confirmation_flow_simulation():
    sp = spinner.New(spinner.WithSpinner(spinner.MiniDot))
    lst = ui.NewList(sp, False)

    with tempfile.TemporaryDirectory() as tmp:
        instance = session.NewInstance(
            session.InstanceOptions(
                title="test-session", path=tmp, program="claude", auto_yes=False
            )
        )
        _ = lst.AddInstance(instance)
        lst.SetSelectedInstance(0)

        h = home(ctx=None, program="", autoYes=False)
        h.state = stateDefault
        h.appConfig = config.DefaultConfig()
        h.list = lst
        h.menu = ui.NewMenu()

        # Simulate what happens when D is pressed.
        selected = h.list.GetSelectedInstance()
        assert selected is not None

        # This is what the KeyKill handler does.
        message = "[!] Kill session '%s'?" % selected.Title
        h.confirmationOverlay = overlay.NewConfirmationOverlay(message)
        h.state = stateConfirm

        # Verify the state.
        assert h.state == stateConfirm
        assert h.confirmationOverlay is not None
        assert h.confirmationOverlay.Dismissed is False
        # The overlay renders with the correct message.
        rendered = _strip(h.confirmationOverlay.render())
        assert "Kill session 'test-session'?" in rendered


# ---------------------------------------------------------------------------
# TestConfirmActionWithDifferentTypes
# ---------------------------------------------------------------------------


def test_confirm_action_with_simple_action_returning_nil():
    h = _new_home()

    state = {"action_called": False}

    def action():
        state["action_called"] = True
        return None

    state["action_executed"] = False
    h.confirmationOverlay = overlay.NewConfirmationOverlay("Test action?")

    def on_confirm():
        h.state = stateDefault
        state["action_executed"] = True
        action()  # Execute the action.

    h.confirmationOverlay.OnConfirm = on_confirm
    h.state = stateConfirm

    assert h.state == stateConfirm
    assert h.confirmationOverlay is not None
    assert h.confirmationOverlay.Dismissed is False
    assert h.confirmationOverlay.OnConfirm is not None

    h.confirmationOverlay.OnConfirm()
    assert state["action_called"] is True
    assert state["action_executed"] is True


def test_confirm_action_with_action_returning_error():
    h = _new_home()

    expected_err = Exception("test error")

    def action():
        return expected_err

    received = {"msg": None}
    h.confirmationOverlay = overlay.NewConfirmationOverlay("Error action?")

    def on_confirm():
        h.state = stateDefault
        received["msg"] = action()  # Execute and capture result.

    h.confirmationOverlay.OnConfirm = on_confirm
    h.state = stateConfirm

    assert h.state == stateConfirm
    assert h.confirmationOverlay is not None
    assert h.confirmationOverlay.Dismissed is False
    assert h.confirmationOverlay.OnConfirm is not None

    h.confirmationOverlay.OnConfirm()
    assert received["msg"] is expected_err


def test_confirm_action_with_action_returning_custom_message():
    h = _new_home()

    def action():
        return instanceChangedMsg()

    received = {"msg": None}
    h.confirmationOverlay = overlay.NewConfirmationOverlay("Custom message action?")

    def on_confirm():
        h.state = stateDefault
        received["msg"] = action()

    h.confirmationOverlay.OnConfirm = on_confirm
    h.state = stateConfirm

    assert h.state == stateConfirm
    assert h.confirmationOverlay is not None
    assert h.confirmationOverlay.Dismissed is False
    assert h.confirmationOverlay.OnConfirm is not None

    h.confirmationOverlay.OnConfirm()
    assert isinstance(received["msg"], instanceChangedMsg), (
        "Expected instanceChangedMsg but got %r" % type(received["msg"])
    )


# ---------------------------------------------------------------------------
# TestMultipleConfirmationsDontInterfere
# ---------------------------------------------------------------------------


def test_multiple_confirmations_dont_interfere():
    h = _new_home()

    state = {"action1_called": False, "action2_called": False}

    def action1():
        state["action1_called"] = True
        return None

    # Set up first confirmation.
    h.confirmationOverlay = overlay.NewConfirmationOverlay("First action?")

    def first_on_confirm():
        h.state = stateDefault
        action1()

    h.confirmationOverlay.OnConfirm = first_on_confirm
    h.state = stateConfirm

    assert h.state == stateConfirm
    assert h.confirmationOverlay is not None
    assert h.confirmationOverlay.Dismissed is False
    assert h.confirmationOverlay.OnConfirm is not None

    # Cancel first confirmation (simulate pressing 'n').
    should_close = h.confirmationOverlay.handle_key_press(_key("n"))
    if should_close:
        h.state = stateDefault
        h.confirmationOverlay = None

    # Second confirmation with a different action.
    def action2():
        state["action2_called"] = True
        return Exception("action2 error")

    h.confirmationOverlay = overlay.NewConfirmationOverlay("Second action?")
    second = {"result": None}

    def second_on_confirm():
        h.state = stateDefault
        second["result"] = action2()

    h.confirmationOverlay.OnConfirm = second_on_confirm
    h.state = stateConfirm

    assert h.state == stateConfirm
    assert h.confirmationOverlay is not None
    assert h.confirmationOverlay.Dismissed is False
    assert h.confirmationOverlay.OnConfirm is not None

    # Execute the second action to verify it's the correct one.
    h.confirmationOverlay.OnConfirm()
    err = second["result"]
    assert isinstance(err, Exception)
    assert str(err) == "action2 error"
    assert state["action2_called"] is True
    assert state["action1_called"] is False, "First action should not have been called"

    # The cancelled action can still be executed independently.
    first_on_confirm()
    assert state["action1_called"] is True, (
        "First action should be callable after being replaced"
    )


# ---------------------------------------------------------------------------
# TestConfirmationModalVisualAppearance
# ---------------------------------------------------------------------------


def test_confirmation_modal_visual_appearance():
    h = _new_home()

    message = "[!] Delete everything?"
    h.confirmationOverlay = overlay.NewConfirmationOverlay(message)
    h.state = stateConfirm

    assert h.confirmationOverlay is not None
    assert h.state == stateConfirm
    assert h.confirmationOverlay.Dismissed is False

    rendered = _strip(h.confirmationOverlay.render())
    assert rendered != ""

    # Includes the message content and instructions.
    assert "Delete everything?" in rendered
    assert "Press" in rendered
    assert "to confirm" in rendered
    assert "to cancel" in rendered

    # The danger indicator is preserved.
    assert "[!" in rendered


# ---------------------------------------------------------------------------
# Extra parity coverage for the ported machinery (not in app_test.go, but
# exercises the public surface the Go test relies on indirectly).
# ---------------------------------------------------------------------------


def test_global_instance_limit_value():
    assert appmod.GlobalInstanceLimit == 10


def test_message_types_are_distinct_dataclasses():
    # The Update type-switch relies on isinstance discrimination.
    msgs = [
        appmod.hideErrMsg(),
        appmod.previewTickMsg(),
        appmod.keyupMsg(),
        appmod.instanceChangedMsg(),
        appmod.metadataUpdateDoneMsg(),
    ]
    for i, a in enumerate(msgs):
        for j, b in enumerate(msgs):
            if i != j:
                assert type(a) is not type(b)


def test_confirm_action_sets_state_and_width_and_callbacks():
    # Faithful exercise of home.confirmAction (the real method behind KeyKill).
    h = _new_home()
    calls = {"ran": False}

    def action():
        calls["ran"] = True
        return None

    cmd = h.confirmAction("[!] Kill session 'x'?", action)
    assert cmd is None  # confirmAction returns nil; overlay shows next render.
    assert h.state == stateConfirm
    assert h.confirmationOverlay is not None
    assert h.confirmationOverlay._width == 50
    assert h.confirmationOverlay.OnConfirm is not None
    assert h.confirmationOverlay.OnCancel is not None

    # Confirm runs the action and resets to default.
    h.confirmationOverlay.OnConfirm()
    assert calls["ran"] is True
    assert h.state == stateDefault


def test_handle_key_press_confirm_y_runs_action_via_full_path():
    # Drive the real handle_key_press through confirmAction + overlay, end to end.
    h = _new_home()
    h.list = ui.NewList(spinner.New(spinner.WithSpinner(spinner.MiniDot)), False)
    h.menu = ui.NewMenu()

    ran = {"v": False}

    def action():
        ran["v"] = True
        return None

    h.confirmAction("[!] Kill session 'x'?", action)
    assert h.state == stateConfirm

    model, _cmd = h.handle_key_press(_key("y"))
    assert model is h
    assert ran["v"] is True
    assert h.state == stateDefault
    assert h.confirmationOverlay is None
