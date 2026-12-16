"""MCP server that gives Claude Code eyes and hands on this Mac.

Claude Code starts it over stdio (see cc_brain.py). Coordinates are screenshot pixels;
computer.py converts them to screen points. Every action is mirrored on the overlay.
Action tools take `screenshot_after` so Claude can act and look in one round trip.
"""

from __future__ import annotations

import io
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mcp.server.mcpserver import Image, MCPServer  # noqa: E402

from computer import Computer  # noqa: E402
from overlay_client import Overlay, shapes_to_logical  # noqa: E402
from safety import ask_user  # noqa: E402

comp = Computer()
ov = Overlay.connect(os.environ.get("OVERLAY_SOCK"))
NEVER = threading.Event()  # actions here are short; stopping is done by killing Claude Code

mcp = MCPServer("mac", instructions=(
    f"Control the user's Mac. Screenshots are {comp.shot_w}x{comp.shot_h} px; all x/y are in "
    "that pixel space, origin top-left."))


def _img(pil) -> Image:
    buf = io.BytesIO()
    pil.save(buf, format="JPEG", quality=70)
    return Image(data=buf.getvalue(), format="jpeg")


def _shot() -> list:
    ov.status("acting", "Looking at the screen")
    return [_img(comp.screenshot_image()), f"Screenshot {comp.shot_w}x{comp.shot_h}."]


def _done(screenshot_after: bool) -> list | str:
    if screenshot_after:
        time.sleep(0.35)  # let the UI settle
        return ["OK", *_shot()]
    return "OK"


@mcp.tool()
def screenshot() -> list:
    """Capture the whole screen (the overlay drawings are not included)."""
    return _shot()


@mcp.tool()
def zoom(x0: float, y0: float, x1: float, y1: float) -> list:
    """See a region at full resolution to read small text. Coordinates stay in full-screenshot space."""
    ov.status("acting", "Zooming in")
    return [_img(comp.zoom_image([x0, y0, x1, y1])), "Zoomed region (coordinates remain full-screenshot pixels)."]


@mcp.tool()
def click(x: float, y: float, button: str = "left", clicks: int = 1, modifiers: str = "",
          screenshot_after: bool = False) -> list | str:
    """Click at (x, y). button: left|right|middle. clicks: 1-3. modifiers: e.g. 'super' or 'shift+super'."""
    name = {"right": "right_click", "middle": "middle_click"}.get(button) or \
        {2: "double_click", 3: "triple_click"}.get(clicks, "left_click")
    ov.click(*comp.to_logical([x, y]))
    ov.status("acting", name.replace("_", " ").capitalize())
    comp.run(name, {"coordinate": [x, y], "text": modifiers or None}, NEVER)
    return _done(screenshot_after)


@mcp.tool()
def move_mouse(x: float, y: float) -> str:
    """Move the pointer (for hover menus and tooltips)."""
    ov.point(*comp.to_logical([x, y]))
    comp.run("mouse_move", {"coordinate": [x, y]}, NEVER)
    return "OK"


@mcp.tool()
def drag(x1: float, y1: float, x2: float, y2: float, screenshot_after: bool = False) -> list | str:
    """Press at (x1, y1), drag to (x2, y2), release."""
    ov.point(*comp.to_logical([x1, y1]))
    ov.click(*comp.to_logical([x2, y2]))
    ov.status("acting", "Dragging")
    comp.run("left_click_drag", {"start_coordinate": [x1, y1], "coordinate": [x2, y2]}, NEVER)
    return _done(screenshot_after)


@mcp.tool()
def scroll(x: float, y: float, direction: str = "down", amount: int = 3,
           screenshot_after: bool = False) -> list | str:
    """Scroll at (x, y). direction: up|down|left|right. amount: wheel clicks (about 3 lines each)."""
    ov.point(*comp.to_logical([x, y]))
    ov.status("acting", f"Scrolling {direction}")
    comp.run("scroll", {"coordinate": [x, y], "scroll_direction": direction, "scroll_amount": amount}, NEVER)
    return _done(screenshot_after)


