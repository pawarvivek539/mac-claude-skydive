"""Shared safety checks: which commands need a yes from the user, and the confirm dialog."""

from __future__ import annotations

import os
import re
import subprocess

RISKY_SHELL = re.compile(
    r"\b(rm|rmdir|sudo|dd|mkfs|diskutil|shutdown|reboot|halt|kill|killall|pkill|chmod|chown|"
    r"launchctl|csrutil|security|git\s+push|git\s+reset|defaults\s+delete|mv|trash)\b"
    r"|curl[^|]*\|\s*(sh|bash|zsh)|>\s*/(?!dev/null)|\bdelete\b|\bsend\b"
)
RISKY_SCRIPT = re.compile(r"\b(delete|send|empty trash|do shell script|shut down|restart|log out)\b", re.I)


def ask_user(question: str) -> bool:
    """Native confirm dialog; Cancel is the default and the timeout answer."""
    q = question.replace("\\", "\\\\").replace('"', '\\"')[:400]
    script = (f'display dialog "{q}" with title "Voice agent" '
              f'buttons {{"Cancel", "Allow"}} default button "Cancel" giving up after 45')
    if os.environ.get("VOICE_AGENT_AUTODENY"):  # tests only: answer Cancel without a dialog
        return False
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    return r.returncode == 0 and "button returned:Allow" in r.stdout


def needs_confirm(command: str) -> bool:
    return bool(RISKY_SHELL.search(command) or ("osascript" in command and RISKY_SCRIPT.search(command)))
