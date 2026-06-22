"""Faithful Python port of ``ui/overlay/textInput.go``.

:class:`TextInputOverlay` is a modal text-input dialog component with optional
:class:`~claude_squad.ui.overlay.profile_picker.ProfilePicker` and
:class:`~claude_squad.ui.overlay.branch_picker.BranchPicker` sub-components.  It
supports keyboard navigation between a set of *focus stops*, focus
synchronisation across its embedded components, and form
submission/cancellation via the exported ``Submitted`` / ``Canceled`` flags and
an ``OnSubmit`` callback.

The component mirrors the Go struct field-for-field and method-for-method:

* ``textarea``      -- the :class:`bubbles.textarea.Textarea` editor.
* ``Title``         -- the bold magenta title shown above the textarea.
* ``FocusIndex``    -- current focus-stop index (exported).
* ``Submitted`` / ``Canceled`` -- terminal-state flags (exported).
* ``OnSubmit``      -- optional zero-arg callback fired on submit (exported).
* ``width`` / ``height`` -- container geometry.
* ``profilePicker`` / ``branchPicker`` -- optional embedded selectors (or
  ``None``).
* ``numStops``      -- total number of focus stops.

Focus-index mapping (dynamic, per composition -- exactly as in Go):

* No profile picker (``numStops == 2``): ``0=textarea, 1=enter button``.
* With branch picker, single / no profile (``numStops == 3``):
  ``0=textarea, 1=branch picker, 2=enter button``.
* With branch picker and multiple profiles (``numStops == 4``):
  ``0=profile picker, 1=textarea, 2=branch picker, 3=enter button``.

Style / colour contract (contracts §i -- "Overlay border color ``62``"):

* ``tiStyle``             -- rounded border, border foreground ``62``,
  padding ``(1, 2)``.
* ``tiTitleStyle``        -- foreground ``62``, bold, 1-row bottom margin.
* ``tiButtonStyle``       -- foreground ``7`` (light grey, unfocused button).
* ``tiFocusedButtonStyle`` -- background ``62`` / foreground ``0`` (inverted
  accent, focused button).
* ``tiDividerStyle``      -- foreground ``240`` (dark grey divider lines).

The ``" Enter "`` button label is preserved byte-for-byte.

Per the porting ground rules, public method names are exposed in idiomatic
``snake_case`` while preserving identical behaviour; the package-private helpers
mirror the Go ``unexported`` methods.
"""

from __future__ import annotations

from typing import Callable, List, Optional, Tuple

import lipgloss
import tea
from bubbles import textarea

from claude_squad.config import Profile

from claude_squad.ui.overlay.branch_picker import BranchPicker, new_branch_picker
from claude_squad.ui.overlay.profile_picker import ProfilePicker, NewProfilePicker

__all__ = [
    "TextInputOverlay",
    "NewTextInputOverlay",
    "NewTextInputOverlayWithBranchPicker",
    "new_text_input_overlay",
    "new_text_input_overlay_with_branch_picker",
]


# ---------------------------------------------------------------------------
# Package-level styles (mirror the Go ``var (...)`` block exactly).
#   62  -> overlay-family purple (border, title, focused-button background)
#    7  -> light grey (unfocused button foreground)
#    0  -> black (focused-button foreground, on the purple background)
#  240  -> dark grey (divider lines)
# ---------------------------------------------------------------------------

# var tiStyle = lipgloss.NewStyle().Border(lipgloss.RoundedBorder()).
#     BorderForeground(lipgloss.Color("62")).Padding(1, 2)
tiStyle = (
    lipgloss.NewStyle()
    .border(lipgloss.RoundedBorder())
    .border_foreground(lipgloss.Color("62"))
    .padding(1, 2)
)

# var tiTitleStyle = lipgloss.NewStyle().Foreground(lipgloss.Color("62")).
#     Bold(true).MarginBottom(1)
tiTitleStyle = (
    lipgloss.NewStyle()
    .foreground(lipgloss.Color("62"))
    .bold(True)
    .margin_bottom(1)
)

# var tiButtonStyle = lipgloss.NewStyle().Foreground(lipgloss.Color("7"))
tiButtonStyle = lipgloss.NewStyle().foreground(lipgloss.Color("7"))

