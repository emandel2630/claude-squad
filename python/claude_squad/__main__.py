"""Enable ``python -m claude_squad`` to run the CLI.

Delegates to :func:`claude_squad.main.main`, mirroring the Go binary's entry
point. The exit code is propagated to the process.
"""

from __future__ import annotations

import sys

from claude_squad.main import main

if __name__ == "__main__":
    sys.exit(main())
