"""Claude Code PreToolUse hook for Bash: risky commands need a click on Allow.

Reads the hook JSON on stdin. Safe commands pass through untouched (no output).
Risky ones get a native dialog; the answer becomes allow or deny.
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from safety import ask_user, needs_confirm  # noqa: E402


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except json.JSONDecodeError:
        return
    command = (data.get("tool_input") or {}).get("command") or ""
    if not needs_confirm(command):
        return
    allowed = ask_user(f"Run this command?\n\n{command[:300]}")
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "allow" if allowed else "deny",
        "permissionDecisionReason": "User approved in dialog" if allowed
        else "User clicked Cancel on the confirm dialog. Do not retry; ask them what to do.",
    }}))


if __name__ == "__main__":
    main()