# var tiFocusedButtonStyle = lipgloss.NewStyle().
#     Background(lipgloss.Color("62")).Foreground(lipgloss.Color("0"))
tiFocusedButtonStyle = (
    lipgloss.NewStyle()
    .background(lipgloss.Color("62"))
    .foreground(lipgloss.Color("0"))
)

# var tiDividerStyle = lipgloss.NewStyle().Foreground(lipgloss.Color("240"))
tiDividerStyle = lipgloss.NewStyle().foreground(lipgloss.Color("240"))


def newTextarea(initialValue: str) -> "textarea.Textarea":
    """Create and configure a :class:`bubbles.textarea.Textarea`.

    Mirrors the Go ``newTextarea`` helper exactly:

    1. ``textarea.New()``
    2. ``SetValue(initialValue)``
    3. ``Focus()``
    4. ``ShowLineNumbers = False``
    5. ``Prompt = ""``
    6. ``FocusedStyle.CursorLine = lipgloss.NewStyle()`` (blank style -- no
       cursor-line highlight)
    7. ``CharLimit = 0`` (unlimited)
    8. ``MaxHeight = 0`` (no max height)
    """
    ti = textarea.new()
    ti.set_value(initialValue)
    ti.focus()
    ti.show_line_numbers = False
    ti.prompt = ""
    ti.focused_style.cursor_line = lipgloss.NewStyle()
    ti.char_limit = 0
    ti.max_height = 0
    return ti


# snake_case alias for the package-private helper.
new_textarea = newTextarea


