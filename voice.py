"""Microphone capture, on-device speech-to-text (mlx-whisper), and spoken replies."""

from __future__ import annotations

import re
import subprocess
import threading

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16_000
MIN_SECONDS = 0.35   # shorter than this is an accidental tap
MIN_RMS = 0.004      # quieter than this is silence; Whisper hallucinates "Thank you." on it

# Whisper's stock outputs on near-silence
_HALLUCINATIONS = {"", "you", "thank you", "thanks for watching", "bye", "."}


def chime(name: str) -> None:
    subprocess.Popen(["afplay", f"/System/Library/Sounds/{name}.aiff"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Recorder:
    def __init__(self) -> None:
        self._chunks: list[np.ndarray] = []
        self._lock = threading.Lock()
        self._stream: sd.InputStream | None = None

    def _cb(self, data, frames, t, status):
        with self._lock:
            self._chunks.append(data[:, 0].copy())

    def start(self) -> None:
        with self._lock:
            self._chunks = []
        self._stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1,
                                      dtype="float32", callback=self._cb)
        self._stream.start()

    def stop(self) -> np.ndarray:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
        with self._lock:
            return np.concatenate(self._chunks) if self._chunks else np.zeros(0, np.float32)


class Transcriber:
    def __init__(self, model: str, language: str | None) -> None:
        import mlx_whisper  # heavy import; keep it out of --text mode
        self._mlx = mlx_whisper
        self.model = model
        self.language = language

    def warmup(self) -> None:
        # First call downloads and compiles the model; do it before the user speaks.
        self.transcribe(np.zeros(SAMPLE_RATE, np.float32), force=True)

    def transcribe(self, audio: np.ndarray, force: bool = False) -> str:
        if not force:
            if audio.size < SAMPLE_RATE * MIN_SECONDS:
                return ""
            if float(np.sqrt(np.mean(audio ** 2))) < MIN_RMS:
                return ""
        opts = {"language": self.language} if self.language else {}
        out = self._mlx.transcribe(audio, path_or_hf_repo=self.model,
                                   condition_on_previous_text=False, **opts)
        text = (out.get("text") or "").strip()
        return "" if text.lower().strip(" .!?,") in _HALLUCINATIONS else text


class Speaker:
    def __init__(self, enabled: bool = True, rate: int = 215) -> None:
        self.enabled = enabled
        self.rate = rate
        self._proc: subprocess.Popen | None = None

    def speaking(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def stop(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()

    def say(self, text: str) -> None:
        print(f"\n🗣  {text}")
        if not self.enabled:
            return
        clean = re.sub(r"[`*_#>\[\]]", "", text)
        clean = re.sub(r"https?://\S+", "a link", clean)[:600]
        self.stop()
        self._proc = subprocess.Popen(["say", "-r", str(self.rate), clean],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x ** 2))) if x.size else 0.0


class HandsFree:
    """Always-on mic with simple energy-based voice activity detection.

    Calls on_utterance(audio) for each spoken phrase (ends after `silence` seconds
    of quiet). Audio is ignored while mute() returns True (e.g. while we're talking).
    """

    BLOCK = 480  # 30 ms

    def __init__(self, on_utterance, mute=lambda: False, threshold: float = 0.012,
                 silence: float = 1.0, max_seconds: float = 30.0) -> None:
        self.on_utterance = on_utterance
        self.mute = mute
        self.threshold = threshold
        self.silence_blocks = int(silence * SAMPLE_RATE / self.BLOCK)
        self.max_blocks = int(max_seconds * SAMPLE_RATE / self.BLOCK)
        self.on_speech_start = lambda: None

    def run(self) -> None:
        pre: list[np.ndarray] = []      # ~0.3 s pre-roll so the first word isn't clipped
        cur: list[np.ndarray] = []
        quiet = 0
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                            blocksize=self.BLOCK) as stream:
            while True:
                block, _ = stream.read(self.BLOCK)
                block = block[:, 0].copy()
                if self.mute():
                    pre, cur, quiet = [], [], 0
                    continue
                loud = _rms(block) > self.threshold
                if not cur:
                    pre = (pre + [block])[-10:]
                    if loud:
                        cur = pre + []
                        pre, quiet = [], 0
                        self.on_speech_start()
                    continue
                cur.append(block)
                quiet = 0 if loud else quiet + 1
                if quiet >= self.silence_blocks or len(cur) >= self.max_blocks:
                    audio = np.concatenate(cur)
                    cur, quiet = [], 0
                    self.on_utterance(audio)
