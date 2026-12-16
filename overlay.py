"""Transparent, click-through overlay drawn on top of every app (run as its own process).

Reads JSON lines on stdin from overlay_client.Overlay. Coordinates are macOS logical
points with a top-left origin (same as pyautogui). The window is excluded from screen
capture, so the agent's own screenshots never contain these drawings.

Ops:
  {"op":"status","state":"listening|transcribing|thinking|acting|done|stopped|error","text":"..."}
  {"op":"click","x":..,"y":..}      ripple + agent-cursor ring
  {"op":"point","x":..,"y":..}      agent-cursor ring only
  {"op":"annotate","shapes":[...],"seconds":20,"clear":true}
  {"op":"clear"}  {"op":"end"}  {"op":"quit"}
"""

from __future__ import annotations

import json
import math
import os
import socket
import sys
import threading
import time

import objc
from AppKit import (
    NSApplication, NSApplicationActivationPolicyAccessory, NSAttributedString,
    NSBackingStoreBuffered, NSBezierPath, NSColor, NSFont, NSFontAttributeName,
    NSForegroundColorAttributeName, NSGraphicsContext, NSScreen, NSShadow, NSView,
    NSWindow, NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorFullScreenAuxiliary, NSWindowCollectionBehaviorIgnoresCycle,
    NSWindowCollectionBehaviorStationary,
)
from Foundation import NSMakePoint, NSMakeRect, NSObject, NSTimer
from PyObjCTools import AppHelper

BORDERLESS = 0
SHARING_NONE = 0          # NSWindowSharingNone: invisible to screenshots / screen recording
LEVEL = 1000              # NSScreenSaverWindowLevel: above menus and full-screen apps

PALETTE = {
    "yellow": (1.00, 0.76, 0.10), "red": (1.00, 0.27, 0.27), "green": (0.20, 0.85, 0.45),
    "blue": (0.27, 0.58, 1.00), "purple": (0.66, 0.42, 1.00), "pink": (1.00, 0.40, 0.70),
    "white": (1.00, 1.00, 1.00),
}
STATE_COLOR = {
    "listening": "red", "transcribing": "yellow", "thinking": "purple", "acting": "blue",
    "done": "green", "stopped": "yellow", "error": "red", "idle": "white",
}
FADE_AFTER = {"done": 6.0, "stopped": 2.5, "error": 6.0, "idle": 0.0}


def rgba(name, a=1.0):
    r, g, b = PALETTE.get(name, PALETTE["yellow"])
    return NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, a)


def gray(v, a):
    return NSColor.colorWithSRGBRed_green_blue_alpha_(v, v, v, a)


class S:  # overlay state, touched only on the main thread
    pill_state = "idle"
    pill_text = ""
    pill_t = 0.0
    border = False
    border_t = 0.0
    ripples: list = []
    cursor = None      # [x, y, t, from_x, from_y]
    shapes: list = []


def ease(p):
    return 1 - (1 - min(max(p, 0.0), 1.0)) ** 3


def with_shadow(fn, blur=6.0, alpha=0.55):
    NSGraphicsContext.saveGraphicsState()
    sh = NSShadow.alloc().init()
    sh.setShadowColor_(gray(0, alpha))
    sh.setShadowBlurRadius_(blur)
    sh.setShadowOffset_((0, -1))
    sh.set()
    fn()
    NSGraphicsContext.restoreGraphicsState()


def text_str(text, size=15, alpha=1.0, weight=0.3):
    attrs = {NSFontAttributeName: NSFont.systemFontOfSize_weight_(size, weight),
             NSForegroundColorAttributeName: gray(1, alpha)}
    return NSAttributedString.alloc().initWithString_attributes_(text, attrs)


