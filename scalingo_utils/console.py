"""Messages to the user, and cleanup of untrusted text before it is shown."""

import sys

from .rules import TERMINAL_CONTROL

PROGRAM = "scalingo-utils"


def note(message: str) -> None:
    """Report progress or an error on stderr; stdout is for results."""
    print(f"{PROGRAM}: {message}", file=sys.stderr)


def printable(text: str) -> str:
    """Drop escape sequences and control characters other than tab and
    newline, so that text from Scalingo cannot drive the terminal."""
    return TERMINAL_CONTROL.sub("", text)
