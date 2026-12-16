"""Talks to overlay.py. Every call is fire-and-forget: if the overlay is off or has
died, the agent keeps working without it.

Overlay(enabled)      starts the overlay process and owns it (main.py).
Overlay.connect(path) joins a running overlay over its Unix socket (the MCP tool server).
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading


class Overlay:
    def __init__(self, enabled: bool = True) -> None:
        self._lock = threading.Lock()
        self._p: subprocess.Popen | None = None
        self._sock: socket.socket | None = None
        self.sock_path = os.path.join(tempfile.gettempdir(), f"mac-voice-agent-{os.getpid()}.sock")
        if enabled:
            script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "overlay.py")
            try:
                self._p = subprocess.Popen([sys.executable, "-u", script], stdin=subprocess.PIPE,
                                           stdout=subprocess.DEVNULL, text=True,
                                           env={**os.environ, "OVERLAY_SOCK": self.sock_path})
            except OSError as e:
                print(f"[overlay disabled: {e}]")

    @classmethod
    def connect(cls, path: str | None) -> "Overlay":
        self = cls(enabled=False)
        if path:
            try:
                s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                s.connect(path)
                self._sock = s
            except OSError:
                pass
        return self

    def send(self, **msg) -> None:
        line = json.dumps(msg) + "\n"
        with self._lock:
            try:
                if self._sock is not None:
                    self._sock.sendall(line.encode())
                elif self._p is not None and self._p.poll() is None:
                    self._p.stdin.write(line)
                    self._p.stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                self._p = self._sock = None

    def status(self, state: str, text: str | None = None) -> None:
        self.send(op="status", state=state, **({"text": text} if text is not None else {}))

    def click(self, x: float, y: float) -> None:
        self.send(op="click", x=x, y=y)

    def point(self, x: float, y: float) -> None:
        self.send(op="point", x=x, y=y)

    def annotate(self, shapes: list[dict], seconds: int = 20, clear: bool = True) -> None:
        self.send(op="annotate", shapes=shapes, seconds=seconds, clear=clear)

    def clear(self) -> None:
        self.send(op="clear")

    def end(self) -> None:
        self.send(op="end")

    def close(self) -> None:
        self.send(op="quit")


def shapes_to_logical(comp, shapes) -> list[dict]:
    """Validate shapes given in screenshot pixels and convert them to overlay points.
    Raises ValueError with a message the model can act on."""
    if not isinstance(shapes, list):
        raise ValueError("shapes must be a list")
    k = comp.logical_w / comp.shot_w
    out = []
    for sh in shapes[:12]:
        if not isinstance(sh, dict):
            raise ValueError(f"each shape must be an object, got {sh!r}")
        kind = sh.get("type")
        if kind not in ("circle", "arrow", "box", "text"):
            raise ValueError(f"unknown shape type {kind!r}")
        try:
            x, y = comp.to_logical([sh["x"], sh["y"]])
            d = {"type": kind, "x": x, "y": y, "color": sh.get("color", "yellow"),
                 "text": str(sh.get("text", ""))[:80]}
            if kind in ("arrow", "box"):
                d["x2"], d["y2"] = comp.to_logical([sh["x2"], sh["y2"]])
            if kind == "circle":
                d["r"] = max(8.0, min(float(sh.get("radius", 30)), 400.0)) * k
        except KeyError as e:
            raise ValueError(f"{kind} needs field {e}") from None
        except Exception as e:  # ActionError from bad coordinates
            raise ValueError(str(e)) from None
        out.append(d)
    return out
