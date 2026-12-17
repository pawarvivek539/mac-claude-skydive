"""Voice-controlled Mac agent.

Hold Right Option (⌥) and speak; release to send. Holding it again while the agent
works interrupts it and redirects it. Press Esc twice quickly to stop. Ctrl+C quits.
"""

from __future__ import annotations

import argparse
import queue
import os
import re
import sys
import threading
import time

INTERRUPT_RE = (r"^\W*(?:stop|hold on|hang on)\b"
                r"(?:\s+(?:this|the|that|your|what you'?re))?(?:\s+(?:work|task|it|that|this|doing))?"
                r"[\s,.!]*(?:and\s+)?(?:listen(?:\s+to\s+(?:me|my\s+\w+))?)?[\s,.!]*(.*)$")
PAUSE_WORDS = ("pause", "pod", "pods", "pots", "paz", "pawz", "paws", "pose", "pours", "pauses", "paused", "pass", "stop listening", "go to sleep", "sleep now", "pause listening", "pause for now")
START_WORDS = ("start listening", "wake up", "resume", "start")
# Hands-free acts only on sentences that start with a wake word ("Claude, open Safari"),
# plus follow-ups within FOLLOWUP seconds after the agent last spoke. Whisper often
# writes "Claude" as "cloud", so common mishearings count too. ("hey"/"okay" are stripped first.)
WAKE_WORDS = ("claude", "claudes", "cloud", "clouds", "claud", "clod", "clawed", "clyde", "computer")
FOLLOWUP = 20.0  # measured from when the user STARTS speaking
RESET_WORDS = {"reset", "new task", "start over", "clear", "forget that"}


def check_permissions() -> bool:
    ok = True
    try:
        import numpy as np
        import sounddevice as sd
        sample = sd.rec(int(0.25 * 16000), samplerate=16000, channels=1, dtype="float32", blocking=True)
        if not np.any(sample):
            print("✗ Microphone: only silence (permission denied for this terminal app?). "
                  "System Settings → Privacy & Security → Microphone.")
            ok = False
    except Exception as e:
        print(f"✗ Microphone: can't open an input device ({e}).")
        ok = False
    try:
        import Quartz
        if not Quartz.CGPreflightScreenCaptureAccess():
            Quartz.CGRequestScreenCaptureAccess()
            print("✗ Screen Recording: not allowed for this terminal app (System Settings → Privacy & Security).")
            ok = False
    except Exception as e:
        print(f"? Screen Recording check failed: {e}")
    try:
        import ApplicationServices as AS
        if not AS.AXIsProcessTrustedWithOptions({AS.kAXTrustedCheckOptionPrompt: True}):
            print("✗ Accessibility: not allowed for this terminal app (needed to click and type).")
            ok = False
    except Exception as e:
        print(f"? Accessibility check failed: {e}")
    return ok