@mcp.tool()
def type_text(text: str, screenshot_after: bool = False) -> list | str:
    """Type text into the focused field (Unicode-safe; long text is pasted). Use key('Return') to submit."""
    ov.status("acting", f"Typing “{text[:70]}”")
    comp.run("type", {"text": text}, NEVER)
    return _done(screenshot_after)


@mcp.tool()
def key(keys: str, repeat: int = 1, screenshot_after: bool = False) -> list | str:
    """Press a key or combo: 'Return', 'Escape', 'Tab', 'super+t', 'super+shift+t', 'alt+Left'.
    super is the Cmd key."""
    ov.status("acting", f"Pressing {keys}")
    comp.run("key", {"text": keys, "repeat": repeat}, NEVER)
    return _done(screenshot_after)


@mcp.tool()
def wait(seconds: float = 1.0, screenshot_after: bool = True) -> list | str:
    """Wait for something to load (max 30 s)."""
    time.sleep(max(0.0, min(seconds, 30.0)))
    return _done(screenshot_after)


FILLABLE = {"circle", "ellipse", "rectangle", "triangle", "diamond", "path"}


def _fill_strokes(poly: list[list[float]], step: float) -> list[list[list[float]]]:
    """Scanline-fill a closed polygon with pencil strokes. Rows with a single span are
    chained into one zig-zag stroke (fast); concave rows become separate strokes."""
    if len(poly) < 3:
        return []
    ys = [p[1] for p in poly]
    out, zig, flip = [], [], False
    y = min(ys) + step / 2
    edges = list(zip(poly, poly[1:] + poly[:1]))
    while y < max(ys):
        xs = sorted(a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
                    for a, b in edges if (a[1] <= y < b[1]) or (b[1] <= y < a[1]))
        spans = [(xs[i], xs[i + 1]) for i in range(0, len(xs) - 1, 2) if xs[i + 1] - xs[i] > 1]
        if len(spans) == 1:
            l, r = spans[0]
            zig += [[r, y], [l, y]] if flip else [[l, y], [r, y]]
            flip = not flip
        else:
            if zig:
                out.append(zig)
            zig, flip = [], False
            out += [[[l, y], [r, y]] for l, r in spans]
        y += step
    if zig:
        out.append(zig)
    return out


def _shape_strokes(s: dict) -> list[list[list[float]]]:
    """One shape -> strokes (lists of [x, y] in screenshot px); fill=true also colors it in."""
    strokes = _outline_strokes(s)
    if s.get("fill") and s.get("type") in FILLABLE and strokes and len(strokes[0]) >= 3:
        step = min(max(float(s.get("fill_step", 2)), 1.0), 8.0)
        strokes = _fill_strokes(strokes[0], step) + strokes  # fill first, outline on top
    return strokes


def _outline_strokes(s: dict) -> list[list[list[float]]]:
    import math
    kind = s.get("type")
    x, y = float(s.get("x", 0)), float(s.get("y", 0))
    x2, y2 = float(s.get("x2", x)), float(s.get("y2", y))
    if kind == "circle":
        r = float(s.get("radius", 40))
        n = max(24, int(r))
        return [[[x + r * math.cos(2 * math.pi * i / n), y + r * math.sin(2 * math.pi * i / n)]
                 for i in range(n + 1)]]
    if kind == "ellipse":
        cx, cy, rx, ry = (x + x2) / 2, (y + y2) / 2, abs(x2 - x) / 2, abs(y2 - y) / 2
        return [[[cx + rx * math.cos(2 * math.pi * i / 60), cy + ry * math.sin(2 * math.pi * i / 60)]
                 for i in range(61)]]
    if kind == "rectangle":
        return [[[x, y], [x2, y], [x2, y2], [x, y2], [x, y]]]
    if kind == "triangle":
        return [[[(x + x2) / 2, y], [x2, y2], [x, y2], [(x + x2) / 2, y]]]
    if kind == "diamond":
        cx, cy = (x + x2) / 2, (y + y2) / 2
        return [[[cx, y], [x2, cy], [cx, y2], [x, cy], [cx, y]]]
    if kind == "line":
        return [[[x, y], [x2, y2]]]
    if kind == "arrow":
        ang = math.atan2(y2 - y, x2 - x)
        head = [[x2 + 16 * math.cos(ang + d), y2 + 16 * math.sin(ang + d)] for d in (2.6, -2.6)]
        return [[[x, y], [x2, y2]], [head[0], [x2, y2], head[1]]]
    if kind == "path":
        pts = s.get("points") or []
        return [[[float(p[0]), float(p[1])] for p in pts]]
    raise ValueError(f"unknown pencil shape {kind!r}")


