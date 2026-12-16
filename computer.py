"""Screen capture and mouse/keyboard control for the computer-use toolset.

Claude sees screenshots downscaled to SHOT_LONG_EDGE and answers in that pixel
space. Everything here converts between that space and macOS logical points
(what pyautogui uses). Retina capture is 2x points, so three spaces exist:
capture pixels -> screenshot pixels (sent to Claude) -> logical points (clicked).
"""

from __future__ import annotations

import base64
import io
import subprocess
import time

import mss
import pyautogui
from PIL import Image

SHOT_LONG_EDGE = 1280  # docs: 1280-wide is the accuracy sweet spot for desktops
JPEG_QUALITY = 70

pyautogui.PAUSE = 0.02  # default 0.1 s between calls is the main source of lag
pyautogui.FAILSAFE = True  # slam the mouse into a screen corner to kill an action

# xdotool-style names Claude emits -> pyautogui names on macOS
KEY_MAP = {
    "return": "enter", "enter": "enter", "kp_enter": "enter",
    "escape": "esc", "esc": "esc",
    "backspace": "backspace", "delete": "delete", "tab": "tab", "space": "space",
    "super": "command", "cmd": "command", "command": "command", "meta": "command", "win": "command",
    "alt": "option", "option": "option", "ctrl": "ctrl", "control": "ctrl", "shift": "shift",
    "up": "up", "down": "down", "left": "left", "right": "right",
    "page_up": "pageup", "pageup": "pageup", "prior": "pageup",
    "page_down": "pagedown", "pagedown": "pagedown", "next": "pagedown",
    "home": "home", "end": "end", "caps_lock": "capslock",
}


def _key(name: str) -> str:
    n = name.strip().lower()
    return KEY_MAP.get(n, n)


def _combo(text: str | None) -> list[str]:
    return [_key(k) for k in text.split("+")] if text else []


class ActionError(Exception):
    pass