def chip(x, y, text, color, alpha, size=15, center=False):
    """Dark rounded label with a colored edge; (x, y) is its top-left (or top-center)."""
    s = text_str(text, size, alpha)
    w, h = s.size().width, s.size().height
    pw, ph = w + 22, h + 10
    if center:
        x -= pw / 2
    rect = NSMakeRect(x, y, pw, ph)
    path = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(rect, 8, 8)
    with_shadow(lambda: (gray(0.08, 0.88 * alpha).setFill(), path.fill()))
    rgba(color, alpha).setStroke()
    path.setLineWidth_(1.5)
    path.stroke()
    s.drawAtPoint_(NSMakePoint(x + 11, y + 5))


def fit(text, max_w, size=15):
    if text_str(text, size).size().width <= max_w:
        return text
    while len(text) > 8 and text_str("…" + text, size).size().width > max_w:
        text = text[max(1, len(text) // 12):]
    return "…" + text


class OverlayView(NSView):
    def isFlipped(self):
        return True  # top-left origin, like pyautogui

    def drawRect_(self, rect):
        now = time.time()
        W, H = self.bounds().size.width, self.bounds().size.height
        draw_border(now, W, H)
        draw_shapes(now)
        draw_ripples(now)
        draw_cursor(now)
        draw_pill(now, W)


def draw_border(now, W, H):
    if S.border:
        a = 0.55 + 0.25 * math.sin(now * 3.2)
    else:
        a = 0.8 * (1 - (now - S.border_t) / 0.5)
        if a <= 0:
            return
    color = STATE_COLOR.get(S.pill_state, "purple")
    if color in ("white", "green", "yellow", "red") and S.border:
        color = "purple"
    for width, alpha in ((14, 0.10), (7, 0.22), (3, 1.0)):
        path = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
            NSMakeRect(1.5, 1.5, W - 3, H - 3), 12, 12)
        path.setLineWidth_(width)
        rgba(color, a * alpha).setStroke()
        path.stroke()


def draw_pill(now, W):
    if not S.pill_text:
        return
    hold = FADE_AFTER.get(S.pill_state)
    alpha = 1.0
    if hold is not None:
        alpha = 1 - (now - S.pill_t - hold) / 0.5
        if alpha <= 0:
            return
        alpha = min(alpha, 1.0)
    text = fit(S.pill_text.replace("\n", " "), 700)
    s = text_str(text, 15, alpha)
    tw, th = s.size().width, s.size().height
    pw, ph = tw + 50, 38
    x, y = (W - pw) / 2, 40
    path = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(NSMakeRect(x, y, pw, ph), 19, 19)
    with_shadow(lambda: (gray(0.07, 0.86 * alpha).setFill(), path.fill()), blur=10)
    gray(1, 0.12 * alpha).setStroke()
    path.setLineWidth_(1)
    path.stroke()
    color = STATE_COLOR.get(S.pill_state, "white")
    r = 5.0
    if S.pill_state in ("listening", "thinking", "transcribing"):
        r = 4.5 + 1.8 * (0.5 + 0.5 * math.sin(now * 7))
    dot = NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(x + 21 - r, y + ph / 2 - r, 2 * r, 2 * r))
    rgba(color, alpha).setFill()
    dot.fill()
    s.drawAtPoint_(NSMakePoint(x + 35, y + (ph - th) / 2))


def draw_ripples(now):
    keep = []
    for x, y, t0 in S.ripples:
        p = (now - t0) / 0.55
        if p >= 1:
            continue
        keep.append((x, y, t0))
        r = 7 + 30 * ease(p)
        ring = NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(x - r, y - r, 2 * r, 2 * r))
        ring.setLineWidth_(3)
        rgba("blue", 1 - p).setStroke()
        ring.stroke()
    S.ripples = keep


