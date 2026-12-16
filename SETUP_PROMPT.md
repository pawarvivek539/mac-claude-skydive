# One-prompt setup with Claude Code

If you have [Claude Code](https://claude.com/claude-code), open it in your terminal and paste the prompt below. It installs and checks everything. Only the macOS privacy permissions need you to click, because macOS doesn't let any app grant those to itself.

```text
Set up the Mac Claude Skydive voice agent on this Mac for me, step by step, and tell me what you're doing as you go:

1. Check that this Mac uses Apple Silicon (`uname -m` should print arm64) and has at least 3 GB of free disk space. If either check fails, stop and explain why.
2. Check for Python 3.11 or later. If it's missing, and Homebrew is installed, ask me before running `brew install python@3.12`. Otherwise, tell me how to install Python.
3. Clone https://github.com/pawarvivek539/mac-claude-skydive into ~/mac-claude-skydive. If that folder already exists, run `git pull` in it instead.
4. In that folder, run `./setup.sh` (set PYTHON=python3.12 if that's the Python found in step 2). If it fails, read the error, fix the cause, and run it again.
5. Check that the `claude` CLI is installed and signed in by running `claude -p "say ok"`. If it isn't signed in, tell me to run `claude` and log in.
6. Run the smoke tests: `.venv/bin/python -m pip install pytest && .venv/bin/python -m pytest -q tests`.
7. Open each of these System Settings panes in turn. For each one, tell me to turn on Terminal, then wait for me to say done:
   - Microphone: open "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone"
   - Screen Recording: open "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"
   - Accessibility: open "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"
   - Input Monitoring: open "x-apple.systempreferences:com.apple.preference.security?Privacy_ListenEvent"
8. Tell me to quit and reopen Terminal, then run `cd ~/mac-claude-skydive && ./run.sh`. The first run downloads a 1.6 GB speech model.
9. Finish with a short summary of what passed and anything I still need to do.

Rules: don't use sudo. Don't change any settings beyond these steps. Ask me before installing anything with Homebrew.
```
