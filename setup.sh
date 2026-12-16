#!/bin/zsh
# One-time setup: checks requirements, creates .venv and installs dependencies.
set -e
cd "${0:A:h}"
[[ "$(uname -s)" == "Darwin" && "$(uname -m)" == "arm64" ]] || { echo "Needs macOS on Apple Silicon (M1 or later)."; exit 1; }
PY=${PYTHON:-python3}
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || { echo "Needs Python 3.11+ (try: brew install python@3.12, then PYTHON=python3.12 ./setup.sh)."; exit 1; }
command -v claude >/dev/null || echo "Note: the Claude Code CLI isn't installed. You need it for the default backend (or use --backend api with ANTHROPIC_API_KEY)."
"$PY" -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
echo "Done. Next: grant permissions (see README), then run ./run.sh"