class TextInputOverlay:
    """A modal text-input overlay with optional profile/branch pickers."""

    def __init__(
        self,
        *,
        textarea: "textarea.Textarea",
        title: str,
        num_stops: int,
        profile_picker: Optional[ProfilePicker] = None,
        branch_picker: Optional[BranchPicker] = None,
    ) -> None:
        # Mirror the Go struct fields. Internal sub-component references use
        # the Go private-field names; the exported fields keep their Go
        # spelling for drop-in access (Title, FocusIndex, Submitted, ...).
        self.textarea = textarea
        self.Title: str = title
        self.FocusIndex: int = 0  # index into focusable stops
        self.Submitted: bool = False
        self.Canceled: bool = False
        self.OnSubmit: Optional[Callable[[], None]] = None
        self.width: int = 0
        self.height: int = 0
        self.profilePicker: Optional[ProfilePicker] = profile_picker
        self.branchPicker: Optional[BranchPicker] = branch_picker
        self.numStops: int = num_stops  # total number of focus stops

    # ------------------------------------------------------------------
    # Geometry
    # ------------------------------------------------------------------
    def SetSize(self, width: int, height: int) -> None:
        """Propagate the container size to the textarea and any pickers.

        The pickers receive ``width - 6`` to account for the border (1 each
        side) and padding (2 each side).
        """
        self.textarea.set_height(height)
        self.width = width
        self.height = height
        if self.branchPicker is not None:
            self.branchPicker.set_width(width - 6)
        if self.profilePicker is not None:
            self.profilePicker.SetWidth(width - 6)

    # ------------------------------------------------------------------
    # Bubbletea model interface (partial)
    # ------------------------------------------------------------------
    def Init(self) -> "tea.Cmd":
        """Return ``textarea.Blink`` (the cursor-blink command)."""
        return textarea_blink()

    def View(self) -> str:
        """Render the model's view (delegates to :meth:`Render`)."""
        return self.Render()

    # ------------------------------------------------------------------
    # Focus-stop predicates (package-private; mirror Go unexported methods)
    # ------------------------------------------------------------------
    def isProfilePicker(self) -> bool:
        """Return ``True`` if focus is on the profile picker."""
        return (
            self.profilePicker is not None
            and self.profilePicker.HasMultiple()
            and self.FocusIndex == 0
        )

    def isTextarea(self) -> bool:
        """Return ``True`` if focus is on the textarea."""
        if self.profilePicker is not None and self.profilePicker.HasMultiple():
            return self.FocusIndex == 1
        return self.FocusIndex == 0

    def isEnterButton(self) -> bool:
        """Return ``True`` if focus is on the enter button (always last stop)."""
        return self.FocusIndex == self.numStops - 1

    def isBranchPicker(self) -> bool:
        """Return ``True`` if focus is on the branch picker."""
        if self.branchPicker is None:
            return False
        if self.profilePicker is not None and self.profilePicker.HasMultiple():
            return self.FocusIndex == 2
        return self.FocusIndex == 1

    # ------------------------------------------------------------------
    # Focus management (package-private)
    # ------------------------------------------------------------------
    def setFocusIndex(self, i: int) -> None:
        """Set the focus index and sync sub-component focus state."""
        self.FocusIndex = i
        self.updateFocusState()

    def updateFocusState(self) -> None:
        """Synchronise the textarea/branchPicker/profilePicker focus state."""
        if self.isTextarea():
            self.textarea.focus()
        else:
            self.textarea.blur()
        if self.branchPicker is not None:
            if self.isBranchPicker():
                self.branchPicker.focus()
            else:
                self.branchPicker.blur()
        if self.profilePicker is not None:
            if self.isProfilePicker():
                self.profilePicker.Focus()
            else:
                self.profilePicker.Blur()

    # ------------------------------------------------------------------
    # Key handling
    # ------------------------------------------------------------------
    def HandleKeyPress(self, msg: "tea.KeyMsg") -> Tuple[bool, bool]:
        """Process a key press and update state.

        Returns ``(should_close, branch_filter_changed)``.  Mirrors the Go
        ``switch msg.Type`` exactly.
        """
        t = msg.type
        if t == tea.KeyType.TAB:
            self.setFocusIndex((self.FocusIndex + 1) % self.numStops)
            return False, False
        if t == tea.KeyType.SHIFT_TAB:
            self.setFocusIndex(
                (self.FocusIndex - 1 + self.numStops) % self.numStops
            )
            return False, False
        if t == tea.KeyType.ESC:
            self.Canceled = True
            return True, False
        if t == tea.KeyType.ENTER:
            if self.isEnterButton():
                self.Submitted = True
                if self.OnSubmit is not None:
                    self.OnSubmit()
                return True, False
            if self.isBranchPicker():
                # Enter on branch picker = advance to enter button
                self.setFocusIndex(self.numStops - 1)
                return False, False
            if self.isProfilePicker():
                # Enter on profile picker = advance to textarea
                self.setFocusIndex(self.FocusIndex + 1)
                return False, False
            # Send enter to textarea
            if self.isTextarea():
                self.textarea, _ = self.textarea.update(msg)
            return False, False
        # default
        if self.isTextarea():
            self.textarea, _ = self.textarea.update(msg)
            return False, False
        if self.isProfilePicker():
            if t == tea.KeyType.LEFT or t == tea.KeyType.RIGHT:
                self.profilePicker.HandleKeyPress(msg)
            return False, False
        if self.isBranchPicker():
            _, filter_changed = self.branchPicker.handle_key_press(msg)
            return False, filter_changed
        return False, False

    # ------------------------------------------------------------------
    # Accessors
    # ------------------------------------------------------------------
    def GetValue(self) -> str:
        """Return the current value of the text input."""
        return self.textarea.value()

    def GetSelectedBranch(self) -> str:
        """Return the selected branch name from the branch picker.

        Returns the empty string if no branch picker is present or the
        "New branch" option is selected.
        """
        if self.branchPicker is None:
            return ""
        return self.branchPicker.get_selected_branch()

    def GetSelectedProgram(self) -> str:
        """Return the program string from the selected profile.

        Returns the empty string if no profile picker is present.
        """
        if self.profilePicker is None:
            return ""
        return self.profilePicker.GetSelectedProfile().program

    def BranchFilterVersion(self) -> int:
        """Return the current filter version from the branch picker (0 if none)."""
        if self.branchPicker is None:
            return 0
        return self.branchPicker.get_filter_version()

    def BranchFilter(self) -> str:
        """Return the current filter text from the branch picker ("" if none)."""
        if self.branchPicker is None:
            return ""
        return self.branchPicker.get_filter()

    def SetBranchResults(self, branches: List[str], version: int) -> None:
        """Update the branch picker with search results.

        ``version`` must match the picker's current filter version to be
        accepted (prevents stale updates).  No-op if no branch picker.
        """
        if self.branchPicker is None:
            return
        self.branchPicker.set_results(branches, version)

    def IsSubmitted(self) -> bool:
        """Return whether the form was submitted."""
        return self.Submitted

    def IsCanceled(self) -> bool:
        """Return whether the form was canceled."""
        return self.Canceled

    def SetOnSubmit(self, on_submit: Optional[Callable[[], None]]) -> None:
        """Set a callback function for form submission."""
        self.OnSubmit = on_submit

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------
    def Render(self) -> str:
        """Render the text input overlay as an ANSI-styled, bordered string.

        Element order (when all present): profile picker -> divider -> title
        -> textarea -> divider -> branch picker -> divider -> enter button.
        """
        # Inner content width (accounting for padding and borders).
        inner_width = self.width - 6
        if inner_width < 1:
            inner_width = 1

        # Set textarea width to fit within the overlay.
        self.textarea.set_width(inner_width)

        # Build a horizontal divider line.
        divider = tiDividerStyle.render("─" * inner_width)

        # Build the view.
        content = ""

        # Render profile picker if present, above the prompt.
        if self.profilePicker is not None:
            content += self.profilePicker.Render() + "\n\n"
            content += divider + "\n\n"

        content += tiTitleStyle.render(self.Title) + "\n"
        content += self.textarea.view() + "\n\n"

        # Render branch picker if present, with dividers.
        if self.branchPicker is not None:
            content += divider + "\n\n"
            content += self.branchPicker.render() + "\n\n"

        content += divider + "\n\n"

        # Render enter button with appropriate style.
        enter_button = " Enter "
        if self.isEnterButton():
            enter_button = tiFocusedButtonStyle.render(enter_button)
        else:
            enter_button = tiButtonStyle.render(enter_button)
        content += enter_button

        return tiStyle.render(content)

    # ------------------------------------------------------------------
    # snake_case aliases (idiomatic Python; identical behaviour).
    # ------------------------------------------------------------------
    set_size = SetSize
    init = Init
    view = View
    is_profile_picker = isProfilePicker
    is_textarea = isTextarea
    is_enter_button = isEnterButton
    is_branch_picker = isBranchPicker
    set_focus_index = setFocusIndex
    update_focus_state = updateFocusState
    handle_key_press = HandleKeyPress
    get_value = GetValue
    get_selected_branch = GetSelectedBranch
    get_selected_program = GetSelectedProgram
    branch_filter_version = BranchFilterVersion
    branch_filter = BranchFilter
    set_branch_results = SetBranchResults
    is_submitted = IsSubmitted
    is_canceled = IsCanceled
    set_on_submit = SetOnSubmit
    render = Render


