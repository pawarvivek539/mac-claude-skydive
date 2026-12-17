"""Optional voice lock: obey only the enrolled owner's voice (SpeechBrain ECAPA).

Off until you enroll. Everything stays on this Mac:
    pip install -r requirements-voice.txt
    python speaker.py enroll     # read some lines aloud for 45 s; saves your voiceprint
    python speaker.py test       # say something for 3 s; prints your match score
    python speaker.py remove     # delete the voiceprint (turns the lock off)

Tuning: VOICE_MATCH=0.25 is the cutoff (lower = more forgiving). VOICE_LOCK=0 or
--no-voice-lock turns the lock off without deleting the voiceprint.
"""

from __future__ import annotations

import os
import sys
import time
import wave
from pathlib import Path

import numpy as np

SR = 16_000
DIR = Path.home() / ".mac-voice-agent" / "voiceprint"
PRINT_PATH = DIR / "owner.npy"
ENROLL_WAV = DIR / "enroll.wav"
THRESHOLD = float(os.environ.get("VOICE_MATCH", "0.25"))
ENROLL_SECONDS = 45

READ_ALOUD = """\
Hey Claude, this is my voice, and I'd like you to learn it.
Open Chrome and search for the weather this weekend.
Pause the music, and show me the files on my Desktop.
The quick brown fox jumps over the lazy dog near the riverbank.
Draw a cat in the drawing app, then color it orange.
Claude, stop this task and listen. Now start again.
Read me the first line of my latest email, but don't send anything.
(Keep going in your normal voice: count to twenty, or describe your day.)"""


def _load_wav(p: Path) -> np.ndarray:
    with wave.open(str(p)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768


def _save_wav(p: Path, x: np.ndarray) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype(np.int16).tobytes())


class SpeakerGate:
    def __init__(self) -> None:
        import torch
        from speechbrain.inference.speaker import EncoderClassifier
        self._torch = torch
        self._enc = EncoderClassifier.from_hparams(
            source="speechbrain/spkrec-ecapa-voxceleb",
            savedir=str(DIR / "ecapa"),
            run_opts={"device": "cpu"})
        self.owner = np.load(PRINT_PATH) if PRINT_PATH.exists() else None

    def embed(self, audio: np.ndarray) -> np.ndarray:
        with self._torch.no_grad():
            e = self._enc.encode_batch(self._torch.from_numpy(audio[None].astype(np.float32)))
        v = e.squeeze().cpu().numpy()
        return v / (np.linalg.norm(v) + 1e-9)

    def enroll(self, wav: Path = ENROLL_WAV) -> int:
        x = _load_wav(wav)
        win, hop = 3 * SR, int(1.5 * SR)
        embs = [self.embed(x[i:i + win]) for i in range(0, max(1, len(x) - win), hop)
                if np.sqrt(np.mean(x[i:i + win] ** 2)) > 0.004]
        if len(embs) < 5:
            raise SystemExit("✗ Too little speech in the recording. Speak up, closer to the mic, and retry.")
        v = np.mean(embs, axis=0)
        self.owner = v / np.linalg.norm(v)
        PRINT_PATH.parent.mkdir(parents=True, exist_ok=True)
        np.save(PRINT_PATH, self.owner)
        return len(embs)

    def score(self, audio: np.ndarray) -> float:
        if self.owner is None:
            return 1.0
        return float(self.embed(audio) @ self.owner)

    def is_owner(self, audio: np.ndarray) -> tuple[bool, float]:
        s = self.score(audio)
        return s >= THRESHOLD, s


def _record(seconds: float) -> np.ndarray:
    import sounddevice as sd
    x = sd.rec(int(seconds * SR), samplerate=SR, channels=1, dtype="float32")
    for left in range(int(seconds), 0, -1):
        print(f"\r  recording… {left:2d}s left ", end="", flush=True)
        time.sleep(1)
    sd.wait()
    print("\r  recording… done        ")
    return x[:, 0]


def main(argv: list[str]) -> None:
    cmd = argv[1] if len(argv) > 1 else "help"
    if cmd == "enroll":
        print("Read these lines aloud in your normal voice, at your usual distance from the Mac:\n")
        print(READ_ALOUD, "\n")
        input(f"Press Return to start the {ENROLL_SECONDS}-second recording… ")
        x = _record(ENROLL_SECONDS)
        if np.sqrt(np.mean(x ** 2)) < 0.003:
            raise SystemExit("✗ Only silence was recorded. Check the Microphone permission for your terminal.")
        _save_wav(ENROLL_WAV, x)
        n = SpeakerGate().enroll()
        print(f"✓ Voiceprint saved ({n} samples) to {PRINT_PATH}. The voice lock is on from the next start.")
        print("  Check it with: python speaker.py test")
    elif cmd == "test":
        g = SpeakerGate()
        if g.owner is None:
            raise SystemExit("No voiceprint yet. Run: python speaker.py enroll")
        input("Press Return, then say a command for 3 seconds… ")
        s = g.score(_record(3))
        verdict = "accepted" if s >= THRESHOLD else "REJECTED (try VOICE_MATCH lower, or re-enroll)"
        print(f"match {s:.2f}, cutoff {THRESHOLD:.2f}: {verdict}. Other voices usually score below 0.15.")
    elif cmd == "remove":
        PRINT_PATH.unlink(missing_ok=True)
        ENROLL_WAV.unlink(missing_ok=True)
        print("Voiceprint deleted; the voice lock is off from the next start.")
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv)