def main() -> None:
    ap = argparse.ArgumentParser(description="Voice-controlled Mac agent (Claude computer use)")
    ap.add_argument("--start-paused", action="store_true", help="hands-free: start paused (say 'start')")
    ap.add_argument("--text", action="store_true", help="type commands instead of speaking")
    ap.add_argument("--backend", default="claude-code", choices=["claude-code", "api"],
                    help="claude-code: your Claude Code login, no API key (default). api: Anthropic API key")
    ap.add_argument("--model", default=None, help="claude-code backend: model alias, e.g. opus or sonnet")
    ap.add_argument("--effort", default="low", choices=["low", "medium", "high", "xhigh", "max"])
    ap.add_argument("--no-fast", action="store_true", help="api backend: standard speed (half the price of fast mode)")
    ap.add_argument("--whisper", default="mlx-community/whisper-large-v3-turbo",
                    help="mlx-whisper model (smaller/faster: mlx-community/whisper-small-mlx)")
    ap.add_argument("--lang", default="en", help="speech language code, or 'auto' to detect")
    ap.add_argument("--ptt", default="alt_r", help="push-to-talk key name from pynput Key (alt_r, cmd_r, f5...)")
    ap.add_argument("--no-wake-word", action="store_true",
                    help="hands-free: act on everything heard, not only sentences starting with 'Claude'")
    ap.add_argument("--handsfree", action="store_true",
                    help="always listening: say 'pause' to stop listening, 'start' to resume")
    ap.add_argument("--mute", action="store_true", help="don't speak replies")
    ap.add_argument("--no-voice-lock", action="store_true",
                    help="hands-free: obey any voice even if a voiceprint is enrolled (see speaker.py)")
    ap.add_argument("--no-overlay", action="store_true", help="no on-screen status, ripples or drawings")
    args = ap.parse_args()

    if not check_permissions():
        print("Grant the permissions above, quit and reopen the terminal app, then run again.")
        sys.exit(1)

    from computer import Computer
    from overlay_client import Overlay
    from voice import Speaker

    overlay = Overlay(enabled=not args.no_overlay)
    speaker = Speaker(enabled=not args.mute)

    def say(text: str, state: str = "done") -> None:
        speaker.say(text)
        overlay.status(state, text)

    comp = Computer()
    if args.backend == "api":
        from brain import Agent
        agent = Agent(comp, say, effort=args.effort, fast=not args.no_fast, overlay=overlay)
        backend_info = f"API · {agent.model} · fast mode {'on' if agent.fast else 'off'}"
    else:
        from cc_brain import ClaudeCodeAgent
        agent = ClaudeCodeAgent(say, overlay, (comp.shot_w, comp.shot_h), effort=args.effort, model=args.model)
        backend_info = f"Claude Code login · model {args.model or 'your default'}"
    abort = threading.Event()
    commands: queue.Queue[str] = queue.Queue()
    worker: threading.Thread | None = None

    def busy() -> bool:
        return worker is not None and worker.is_alive()

    pending: queue.Queue[str] = queue.Queue()  # hands-free commands heard while busy

    def work(cmd: str) -> None:
        t0 = time.time()
        try:
            agent.run(cmd, abort)
        except Exception as e:
            say(f"Error: {type(e).__name__}", "error")
            print(e)
        finally:
            overlay.end()
        print(f"\n[done in {time.time() - t0:.1f}s]")
        if not abort.is_set() and not pending.empty():
            commands.put(pending.get())

    # ---- input: keyboard listener (voice) or stdin (text) -------------------
    if args.text:
        def read_stdin():
            for line in sys.stdin:
                if line.strip():
                    if busy():
                        abort.set()
                    commands.put(line.strip())
        threading.Thread(target=read_stdin, daemon=True).start()
        print("Type a command and press Return. Ctrl+C quits.")
    else:
        from pynput import keyboard
        from voice import Recorder, Transcriber, chime

        ptt = getattr(keyboard.Key, args.ptt)
        print("Loading speech model (first run downloads it)…")
        transcriber = Transcriber(args.whisper, None if args.lang == "auto" else args.lang)
        transcriber.warmup()
        recorder = Recorder()
        state = {"recording": False, "last_esc": 0.0}

        def handle_audio(audio):
            t0 = time.time()
            overlay.status("transcribing", "Transcribing…")
            text = transcriber.transcribe(audio)
            if text:
                print(f"\n🎙  {text}   ({time.time() - t0:.1f}s to transcribe)")
                overlay.status("thinking", f"“{text}”")
                commands.put(text)
            else:
                overlay.status("stopped", "Didn't catch that")

        def on_press(key, injected=False):
            if injected:
                return  # our own synthetic keystrokes
            if key == ptt and not state["recording"]:
                state["recording"] = True
                speaker.stop()
                if busy():
                    abort.set()  # barge in: stop current work, take the new instruction
                recorder.start()
                chime("Tink")
                overlay.status("listening", "Listening…")
            elif key == keyboard.Key.esc:
                now = time.time()
                if now - state["last_esc"] < 0.6 and busy():
                    abort.set()
                    say("Stopped.", "stopped")
                state["last_esc"] = now

        def on_release(key, injected=False):
            if injected or key != ptt or not state["recording"]:
                return
            state["recording"] = False
            audio = recorder.stop()
            chime("Pop")
            threading.Thread(target=handle_audio, args=(audio,), daemon=True).start()

        keyboard.Listener(on_press=on_press, on_release=on_release).start()

        if args.handsfree:
            from voice import HandsFree
            hf = {"paused": args.start_paused, "last_spoke": 0.0, "utt_start": 0.0,
                  "ignored": [], "last_hint": 0.0, "hints": 0, "hinting": False, "hint_end": 0.0}
            HINT_PAIR = 30.0      # two ignored utterances this close together -> hint
            HINT_COOLDOWN = 120.0  # at most one hint per 2 minutes
            HINT_MAX = 3          # then stay quiet until the wake word is used again

            def muted() -> bool:
                if speaker.speaking():
                    if not hf["hinting"]:  # the hint must NOT open the follow-up window
                        hf["last_spoke"] = time.time()  # follow-up window starts when the reply ends
                    return True
                if hf["hinting"]:
                    hf["hint_end"] = time.time()  # user may already be talking over the hint
                hf["hinting"] = False
                return state["recording"]

            def maybe_hint():
                now = time.time()
                hf["ignored"] = [t for t in hf["ignored"] if now - t < HINT_PAIR] + [now]
                if (len(hf["ignored"]) >= 2 and now - hf["last_hint"] > HINT_COOLDOWN
                        and hf["hints"] < HINT_MAX):
                    hf["ignored"].clear()
                    hf["last_hint"] = now
                    hf["hints"] += 1
                    hf["hinting"] = True
                    say("Say Claude first.")

            FILLER = ("okay ", "ok ", "hey ", "please ", "now ")
            FILLER_ONLY = {"hmm", "hm", "mm", "uh", "um", "ah", "oh", "okay", "ok", "yeah", "yes", "no",
                           "so", "and", "but", "that", "this", "right", "huh", "hey", "the", "i", "it",
                           "is", "a", "well", "like", "got", "ha", "haha"}
            REDIRECT = ("no ", "wait", "actually", "instead", "hold on")

            def words(text):
                w = re.sub(r"[^\w\s']", " ", text.lower())
                w = " ".join(w.split())
                for f in FILLER:  # "okay pause" == "pause"
                    if w.startswith(f):
                        w = w[len(f):]
                return w

            # Optional voice lock: only once a voiceprint is enrolled (python speaker.py enroll).
            gate = None
            if not args.no_voice_lock and os.environ.get("VOICE_LOCK", "1") != "0":
                from speaker import PRINT_PATH
                if PRINT_PATH.exists():
                    try:
                        from speaker import SpeakerGate
                        gate = SpeakerGate()
                        print("🔒 Voice lock on: only your enrolled voice is obeyed.", flush=True)
                    except ImportError:
                        print("✗ Voice lock needs: pip install -r requirements-voice.txt "
                              "(running without it).", flush=True)
                    except Exception as e:  # never block the agent on this
                        print(f"✗ Voice lock unavailable ({e}); running without it.", flush=True)

            def on_utterance(audio):
                if gate is not None:
                    try:
                        ok, score = gate.is_owner(audio)
                    except Exception as e:  # a failed check must not kill the listener
                        print(f"\n·  (voice check failed: {e}; letting it through)")
                        ok, score = True, 1.0
                    if not ok:
                        print(f"\n·  (ignored: not your voice, match {score:.2f})")
                        return
                text = transcriber.transcribe(audio)
                if not text:
                    if not hf["paused"]:
                        overlay.status("done", "Say “Claude, …”")
                    return
                w = words(text)
                # Whisper loops on music/noise ("I was a good one, I was a good one, ...").
                toks = w.split()
                if len(toks) >= 12 and len(set(toks)) / len(toks) < 0.35:
                    print(f"\n·  (ignored repetitive transcript) {text[:80]}…")
                    return
                # Filler on its own ("hmm", "uh", "okay", "that") is never a command.
                if len(w.split()) <= 2 and set(w.split()) <= FILLER_ONLY:
                    print(f"\n·  (ignored filler) {text}")
                    return
                if hf["paused"]:
                    # Only a bare "start" wakes it: lyrics/chatter that merely begin with a
                    # start-like word must not slip a command through while paused.
                    wake = next((s for s in START_WORDS if w == s), None)
                    if wake is None and len(w.split()) <= 3 and re.search(
                            r"\b(start|resume|wake up)\b", w):  # "okay start", "start now", "start it"
                        print(f"\n🎙  {text}  (wake)")
                        hf["paused"] = False
                        chime("Tink")
                        say("I'm listening.")
                        return
                    if wake is None:
                        print(f"\n·  (ignored while paused) {text}")
                        return  # everything else is ignored while paused
                    print(f"\n🎙  {text}  (wake)")
                    hf["paused"] = False
                    chime("Tink")
                    rest = text.split(None, len(wake.split()))[len(wake.split()):]  # "start, open Safari"
                    rest = rest[0].strip(" ,.") if rest else ""
                    if len(rest.split()) < 2:
                        say("I'm listening.")
                        return
                    text, w = rest, words(rest)
                if busy():
                    # The user asked: listen only after the task is done. While working,
                    # only "stop"/"pause" (with or without "Claude") get through.
                    head, _, tail = w.partition(" ")
                    w2 = tail if head in WAKE_WORDS and tail else w
                    said_claude = re.search(r"\b(?:claude|claud|clawed|clyde)\b", text, re.I)
                    if w2 not in PAUSE_WORDS + ("stop", "cancel", "never mind") and not said_claude:
                        # "Stop this work and listen to my prompt. Open Notes." mid-task:
                        # drop the task; whatever follows the stop phrase is the new command.
                        mi = re.match(INTERRUPT_RE, text, re.I | re.S)
                        if not mi:
                            print(f"\n·  (ignored while working) {text}")
                            return
                        abort.set()
                        chime("Pop")
                        rest = mi.group(1).strip(" ,.")
                        if len(words(rest).split()) < 2:
                            say("Stopped. I'm listening.", "stopped")
                            return
                        text, w = rest, words(rest)
                    if said_claude and w2 not in PAUSE_WORDS + ("stop", "cancel", "never mind"):
                        # "Claude" mid-task: drop the current task right there and take
                        # what follows as the new command (bare "Claude" = just listen).
                        abort.set()
                        chime("Pop")
                if not args.no_wake_word:
                    woke = next((k for k in WAKE_WORDS if w == k or w.startswith(k + " ")), None)
                    if not woke:
                        # "...background talk... Hey Claude, open X": a greeted wake word
                        # anywhere in the utterance counts; the command is what follows it.
                        m = re.search(r"\b(?:hey|ok|okay|hi)[\s,]+(?:%s)\b[\s,.!?]*(.*)"
                                      % "|".join(WAKE_WORDS), text, re.I | re.S)
                        if not m:
                            # "...so Claude, open that": plain "Claude" anywhere; take the LAST
                            # mention. Lookalike real words (cloud, computer, clod) only count
                            # at the start, so ordinary talk doesn't trigger it.
                            # Plain "Claude" anywhere; "cloud" (Whisper's usual mishearing) only
                            # when the sentence also has a command verb. The command is the WHOLE
                            # utterance minus the wake word ("open YouTube, Claude, and play X").
                            name = r"\b(?:claude|claud|clawed|clyde)\b"
                            verbs = (r"\b(?:open|play|draw|search|close|show|go|delete|make|create|"
                                     r"write|type|click|explain|find|tell|take|start|stop|pause|"
                                     r"render|paint|color|colour|put|move|scroll|read|send)\b")
                            if not re.search(name, text, re.I) and re.search(verbs, text, re.I):
                                name = r"\bcloud\b"
                            m = None
                            if re.search(name, text, re.I):
                                whole = re.sub(r"[\s,]*" + name + r"[\s,.!?]*", " ", text, flags=re.I)
                                m = re.match(r"(.*)", whole.strip(" ,.") , re.S)
                        if m:
                            hf["hints"], hf["ignored"] = 0, []
                            text = m.group(1).strip(" ,.")
                            w = words(text)
                            if not w or w in ("so", "and", "yeah", "okay", "ok", "um", "uh", "hmm", "please"):
                                chime("Tink")
                                say("Yes?")
                                return
                            woke = "greeted"
                    if woke == "greeted":
                        pass
                    elif woke:
                        hf["hints"], hf["ignored"] = 0, []
                        toks = text.split()
                        i = next((n for n, t in enumerate(toks) if words(t).startswith(woke)), None)
                        text = " ".join(toks[i + 1:]).strip(" ,.") if i is not None else ""
                        w = words(text)
                        if not w:
                            chime("Tink")
                            say("Yes?")  # opens the follow-up window
                            return
                    elif (hf["utt_start"] - hf["last_spoke"] > FOLLOWUP
                          and not (0 <= hf["utt_start"] - hf["hint_end"] < 0.6)  # answered the hint;
                          # its start (the "Claude") was lost while the mic was muted
                          and w not in PAUSE_WORDS + START_WORDS + ("stop", "cancel", "never mind")):
                        print(f"\n·  (ignored, no wake word) {text}")
                        maybe_hint()
                        return
                if w in START_WORDS:  # already awake: answer locally, no model call
                    say("I'm listening.")
                    return
                def short_pause(s):
                    t = s.split()
                    return bool(t) and (s in PAUSE_WORDS or re.match(r"pause (for|a bit|now|please)\b", s)
                                        or (len(t) <= 3 and t[0] in ("pause", "pod", "pods", "pots", "pot",
                                                                      "paws", "pose", "paz", "pawz", "pours")))
                # "Yeah, I sent it. Pots for now." -> the last sentence alone is a pause.
                last = words(([p for p in re.split(r"[.!?]+", text) if p.strip()] or [text])[-1])
                if (short_pause(w) or short_pause(last)
                        or w.split()[-1] in ("pause", "pod", "pots")  # "...noise... pause"
                        # "don't listen" only as a short phrase: "...if others talk, don't
                        # listen to them" inside a longer request is not a pause.
                        or (len(w.split()) <= 5 and re.search(r"\b(don'?t|do not|stop) listen", w))):
                    # bare "pause", "pause for a bit", "don't listen"; "pause the video" is a command
                    if busy():
                        # Mid-task "pause" = stop the work right there and listen for the
                        # next instruction (the reply opens the 20 s no-wake-word window).
                        abort.set()
                        chime("Pop")
                        say("Paused. I'm listening.", "stopped")
                        return
                    print(f"\n🎙  {text}  (pause)")
                    hf["paused"] = True  # idle "pause" = stop listening until "start"
                    chime("Pop")
                    say("Paused. Say start when you need me.", "stopped")
                    return
                if w in ("stop", "cancel", "never mind"):
                    if busy():
                        abort.set()
                        say("Stopped.", "stopped")
                    return
                print(f"\n🎙  {text}")
                overlay.status("thinking", f"“{text}”")
                commands.put(text)

            def speech_start():
                hf["utt_start"] = time.time()
                if not hf["paused"]:
                    overlay.status("listening", "Listening…")

            listener = HandsFree(on_utterance, mute=muted, silence=1.5)
            listener.on_speech_start = speech_start
            threading.Thread(target=listener.run, daemon=True).start()
            print("Hands-free on. Start a command with 'Claude', e.g. 'Claude, open Safari'. "
                  f"Follow-ups started within {FOLLOWUP:.0f}s of a reply need no wake word. "
                  "'stop' cancels; 'pause' / 'start' turn listening off and on."
                  if not args.no_wake_word else
                  "Hands-free on: just talk. Say 'pause' to stop listening and 'start' to resume.")
        print(f"Ready. Hold {args.ptt} and speak; release to send. Esc Esc stops. Ctrl+C quits.")

    print(f"{backend_info} · effort {args.effort}")

    # ---- main loop: one command at a time; a new one interrupts the old ----
    try:
        while True:
            cmd = commands.get()
            if busy():
                abort.set()
                worker.join()
            abort.clear()
            overlay.clear()  # drawings from the last command go away
            if cmd.lower().strip(" .!?") in RESET_WORDS:
                agent.reset()
                say("Okay, fresh start.")
                continue
            if args.text:
                overlay.status("thinking", f"“{cmd}”")
            worker = threading.Thread(target=work, args=(cmd,), daemon=True)
            worker.start()
    except KeyboardInterrupt:
        abort.set()
        if hasattr(agent, "close"):
            agent.close()
        overlay.close()
        print("\nBye.")


if __name__ == "__main__":
    main()