def textarea_blink() -> "tea.Cmd":
    """Return the ``textarea.Blink`` cursor-blink command."""
    return textarea.blink


def NewTextInputOverlay(title: str, initialValue: str) -> TextInputOverlay:
    """Create a text input overlay with the given title and initial value.

    ``numStops == 2`` (textarea + enter button); no pickers.
    """
    ti = newTextarea(initialValue)
    return TextInputOverlay(
        textarea=ti,
        title=title,
        num_stops=2,  # textarea + enter button
    )


def NewTextInputOverlayWithBranchPicker(
    title: str,
    initialValue: str,
    profiles: List[Profile],
) -> TextInputOverlay:
    """Create a text input overlay that includes a branch picker.

    A :class:`ProfilePicker` is included only when ``profiles`` is non-empty.
    ``numStops`` is 3 (textarea + branch picker + enter button) or 4 (profile
    picker + textarea + branch picker + enter button) when the profile picker
    has multiple entries.  Initial focus state is synced via
    :meth:`updateFocusState`.
    """
    ti = newTextarea(initialValue)
    bp = new_branch_picker()

    pp: Optional[ProfilePicker] = None
    if len(profiles) > 0:
        pp = NewProfilePicker(profiles)

    num_stops = 3  # textarea + branch picker + enter button
    if pp is not None and pp.HasMultiple():
        num_stops = 4  # profile picker + textarea + branch picker + enter button

    overlay = TextInputOverlay(
        textarea=ti,
        title=title,
        profile_picker=pp,
        branch_picker=bp,
        num_stops=num_stops,
    )
    overlay.updateFocusState()
    return overlay


# snake_case aliases for the constructors.
new_text_input_overlay = NewTextInputOverlay
new_text_input_overlay_with_branch_picker = NewTextInputOverlayWithBranchPicker