def draw_cursor(now):
    if not S.cursor:
        return
    x, y, t, fx, fy = S.cursor
    age = now - t
    alpha = 1.0 if age < 1.8 else 1 - (age - 1.8) / 0.6
    if alpha <= 0:
        S.cursor = None
        return
    k = ease(age / 0.18)
    cx, cy = fx + (x - fx) * k, fy + (y - fy) * k
    r = 13
    oval = NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(cx - r, cy - r, 2 * r, 2 * r))
    rgba("blue", 0.18 * alpha).setFill()
    oval.fill()
    oval.setLineWidth_(2.5)
    with_shadow(lambda: (rgba("blue", alpha).setStroke(), oval.stroke()), blur=4)
    dot = NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(cx - 3, cy - 3, 6, 6))
    rgba("blue", alpha).setFill()
    dot.fill()


def draw_shapes(now):
    keep = []
    for sh in S.shapes:
        t0, ttl = sh["t0"], sh["ttl"]
        if now < t0:
            keep.append(sh)
            continue
        fade = 1.0 if now < t0 + ttl else 1 - (now - t0 - ttl) / 0.5
        if fade <= 0:
            continue
        keep.append(sh)
        p = ease((now - t0) / 0.4)
        color, kind = sh.get("color", "yellow"), sh["type"]
        x, y = sh["x"], sh["y"]
        label = sh.get("text", "")
        if kind == "circle":
            r = sh.get("r", 30)
            path = NSBezierPath.bezierPath()
            path.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_clockwise_(
                NSMakePoint(x, y), r, -90, -90 + 360 * p, False)
            path.setLineWidth_(4)
            path.setLineCapStyle_(1)
            with_shadow(lambda: (rgba(color, fade).setStroke(), path.stroke()))
            if label and p > 0.6:
                chip(x, y + r + 8, label, color, fade, center=True)
        elif kind == "arrow":
            x2, y2 = sh["x2"], sh["y2"]
            ex, ey = x + (x2 - x) * p, y + (y2 - y) * p
            path = NSBezierPath.bezierPath()
            path.moveToPoint_(NSMakePoint(x, y))
            path.lineToPoint_(NSMakePoint(ex, ey))
            ang = math.atan2(ey - y, ex - x)
            if p > 0.5:
                for d in (2.6, -2.6):
                    path.moveToPoint_(NSMakePoint(ex, ey))
                    path.lineToPoint_(NSMakePoint(ex + 18 * math.cos(ang + d), ey + 18 * math.sin(ang + d)))
            path.setLineWidth_(4)
            path.setLineCapStyle_(1)
            path.setLineJoinStyle_(1)
            with_shadow(lambda: (rgba(color, fade).setStroke(), path.stroke()))
            if label and p > 0.6:
                chip(x, y - 40 if y2 > y else y + 10, label, color, fade, center=True)
        elif kind == "box":
            x2, y2 = sh["x2"], sh["y2"]
            rect = NSMakeRect(min(x, x2), min(y, y2), abs(x2 - x), abs(y2 - y))
            path = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(rect, 8, 8)
            rgba(color, 0.12 * fade * p).setFill()
            path.fill()
            path.setLineWidth_(3.5)
            with_shadow(lambda: (rgba(color, fade * p).setStroke(), path.stroke()))
            if label and p > 0.6:
                chip(min(x, x2), max(y, y2) + 8, label, color, fade)
        elif kind == "text":
            chip(x, y, label or "•", color, fade * p, size=16)
    S.shapes = keep


def animating(now) -> bool:
    return bool(
        S.border or now - S.border_t < 0.6 or S.ripples or S.cursor or S.shapes
        or (S.pill_text and (FADE_AFTER.get(S.pill_state) is None
                             or now - S.pill_t < FADE_AFTER[S.pill_state] + 0.6))
    )