class Computer:
    def __init__(self) -> None:
        self.logical_w, self.logical_h = pyautogui.size()
        scale = SHOT_LONG_EDGE / max(self.logical_w, self.logical_h)
        self.shot_w = round(self.logical_w * min(scale, 1.0))
        self.shot_h = round(self.logical_h * min(scale, 1.0))
        self._sct = mss.mss()
        self._last_capture: Image.Image | None = None

    # ---- coordinate spaces -------------------------------------------------
    def to_logical(self, xy) -> tuple[float, float]:
        if not (isinstance(xy, (list, tuple)) and len(xy) == 2):
            raise ActionError(f"coordinate must be [x, y], got {xy!r}")
        x = min(max(float(xy[0]), 0), self.shot_w - 1)
        y = min(max(float(xy[1]), 0), self.shot_h - 1)
        return x * self.logical_w / self.shot_w, y * self.logical_h / self.shot_h

    def to_shot(self, lx: float, ly: float) -> tuple[int, int]:
        return round(lx * self.shot_w / self.logical_w), round(ly * self.shot_h / self.logical_h)

    # ---- capture -----------------------------------------------------------
    def _capture(self) -> Image.Image:
        raw = self._sct.grab(self._sct.monitors[1])
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
        self._last_capture = img
        return img

    @staticmethod
    def _jpeg(img: Image.Image) -> bytes:
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=JPEG_QUALITY)
        return buf.getvalue()

    @classmethod
    def _encode(cls, img: Image.Image) -> dict:
        return {
            "type": "image",
            "source": {"type": "base64", "media_type": "image/jpeg",
                       "data": base64.b64encode(cls._jpeg(img)).decode()},
        }

    def screenshot_image(self) -> Image.Image:
        return self._capture().resize((self.shot_w, self.shot_h), Image.BILINEAR)

    def screenshot_block(self) -> dict:
        return self._encode(self.screenshot_image())

    def zoom_image(self, region) -> Image.Image:
        if not (isinstance(region, (list, tuple)) and len(region) == 4):
            raise ActionError(f"region must be [x0, y0, x1, y1], got {region!r}")
        full = self._capture()
        fx = full.width / self.shot_w
        fy = full.height / self.shot_h
        x0, y0, x1, y1 = (float(v) for v in region)
        box = (int(min(x0, x1) * fx), int(min(y0, y1) * fy), int(max(x0, x1) * fx), int(max(y0, y1) * fy))
        crop = full.crop(box)
        if crop.width < 2 or crop.height < 2:
            raise ActionError("zoom region is empty")
        k = min(1.0, SHOT_LONG_EDGE / max(crop.width, crop.height))
        if k < 1.0:
            crop = crop.resize((int(crop.width * k), int(crop.height * k)), Image.BILINEAR)
        return crop

    def zoom_block(self, region) -> dict:
        return self._encode(self.zoom_image(region))

    # ---- input helpers -----------------------------------------------------
    def _with_mods(self, mods: str | None, fn):
        keys = _combo(mods)
        for k in keys:
            pyautogui.keyDown(k)
        try:
            fn()
        finally:
            for k in reversed(keys):
                pyautogui.keyUp(k)

    def _click(self, inp: dict, button="left", clicks=1):
        def go():
            if inp.get("coordinate") is not None:
                x, y = self.to_logical(inp["coordinate"])
                pyautogui.click(x, y, clicks=clicks, interval=0.04, button=button)
            else:
                pyautogui.click(clicks=clicks, interval=0.04, button=button)
        self._with_mods(inp.get("text"), go)

    @staticmethod
    def _type(text: str):
        # Paste long or non-ASCII text: instant and Unicode-safe. Restore clipboard after.
        if len(text) <= 24 and text.isascii():
            pyautogui.write(text, interval=0)
            return
        old = subprocess.run(["pbpaste"], capture_output=True).stdout
        subprocess.run(["pbcopy"], input=text.encode(), check=True)
        pyautogui.hotkey("command", "v")
        time.sleep(0.15)
        subprocess.run(["pbcopy"], input=old)

    # ---- pencil strokes ----------------------------------------------------
    def stroke(self, points, step=3.0, delay=0.004) -> None:
        """Press, drag through every point (screenshot px), release: a real hand-drawn
        stroke. Posts Quartz drag events directly; pyautogui.moveTo sends plain
        mouse-moved events, which drawing apps ignore while the button is down."""
        import Quartz
        pts = [self.to_logical(p) for p in points]
        if len(pts) < 2:
            raise ActionError("a stroke needs at least 2 points")
        dense = [pts[0]]
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            n = max(1, int(((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5 / step))
            dense += [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n) for i in range(1, n + 1)]

        def post(kind, x, y):
            ev = Quartz.CGEventCreateMouseEvent(None, kind, (x, y), Quartz.kCGMouseButtonLeft)
            Quartz.CGEventPost(Quartz.kCGHIDEventTap, ev)

        post(Quartz.kCGEventMouseMoved, *dense[0])
        time.sleep(0.03)
        post(Quartz.kCGEventLeftMouseDown, *dense[0])
        time.sleep(0.03)
        for x, y in dense[1:]:
            post(Quartz.kCGEventLeftMouseDragged, x, y)
            time.sleep(delay)
        post(Quartz.kCGEventLeftMouseUp, *dense[-1])
        time.sleep(0.04)

    # ---- dispatcher --------------------------------------------------------
    def run(self, name: str, inp: dict, abort) -> list[dict]:
        """Execute one toolset member. Returns tool_result content blocks."""
        ok = [{"type": "text", "text": "OK"}]
        if name == "screenshot":
            return [self.screenshot_block()]
        if name == "zoom":
            return [self.zoom_block(inp.get("region"))]
        if name in ("left_click", "right_click", "middle_click"):
            self._click(inp, button=name.split("_")[0])
            return ok
        if name == "double_click":
            self._click(inp, clicks=2)
            return ok
        if name == "triple_click":
            self._click(inp, clicks=3)
            return ok
        if name == "mouse_move":
            pyautogui.moveTo(*self.to_logical(inp.get("coordinate")))
            return ok
        if name == "left_click_drag":
            sx, sy = self.to_logical(inp.get("start_coordinate"))
            ex, ey = self.to_logical(inp.get("coordinate"))
            def drag():
                pyautogui.moveTo(sx, sy)
                pyautogui.dragTo(ex, ey, duration=0.25, button="left")
            self._with_mods(inp.get("text"), drag)
            return ok
        if name == "left_mouse_down":
            pyautogui.mouseDown(button="left")
            return ok
        if name == "left_mouse_up":
            pyautogui.mouseUp(button="left")
            return ok
        if name == "cursor_position":
            x, y = self.to_shot(*pyautogui.position())
            return [{"type": "text", "text": f"X={x}, Y={y}"}]
        if name == "scroll":
            amount = int(inp.get("scroll_amount", 3)) * 4
            direction = inp.get("scroll_direction", "down")
            def scroll():
                if inp.get("coordinate") is not None:
                    pyautogui.moveTo(*self.to_logical(inp["coordinate"]))
                if direction in ("up", "down"):
                    pyautogui.scroll(amount if direction == "up" else -amount)
                else:
                    pyautogui.hscroll(amount if direction == "right" else -amount)
            self._with_mods(inp.get("text"), scroll)
            return ok
        if name == "type":
            text = inp.get("text")
            if not isinstance(text, str):
                raise ActionError("type needs a text string")
            self._type(text)
            return ok
        if name == "key":
            keys = _combo(inp.get("text"))
            if not keys:
                raise ActionError("key needs text such as 'Return' or 'super+t'")
            for _ in range(max(1, min(int(inp.get("repeat", 1)), 100))):
                if abort.is_set():
                    break
                pyautogui.hotkey(*keys, interval=0.02) if len(keys) > 1 else pyautogui.press(keys[0])
            return ok
        if name == "hold_key":
            keys = _combo(inp.get("text"))
            for k in keys:
                pyautogui.keyDown(k)
            try:
                abort.wait(min(float(inp.get("duration", 1)), 300))
            finally:
                for k in reversed(keys):
                    pyautogui.keyUp(k)
            return ok
        if name == "wait":
            abort.wait(min(float(inp.get("duration", 1)), 300))
            return ok
        raise ActionError(f"unsupported computer action: {name}")
