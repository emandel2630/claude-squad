"""UI constants for claude-squad.

Port of ``ui/consts.go``. Contains :data:`FallBackText`, the centered ASCII-art
banner spelling "CLAUDE" / "SQUAD".

The banner is preserved byte-for-byte from the Go source. The box-drawing /
full-block glyphs rely on wide-character width math handled by lipgloss
(``join_vertical`` pads/centers each line to the widest line across both
blocks), so the literal content must not be altered.
"""

from lipgloss import Center, join_vertical

# Mirror of Go's `lipgloss.JoinVertical(lipgloss.Center, `...`, `...`)`.
#
# Each Go backtick (raw-string) argument begins with a newline immediately after
# the opening backtick and ends with a trailing newline before the closing
# backtick. The triple-quoted literals below reproduce that exactly: a leading
# "\n", the art lines, then a trailing "\n".
FallBackText = join_vertical(
    Center,
    """
░█████╗░██╗░░░░░░█████╗░██╗░░░██╗██████╗░███████╗
██╔══██╗██║░░░░░██╔══██╗██║░░░██║██╔══██╗██╔════╝
██║░░╚═╝██║░░░░░███████║██║░░░██║██║░░██║█████╗░░
██║░░██╗██║░░░░░██╔══██║██║░░░██║██║░░██║██╔══╝░░
╚█████╔╝███████╗██║░░██║╚██████╔╝██████╔╝███████╗
░╚════╝░╚══════╝╚═╝░░╚═╝░╚═════╝░╚═════╝░╚══════╝
""",
    """
░██████╗░██████╗░██╗░░░██╗░█████╗░██████╗░
██╔════╝██╔═══██╗██║░░░██║██╔══██╗██╔══██╗
╚█████╗░██║██╗██║██║░░░██║███████║██║░░██║
░╚═══██╗╚██████╔╝██║░░░██║██╔══██║██║░░██║
██████╔╝░╚═██╔═╝░╚██████╔╝██║░░██║██████╔╝
""",
)
