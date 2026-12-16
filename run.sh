#!/bin/zsh
# Launch the voice agent. Run from Terminal.app (it needs Mic, Screen Recording, Accessibility, Input Monitoring).
cd "${0:A:h}"
exec .venv/bin/python main.py --handsfree --no-wake-word "$@"