@mcp.tool()
def pencil(shapes: list[dict], screenshot_after: bool = True) -> list | str:
    """Draw by hand with real mouse strokes (button held down along the path), for drawing
    apps (Freeform, Preview markup, Paint-style canvases). FIRST select the app's pen/pencil/draw
    tool with a click, THEN call this. Each shape: {type, x, y, x2?, y2?, radius?, points?}.
    circle: center x,y + radius. ellipse/rectangle/triangle/diamond: bounding box x,y -> x2,y2.
    line/arrow: x,y -> x2,y2 (arrow head at x2,y2). path: points [[x,y], ...] for freehand
    (letters, curves, cars, trees). Coordinates are screenshot pixels. Text labels: use the
    app's text tool and type_text, or write them as paths.
    COLORING: add "fill": true to a circle/ellipse/rectangle/triangle/diamond/path to color its
    inside with dense pencil strokes in the current color (path is treated as closed). Use this
    instead of the paint bucket: bucket fill leaks through tiny gaps in hand-drawn outlines.
    Optional "fill_step" (px between rows, default 2; use 3-4 with a thick brush for speed).
    Pick the color first; draw fills (body, head) before details (eyes, stripes, whiskers)."""
    try:
        strokes = [st for s in shapes[:40] for st in _shape_strokes(s)]
        strokes = strokes[:4000]
    except (ValueError, TypeError, IndexError) as e:
        return f"Error: {e}"
    ov.status("acting", f"Drawing {len(shapes)} shape(s) with the pencil")
    for st in strokes:
        if len(st) >= 2:
            ov.point(*comp.to_logical(st[0]))
            comp.stroke(st)
    return _done(screenshot_after)


@mcp.tool()
def annotate(shapes: list[dict], seconds: int = 20, clear_first: bool = True) -> str:
    """Draw on a transparent overlay over the user's screen to SHOW or TEACH them something.
    shapes: up to 12 objects, each {type: circle|arrow|box|text, x, y, x2?, y2?, radius?, text?,
    color?: yellow|red|green|blue|purple|pink|white}. circle: center x,y + radius. arrow: tail x,y ->
    head x2,y2. box: corners x,y and x2,y2. text: label at top-left x,y. Invisible to screenshots;
    doesn't block clicks. Empty shapes with clear_first=true erases."""
    try:
        out = shapes_to_logical(comp, shapes)
    except ValueError as e:
        return f"Error: bad shape: {e}"
    seconds = max(2, min(int(seconds or 20), 120))
    ov.status("acting", "Showing you")
    ov.annotate(out, seconds=seconds, clear=clear_first)
    return f"Drew {len(out)} shape(s) for {seconds}s."


@mcp.tool()
def confirm_with_user(action: str) -> str:
    """Show the user an Allow/Cancel dialog. Call IMMEDIATELY BEFORE anything irreversible or
    outward-facing: sending a message or email, posting, submitting a form, deleting, accepting
    invites, changing account or security settings. Returns 'allowed' or 'denied'."""
    ov.status("acting", f"Confirm: {action[:90]}")
    return "allowed" if ask_user(action) else "denied"


if __name__ == "__main__":
    mcp.run("stdio")
