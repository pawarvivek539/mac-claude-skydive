# Mac Claude Skydive: hands-free voice control for your Mac, powered by Claude

[![CI](https://github.com/pawarvivek539/mac-claude-skydive/actions/workflows/ci.yml/badge.svg)](https://github.com/pawarvivek539/mac-claude-skydive/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
![macOS on Apple Silicon](https://img.shields.io/badge/macOS-Apple%20Silicon-black?logo=apple)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue?logo=python&logoColor=white)
![Runs on Claude Code](https://img.shields.io/badge/runs%20on-Claude%20Code-D97757)

**Talk to your Mac and it does the work.** Mac Claude Skydive is a free, open-source voice assistant and AI agent for macOS. Say what you want and it opens apps, clicks, types, fills in forms, draws and writes code for you, then speaks a one-line reply. Speech to text runs on your Mac (Whisper on Apple Silicon through MLX), and by default it runs on your Claude Code login, so you need no API key.

<p align="center"><img src="docs/demo.gif" width="800" alt="Mac Claude Skydive demo: a spoken command makes Claude draw a cat in a paint app, draw and label a neuron diagram, and write binary search in VS Code"></p>

<p align="center"><a href="https://github.com/pawarvivek539/mac-claude-skydive/releases/download/v1.0.0/Mac_Claude_Skydive_Demo.mp4"><img src="docs/demo-thumbnail.jpg" width="800" alt="Watch the full 68-second demo video of Mac Claude Skydive"></a><br><sub>▶️ Click the thumbnail to watch the full 68-second demo video</sub></p>

<p align="center"><b>Spoken commands, zero keystrokes:</b> draw a cat, play a song on YouTube, explain a neuron with a diagram, write code in VS Code, draft an email (it asks before sending).<br>
<a href="https://pawarvivek539.github.io/mac-claude-skydive/">Website</a> · <a href="#setup-once">Setup</a> · <a href="SETUP_PROMPT.md">One-prompt setup</a> · <a href="#faq">FAQ</a></p>

Just say what you want, or hold **Right Option (⌥)** to talk. It moves between apps on its own, and it works in any app, not only ones with an API.

> Unofficial hobby project. Not affiliated with, or endorsed by, Anthropic or OpenAI.

## What you can say

- "Open Safari and search for flights to Goa next Friday"
- "Draw a cat in Paintbrush"
- "Explain what a neuron is, with a diagram"
- "Open VS Code and write binary search in Python"
- "Draft an email to my team about tomorrow's demo" (it never sends without your OK)
- "Where's the Wi-Fi setting?" (it circles the button on screen instead of clicking it)

## Controls

| Control | What it does |
|---|---|
| Just talk (hands-free, on by default) | Everything you say is a command; it acts when you stop speaking. Filler ("hmm", "okay") and looping music transcripts are ignored. |
| Say **"Claude, …"** while it's working | Drop the current task and do the new one. Anything else said mid-task is ignored, except pause and stop. |
| Say **pause** | Mid-task: stop the task and listen for your next instruction. Idle: stop listening (also "pause for a bit", "don't listen"). |
| Say **start** (on its own) | Wake it after an idle pause. |
| Say **stop** | Cancel the current task. |
| Say **"Stop (this work and listen), …"** while it's working | Cancel the task and run the new instruction right away ("stop, open Notes"). "Hold on, …" works too. |
| Hold Right ⌥ | Talk. Release to send. |
| Hold Right ⌥ while it's working | Interrupt it and give a new instruction ("no, use Chrome"). |
| Esc Esc | Stop. |
| Say "reset" | Forget the conversation and start fresh. |
| Mouse into a screen corner | Hard-stops the current mouse or keyboard action. |
| Ctrl+C | Quit. |

## On-screen overlay

A transparent layer on top of every app shows what the agent is doing. It never takes keyboard focus or blocks your clicks. It's also hidden from the agent's own screenshots, so Claude never confuses its drawings with your apps.

- **Status bar** at the top of the screen. It shows a colored dot plus what's happening: Listening… (red), your words while it thinks (purple), each action as it runs ("Typing “weather Pune”", "Running open -a Safari") (blue), and the spoken reply (green).
- **Glowing border** around the screen while the agent is in control.
- **Click ripple and ring** wherever it clicks, drags or scrolls.
- **Drawings that teach.** Ask "where's the Wi-Fi setting?" or "show me how to make a pivot table". Claude circles the button, draws arrows, boxes regions and labels steps, instead of doing the task for you. You can also ask for a color ("circle it in green"). Drawings stay for about 20 seconds and clear when you give the next command.

Turn it off with `--no-overlay`.

## Wake word, memory and drawing

- **Wake word.** `run.sh` starts with `--handsfree --no-wake-word`. To only react to sentences that start with "Claude", remove `--no-wake-word` from `run.sh` (follow-ups within 20 s of a reply then need no wake word). `./run.sh --start-paused` starts asleep until you say "start".
- **Memory.** The conversation survives restarts for 2 hours (`~/.mac-voice-agent/last_session.json`). Say "reset" to start fresh.
- **Drawing by hand.** Ask it to draw and it uses real pencil strokes (mouse drags), not pasted images, and colors shapes in with dense strokes instead of a leaky paint bucket. It works in any paint app; [Paintbrush](https://paintbrush.sourceforge.io) (`brew install --cask paintbrush`) gives the smoothest results.

## Optional: obey only your voice

With the mic always on, videos, music and other people can sound like commands. The voice lock fixes that: once you enroll your voice, speech that doesn't match it is dropped before it's transcribed. It's off until you set it up, and the voiceprint never leaves your Mac.

```
.venv/bin/pip install -r requirements-voice.txt   # once; adds PyTorch (~1 GB)
.venv/bin/python speaker.py enroll                # read the lines shown, 45 s
.venv/bin/python speaker.py test                  # say something; shows your match score
```

Then restart `./run.sh`; it prints `🔒 Voice lock on`. Ignored speech shows in the log as `not your voice, match 0.12`.

| Setting | What it does |
|---|---|
| `VOICE_MATCH=0.2 ./run.sh` | Cutoff, default 0.25. Your voice usually scores 0.5 to 0.9 and other voices below 0.15; lower it if it ignores you. |
| `./run.sh --no-voice-lock` (or `VOICE_LOCK=0`) | Obey any voice for this run, keeping the voiceprint. |
| `.venv/bin/python speaker.py enroll` | Re-enroll, for example with a new mic or room. |
| `.venv/bin/python speaker.py remove` | Delete the voiceprint; the lock is off. |

Enroll at your usual distance from the Mac, in the room you use it in. The voiceprint and recording are stored in `~/.mac-voice-agent/voiceprint/`.

## How it connects to Claude

By default the agent runs on **the Claude Code login you already have**, so you need no API key. It keeps one headless Claude Code session running and sends each command into it. That session gets only the agent's Mac tools, the Bash tool, and a short voice-agent prompt. Your own Claude Code settings, plugins, MCP servers and CLAUDE.md files stay out of it. Usage counts against your Claude Code plan.

| Backend | Use when | Flag |
|---|---|---|
| Claude Code login | You use Claude Code (Pro, Max, Team or Enterprise). This is the default. | `--backend claude-code` |
| Anthropic API key | You have an API key and want fast mode and the native computer-use tool | `--backend api` |

## Requirements

- macOS on Apple Silicon (M1 or later). Speech to text uses MLX.
- Python 3.11 or later
- [Claude Code](https://claude.com/claude-code) CLI, signed in (or an `ANTHROPIC_API_KEY` for the API backend)
- About 2 GB of free disk space for the Whisper speech model

## Fastest setup: let Claude Code do it

If you already use Claude Code, paste the prompt from [SETUP_PROMPT.md](SETUP_PROMPT.md) into it. Claude Code checks your Mac, clones the repo, installs everything, runs the tests and walks you through the four permissions.

## Setup (once)

0. **Install** (or paste [SETUP_PROMPT.md](SETUP_PROMPT.md) into Claude Code to have it do steps 0–3 for you). `git clone https://github.com/pawarvivek539/mac-claude-skydive && cd mac-claude-skydive && ./setup.sh`
1. **Claude Code signed in.** If `claude` works in your terminal, you're set. The API backend needs `ANTHROPIC_API_KEY` instead.
2. **Permissions.** Open System Settings → Privacy & Security and allow the app you run the agent from (Terminal.app is recommended) under each of these: **Microphone**, **Screen Recording**, **Accessibility** and **Input Monitoring**. Then quit and reopen that app.
3. **Run it.** `./run.sh`. The first run downloads the speech model (about 1.6 GB, once).

## Options

```
./run.sh --text            # type commands instead of speaking
./run.sh --model sonnet    # Claude Code backend: pick a model (default: your Claude Code default)
./run.sh --backend api     # use an Anthropic API key instead of your Claude Code login
./run.sh --no-fast         # API backend: standard speed, half the price, slower
./run.sh --effort medium   # more careful on hard multi-step tasks
./run.sh --lang auto       # detect the spoken language (Hindi and others)
./run.sh --ptt cmd_r       # use Right ⌘ as the talk key
./run.sh --mute            # don't speak replies
./run.sh --no-overlay      # no status bar, ripples or drawings
./run.sh --no-voice-lock   # obey any voice even if you enrolled yours (see "Optional: obey only your voice")
```

## Why it's fast

- **Speech to text runs on your Mac.** Whisper large-v3-turbo runs on Apple Silicon through MLX. A short command takes well under a second.
- **Commands before clicks.** The agent prefers shell and AppleScript (the Bash tool with the Claude Code backend; `run_shell` and `run_applescript` with the API backend), for example `open -a Safari`, AppleScript for tabs and Notes, and `mdfind` to search files. Each of these is much faster than finding a button on screen and clicking it. It falls back to screenshots and clicks only for what scripts can't reach.
- **Low effort by default,** so Claude takes fewer, more decisive steps. With the API backend, Claude Opus 5.5 also runs in fast mode (`speed="fast"`, up to about 2.5× faster output) and switches to standard speed on its own if fast mode hits its rate limit.
- **One warm session.** The Claude Code backend starts once, so a command doesn't wait about 2 s for startup. Its action tools take `screenshot_after`, so Claude can act and look in one round trip.
- **Small screenshots, several actions per turn.** Screenshots are 1280-px JPEGs, about 80 KB each. One model turn can carry several actions (click, type, Return).
- **Lean context.** With the API backend, prompt caching covers the tools, the system prompt and the history, and the API clears old screenshots on its side.

## Safety

- **Confirm dialog.** Before anything irreversible or outward-facing (send, post, submit, delete), the agent shows a native dialog. Cancel is the default button and also the answer if you don't respond.
- **Risky commands.** Shell commands like `rm`, `mv`, `kill`, `git push` and pipe-to-shell need your OK, and so do AppleScripts that delete, send or run shell commands. With the Claude Code backend, a hook shows the dialog; `sudo`, `dd`, `diskutil`, `shutdown` and `reboot` are blocked outright.
- **Money and passwords.** The agent never moves money or buys anything. It stops and asks you to enter passwords and 2FA codes yourself.
- **Privacy.** Screenshots of your screen (and a webcam photo, if you ask for one) are sent to Claude to decide the next step. Close windows with anything sensitive before you start.
- **Your real Mac.** The agent works on your actual computer, not a sandbox. Watch it on anything important. Text on web pages and in emails can try to steer it.

## Costs

- **Claude Code backend:** usage comes out of your Claude Code plan's limits, with no separate bill.
- **API backend:** each step sends a screenshot (about 1,400 image tokens) plus the history, with most of it served from cache. Fast mode costs 2× the standard Opus 5.5 rates ($8 / $40 per million input / output tokens vs $4 / $20). Use `--no-fast` to halve that.

## Troubleshooting

- **It can't hear you, or clicks do nothing.** Re-check Microphone, Accessibility, Input Monitoring and Screen Recording for the app you launched it from, then quit and reopen that app.
- **`.venv/bin/python: no such file`.** Run `./setup.sh` first.
- **`claude: command not found`.** Install Claude Code, or use `--backend api`.
- **Try it without a mic.** Run `./run.sh --text` to type commands instead.

## Files

- `SETUP_PROMPT.md`: a single prompt to paste into Claude Code that does the whole setup for you
- `setup.sh`: one-time install (checks requirements, creates .venv, installs dependencies)

- `main.py`: talk key, Esc-Esc stop, interrupt handling, permission check
- `speaker.py`: optional voice lock (enroll, test or remove your voiceprint)
- `voice.py`: microphone recording, mlx-whisper speech to text, spoken replies with `say`
- `cc_brain.py`: Claude Code backend (one warm headless session; resumes after an interrupt)
- `mac_mcp.py`: MCP server with the Mac tools that Claude Code calls (screenshot, click, type, annotate…)
- `confirm_hook.py`: Claude Code hook that shows the confirm dialog for risky shell commands
- `brain.py`: API backend (agent loop, native computer-use tool, fallbacks)
- `safety.py`: which commands need a yes, and the dialog
- `overlay.py`: the overlay window (a separate process, so it can't freeze the agent)
- `overlay_client.py`: sends drawing commands to the overlay
- `computer.py`: screenshots, coordinate scaling (Retina → screenshot → points), mouse and keyboard

## Tests

```
.venv/bin/python -m pip install pytest && .venv/bin/python -m pytest -q tests
```

The smoke tests need no mic, screen or Claude. CI runs them on every push.

## FAQ

**Is it free?**
The code is free and open source (MIT). With the default backend it runs on your Claude Code login, so its usage counts against your Claude Code plan (Pro, Max, Team or Enterprise), with no separate bill. The optional API backend bills your Anthropic API key instead.

**Do I need an Anthropic API key?**
No. The default backend uses the Claude Code CLI you're already signed in to. An API key is only needed for `--backend api`.

**Does it work on Intel Macs or Windows?**
No. It needs macOS on Apple Silicon (M1 or later), because speech to text runs on the Mac through MLX.

**Is my voice sent to the cloud?**
No audio leaves your Mac: Whisper transcribes it locally. The transcribed text and screenshots of your screen are sent to Claude to decide each step. The optional voiceprint for the voice lock is stored only on your Mac.

**Will it react to YouTube, music or other people talking?**
Filler words and looping music transcripts are ignored. For full protection, enroll your voice once (about 45 s) and it drops any speech that doesn't match you. See [Optional: obey only your voice](#optional-obey-only-your-voice).

**Will it send emails or delete files without asking?**
No. Anything irreversible or outward-facing (send, post, submit, delete) shows a native confirm dialog first, with Cancel as the default. See [Safety](#safety).

**Does it understand languages other than English?**
Yes. Run `./run.sh --lang auto` to detect the spoken language (Hindi and others).

**How is it different from Siri or macOS Voice Control?**
Voice Control makes you name each click and keystroke. This agent takes a goal ("write binary search in VS Code"), plans the steps itself and carries them out across any app, using shell commands and AppleScript where it can and screen clicks where it must.

**Can I try it without a microphone?**
Yes: `./run.sh --text` lets you type commands instead.

## License

MIT. See [LICENSE](LICENSE).