def handle(msg: dict, view) -> None:
    now = time.time()
    op = msg.get("op")
    if op == "status":
        S.pill_state = msg.get("state", "idle")
        S.pill_text = msg.get("text", S.pill_text) or ""
        S.pill_t = now
        on = S.pill_state in ("thinking", "acting")
        if S.border and not on:
            S.border_t = now
        S.border = on
    elif op == "end":
        if S.border:
            S.border_t = now
        S.border = False
        if S.pill_state in ("thinking", "acting", "listening", "transcribing"):
            S.pill_state, S.pill_t = "idle", now
    elif op in ("click", "point"):
        x, y = float(msg["x"]), float(msg["y"])
        if S.cursor:
            age = now - S.cursor[2]
            k = ease(age / 0.18)
            fx = S.cursor[3] + (S.cursor[0] - S.cursor[3]) * k
            fy = S.cursor[4] + (S.cursor[1] - S.cursor[4]) * k
        else:
            fx, fy = x, y
        S.cursor = [x, y, now, fx, fy]
        if op == "click":
            S.ripples.append((x, y, now))
    elif op == "annotate":
        if msg.get("clear", True):
            S.shapes = []
        ttl = float(msg.get("seconds", 20))
        for i, sh in enumerate(msg.get("shapes", [])):
            S.shapes.append({**sh, "t0": now + 0.15 * i, "ttl": ttl})
    elif op == "clear":
        S.shapes = []
    elif op == "quit":
        AppHelper.stopEventLoop()
        return
    view.setNeedsDisplay_(True)


class Ticker(NSObject):
    def initWithView_(self, view):
        self = objc.super(Ticker, self).init()
        self.view = view
        self.was_animating = False
        return self

    def tick_(self, _timer):
        now = time.time()
        a = animating(now)
        if a or self.was_animating:  # one extra frame clears the last drawing
            self.view.setNeedsDisplay_(True)
        self.was_animating = a


def main() -> None:
    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)  # no Dock icon, never steals focus
    frame = NSScreen.mainScreen().frame()
    win = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        frame, BORDERLESS, NSBackingStoreBuffered, False)
    win.setOpaque_(False)
    win.setBackgroundColor_(NSColor.clearColor())
    win.setHasShadow_(False)
    win.setIgnoresMouseEvents_(True)
    win.setLevel_(LEVEL)
    # OVERLAY_CAPTURABLE=1 is for testing only: lets screenshots see the overlay.
    win.setSharingType_(1 if os.environ.get("OVERLAY_CAPTURABLE") else SHARING_NONE)
    win.setCollectionBehavior_(
        NSWindowCollectionBehaviorCanJoinAllSpaces | NSWindowCollectionBehaviorStationary
        | NSWindowCollectionBehaviorFullScreenAuxiliary | NSWindowCollectionBehaviorIgnoresCycle)
    view = OverlayView.alloc().initWithFrame_(NSMakeRect(0, 0, frame.size.width, frame.size.height))
    win.setContentView_(view)
    win.orderFrontRegardless()

    ticker = Ticker.alloc().initWithView_(view)
    NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
        1 / 60, ticker, "tick:", None, True)

    def read_stdin():
        for line in sys.stdin:
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            AppHelper.callAfter(handle, msg, view)
        AppHelper.callAfter(AppHelper.stopEventLoop)  # parent exited: go away too

    threading.Thread(target=read_stdin, daemon=True).start()
    if os.environ.get("OVERLAY_SOCK"):  # other processes (the MCP tool server) draw through this
        threading.Thread(target=serve_socket, args=(os.environ["OVERLAY_SOCK"], view), daemon=True).start()
    AppHelper.runEventLoop(installInterrupt=True)


def serve_socket(path: str, view) -> None:
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    os.chmod(path, 0o600)
    srv.listen(8)

    def serve(conn):
        with conn, conn.makefile("r") as f:
            for line in f:
                try:
                    AppHelper.callAfter(handle, json.loads(line), view)
                except json.JSONDecodeError:
                    pass

    while True:
        conn, _ = srv.accept()
        threading.Thread(target=serve, args=(conn,), daemon=True).start()


if __name__ == "__main__":
    main()
