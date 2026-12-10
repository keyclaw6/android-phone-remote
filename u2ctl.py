#!/usr/bin/env python3
"""Fast UI control of an Android phone through uiautomator2, over USB or network ADB.

Run through `phone u2 COMMAND` (phone.py sets PHONE_SERIAL). Every action prints the
updated screen as one line per element with a ref (e1, e2 …) usable by the next call. Coordinates are
physical pixels of the live display. The only thing placed on the phone is uiautomator2's own server
file, /data/local/tmp/u2.jar, run as the shell user. The server lives only while a small host-side
keeper holds its adb session: the keeper starts on first use and exits after IDLE seconds without a
call, when the phone disappears, or on `stop`; the phone-side server then ends with it.

On purpose it makes no keyboard, rotation, setting or app changes. Typing
uses the element's own set-text action, never u2's send_keys (which installs u2's keyboard app and
makes it the default keyboard, or pastes through the clipboard). Display size and keyboard package
are read from the phone; any installed app can be launched by its resolved launcher activity.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import uiautomator2 as u2

SHOTS = Path(os.environ.get("PHONE_SHOTS", Path.home() / ".cache" / "phone-remote" / "screens"))
SERIAL = os.environ.get("PHONE_SERIAL", "")
KEY = os.environ.get("PHONE_KEY") or SERIAL  # one keeper per phone, whether it is reached over USB or network
WINDOWS = os.name == "nt"
SYSTEM = {"com.android.systemui"}
KNOWN_IME = {"com.samsung.android.honeyboard", "com.google.android.inputmethod.latin"}
INPUTS = {"EditText", "AutoCompleteTextView", "MultiAutoCompleteTextView"}
IDLE = int(os.environ.get("PHONE_U2_IDLE", "120"))
BOUNDS = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")
REFS: dict[str, dict] = {}
STATE: dict = {"keyboard_top": None, "focus": None, "size": None, "ime": None, "physical": None, "rotation": 0}
_DEVICE = None


def state_file(kind="json") -> Path:
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", f"{getpass.getuser()}-{KEY}")
    return Path(tempfile.gettempdir()) / f"phone-remote-u2-{safe}.{kind}"


def keeper_pid():
    """The live keeper's PID: it rewrites its file every 5 s, so a stale file means it is gone."""
    try:
        path = state_file("keeper")
        if time.time() - path.stat().st_mtime > 20:
            return None
        return int(path.read_text())
    except (OSError, ValueError):
        return None


class start_lock:
    """Cross-process lock so concurrent first calls start one keeper."""
    def __enter__(self):
        self.file = open(state_file("lock"), "a+")
        if WINDOWS:
            import msvcrt
            self.file.seek(0)
            while True:
                try:
                    msvcrt.locking(self.file.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    time.sleep(0.2)
        else:
            import fcntl
            fcntl.flock(self.file, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        self.file.close()  # closing releases the lock on both systems


def ensure_keeper():
    """Start the host-side keeper that owns the phone's u2 server session, once."""
    state_file("active").touch()
    if keeper_pid():
        return
    with start_lock():
        if keeper_pid():
            return
        state_file("keeper").unlink(missing_ok=True)
        detach = ({"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP} if WINDOWS
                  else {"start_new_session": True})
        subprocess.Popen([sys.executable, __file__, "_keep"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, **detach)
        deadline = time.time() + 40
        while time.time() < deadline:
            if keeper_pid():
                return
            time.sleep(0.2)
    raise RuntimeError("u2 server did not start within 40 s")


def keep(args):
    """Internal: hold the u2 server session until idle, unplugged or stopped."""
    stopping = []
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
    d = u2.connect(SERIAL)
    if d._process is None:  # a server it did not start (left by a crashed call): replace it with its own
        d.shell("pkill -f com.wetest.uia2.Main")
        time.sleep(1)
        d.start_uiautomator()
    state_file("keeper").write_text(str(os.getpid()))
    try:
        while not stopping:
            time.sleep(5)
            state_file("keeper").write_text(str(os.getpid()))  # heartbeat
            idle = time.time() - state_file("active").stat().st_mtime
            if idle > IDLE or (d._process is not None and d._process.pool() is not None):
                break
    finally:
        state_file("keeper").unlink(missing_ok=True)
        d.stop_uiautomator(wait=False)
        try:
            d.shell("pkill -f com.wetest.uia2.Main", timeout=5)
        except Exception:
            pass


def load_refs():
    try:
        saved = json.loads(state_file().read_text())
    except (OSError, ValueError):
        return
    for ref, node in saved.get("refs", {}).items():
        node["bounds"] = tuple(node["bounds"])
        REFS[ref] = node
    STATE["keyboard_top"] = saved.get("keyboard_top")
    session = saved.get("session", {})
    if session.get("keeper") and session["keeper"] == keeper_pid():  # facts read once per server session
        STATE["physical"], STATE["ime"], STATE["rotation"] = session["physical"], set(session["ime"]), session["rotation"]
    focus = saved.get("focus")
    if focus:
        focus["bounds"] = tuple(focus["bounds"])
    STATE["focus"] = focus


def save_refs():
    path = state_file()
    session = {"keeper": keeper_pid(), "physical": STATE["physical"], "ime": sorted(ime_packages()),
               "rotation": STATE["rotation"]}
    path.write_text(json.dumps({"refs": REFS, "keyboard_top": STATE["keyboard_top"], "focus": STATE["focus"],
                                "session": session}))
    path.chmod(0o600)


def device():
    global _DEVICE
    if _DEVICE is None:
        if not SERIAL:
            raise ValueError("PHONE_SERIAL is required; implicit device selection is forbidden")
        ensure_keeper()
        # The keeper already pushed and verified u2.jar; skip u2's per-connect checksum of it.
        u2.core.BasicUiautomatorServer._setup_jar = lambda self: None
        _DEVICE = u2.connect(SERIAL)
    return _DEVICE


def size():
    """Current (width, height): physical size read once per session, turned by the last seen rotation."""
    if not STATE["physical"]:
        out = device().shell(["wm", "size"]).output
        m = re.findall(r"(\d+)x(\d+)", out)
        STATE["physical"] = list(map(int, m[-1]))  # an override size, when set, is listed last
    w, h = STATE["physical"]
    return (h, w) if STATE["rotation"] in (1, 3) else (w, h)


def ime_packages():
    if STATE["ime"] is None:
        current = device().shell(["settings", "get", "secure", "default_input_method"]).output.strip()
        STATE["ime"] = KNOWN_IME | ({current.split("/")[0]} if "/" in current else set())
    return STATE["ime"]


def read_screen():
    """Foreground package, keyboard top (or None) and compact nodes."""
    d = device()
    root = ET.fromstring(d.dump_hierarchy(compressed=True))
    STATE["rotation"] = int(root.get("rotation", "0") or 0)
    width, height = size()
    ime = ime_packages()
    raw, kb_top = [], None
    for node in root.iter("node"):
        a = node.attrib
        m = BOUNDS.match(a.get("bounds", ""))
        if not m:
            continue
        x1, y1, x2, y2 = map(int, m.groups())
        if a.get("package") in ime and x2 > x1 and y2 > y1:
            kb_top = y1 if kb_top is None else min(kb_top, y1)
        raw.append((node, a, (x1, y1, x2, y2)))
    def bar(b):  # status bar and navigation bar strips
        return b[3] <= height * 0.05 or b[1] >= height * 0.935
    shade = any(a.get("package") in SYSTEM and not bar(b) and (b[3] - b[1]) > height // 3 for _, a, b in raw)
    packages = [a.get("package") for _, a, _ in raw if a.get("package") not in SYSTEM | ime]
    app = "com.android.systemui" if shade or not packages else max(set(packages), key=packages.count)
    parents = {child: parent for parent in root.iter() for child in parent}
    out, seen, kept_label = [], set(), {}
    for node, a, (x1, y1, x2, y2) in raw:
        pkg = a.get("package")
        if pkg in ime or (pkg in SYSTEM and bar((x1, y1, x2, y2))):
            continue
        if x2 <= max(x1, 0) or y2 <= max(y1, 0) or x1 >= width or y1 >= height:
            continue
        cls = a.get("class", "").rsplit(".", 1)[-1]
        text, desc = a.get("text", ""), a.get("content-desc", "")
        rid = a.get("resource-id", "").split(":id/")[-1]
        interactive = a.get("clickable") == "true" or a.get("checkable") == "true" or cls in INPUTS
        label = text or desc
        parent = parents.get(node)
        if label and parent is not None and kept_label.get(parent) == label:
            continue  # same words already carried by the enclosing element
        if not (label or (rid and interactive) or cls in INPUTS):
            continue
        key = (cls, label, (x1, y1, x2, y2))
        if key in seen:
            continue
        seen.add(key)
        kept_label[node] = label
        out.append({"type": cls, "text": text, "desc": desc if desc != text else "", "rid": a.get("resource-id", ""),
                    "id": rid if (interactive or not label) else "",
                    "bounds": (x1, y1, x2, y2), "checked": a.get("checked") if a.get("checkable") == "true" else None,
                    "focused": a.get("focused") == "true", "input": cls in INPUTS,
                    "password": a.get("password") == "true",
                    "hidden": bool(kb_top is not None and (y1 + y2) / 2 >= kb_top)})
    return app, kb_top, out


def render(app, kb_top, nodes):
    REFS.clear()
    STATE["keyboard_top"] = kb_top
    lines = [f"app={app} keyboard={'up' if kb_top is not None else 'down'}"]
    for i, n in enumerate(nodes, 1):
        ref = f"e{i}"
        REFS[ref] = n
        text = f"{ref} {n['type']}"
        if n["input"]:
            text += f" value='{n['text']}'" if n["text"] else ""
            text += f" '{n['desc']}'" if n["desc"] else ""
        else:
            text += f" '{n['text'] or n['desc']}'" if (n["text"] or n["desc"]) else ""
            text += f" desc='{n['desc']}'" if n["text"] and n["desc"] else ""
        if n["id"]:
            text += f" id={n['id']}"
        if n["checked"] is not None:
            text += " checked" if n["checked"] == "true" else " unchecked"
        if n["focused"] and n["input"]:
            text += " focused"
        text += " [" + ",".join(map(str, n["bounds"])) + "]"
        lines.append(text + (" (under keyboard)" if n["hidden"] else ""))
    save_refs()
    return "\n".join(lines)


def screen(note="", settle=0.15):
    """Render the screen after an action: a short pause for it to begin, then u2's wait for UI idle."""
    if settle:
        time.sleep(settle)
        try:
            device().jsonrpc.waitForIdle(2000)
        except Exception:
            time.sleep(0.3)
    body = render(*read_screen())
    return (note + "\n" if note else "") + body


def target_point(bounds, kb_top=None):
    width, height = size()
    x1, y1, x2, y2 = bounds
    x1, y1, x2, y2 = max(x1, 0), max(y1, 0), min(x2, width), min(y2, kb_top if kb_top is not None else height)
    if x2 <= x1 or y2 <= y1:
        return None
    return (x1 + x2) // 2, (y1 + y2) // 2


def same_node(node, nodes):
    cands = [n for n in nodes if n["type"] == node["type"] and (n["text"], n["desc"], n["id"]) == (node["text"], node["desc"], node["id"])]
    if not cands and node["input"]:
        cands = [n for n in nodes if n["input"] and n["id"] == node["id"] and n["desc"] == node["desc"]]
    if not cands:
        return None
    return min(cands, key=lambda n: abs(n["bounds"][1] - node["bounds"][1]) + abs(n["bounds"][0] - node["bounds"][0]))


def hide_keyboard():
    device().press("back")
    time.sleep(0.4)


def drag(start, end):
    """Move, then hold still before lifting so content stops where the finger stops (no fling)."""
    d = device()
    d.touch.down(*start)
    for i in range(1, 9):
        d.touch.move(start[0] + (end[0] - start[0]) * i // 8, start[1] + (end[1] - start[1]) * i // 8)
        time.sleep(0.02)
    time.sleep(0.12)
    d.touch.up(*end)
    time.sleep(0.3)


def bring_into_view(node):
    """Scroll a barely visible element towards the middle of the free screen area."""
    width, height = size()
    x1, y1, x2, y2 = node["bounds"]
    bottom = STATE["keyboard_top"] if STATE["keyboard_top"] is not None else int(height * 0.935)
    top = int(height * 0.13)
    visible = max(0, min(y2, bottom) - max(y1, top))
    clipped = y2 >= bottom - 4 or y1 <= top + 4  # bounds are reported clipped to the viewport
    if (y2 - y1) <= 0 or (y2 - y1) > bottom - top or (visible >= 0.6 * (y2 - y1) and not clipped):
        return node
    mid = (top + bottom) // 2
    dy = max(-int(height * 0.4), min(int(height * 0.4), (y1 + y2) // 2 - mid))
    drag((width // 2, mid + dy // 2), (width // 2, mid - dy // 2))
    app, kb_top, nodes = read_screen()
    STATE["keyboard_top"] = kb_top
    return same_node(node, nodes) or node


def tap_node(node):
    d = device()
    if not node.get("hidden"):
        node = bring_into_view(node)
    point = None if node.get("hidden") else target_point(node["bounds"], STATE["keyboard_top"])
    note = ""
    if point is None:
        if STATE["keyboard_top"] is not None:
            hide_keyboard()
            note = "keyboard closed first"
        app, kb_top, nodes = read_screen()
        current = same_node(node, nodes)
        point = target_point(current["bounds"], kb_top) if current else None
        if point is None:
            label = node["text"] or node["desc"]
            if label and scroll_to(label):
                obj = selector(label)
                if obj is not None:
                    obj.click()
                    return (note + "; " if note else "") + "scrolled into view"
            raise ValueError(f"'{label}' is not reachable on screen; swipe or observe again")
    d.click(*point)
    return note


def selector(label):
    d = device()
    for kw in ({"text": label}, {"description": label}, {"textContains": label}, {"descriptionContains": label}):
        obj = d(**kw)
        if obj.exists:
            return obj
    return None


def scroll_to(label):
    """Drag the content (no fling) until an element with this text/description appears; down first."""
    width, height = size()
    span = int(height * 0.3)
    for direction in (1, -1):
        last = None
        for _ in range(8):
            mid = height // 2
            drag((width // 2, mid + direction * span), (width // 2, mid - direction * span))
            if selector(label) is not None:
                return True
            texts = [(n["text"], n["bounds"]) for n in read_screen()[2]]
            if texts == last:
                break  # reached the end in this direction
            last = texts
    return False


def observe(args):
    return screen(settle=0)


def tap(args):
    d = device()
    if args.x is not None:
        return tap_xy(args.x, args.y)
    if args.ref:
        node = REFS.get(args.ref.strip())
        if not node:
            raise ValueError(f"Unknown ref {args.ref!r}; use refs from the latest screen")
        note = tap_node(node)
        if node["input"]:
            STATE["focus"] = node
        return screen(f"tapped {args.ref} '{node['text'] or node['desc'] or node['id']}'" + (f" ({note})" if note else ""))
    values = {k: v for k, v in {"text": args.text, "description": args.desc, "resource_id": args.id}.items() if v}
    if len(values) != 1:
        raise ValueError("Give a ref, X Y, or exactly one of --text, --desc, --id")
    key, value = next(iter(values.items()))
    if key == "resource_id":
        obj = d(resourceId=value) if ":id/" in value else d(resourceIdMatches=".*:id/" + re.escape(value))
        if not obj.exists:
            raise ValueError(f"No element with resource id {value!r}")
    else:
        obj = d(text=value) if key == "text" else d(description=value)
        if not obj.exists:
            obj = selector(value)
        if obj is None and STATE["keyboard_top"] is not None:
            hide_keyboard()
            STATE["keyboard_top"] = None
            obj = selector(value)
        if obj is None:
            if not scroll_to(value):
                raise ValueError(f"No element matching {value!r}, even after scrolling; use a ref or coordinates")
            obj = selector(value)
            if obj is None:
                raise ValueError(f"No element matching {value!r} after scrolling")
    info = obj.info
    m = info.get("visibleBounds") or info.get("bounds") or {}
    bounds = (m.get("left", 0), m.get("top", 0), m.get("right", 0), m.get("bottom", 0))
    kb_top = STATE["keyboard_top"]
    if kb_top is not None and (bounds[1] + bounds[3]) / 2 >= kb_top:
        hide_keyboard()
    obj.click()
    return screen(f"tapped '{value}'")


def tap_xy(x, y):
    width, height = size()
    if not (0 <= x < width and 0 <= y < height):
        raise ValueError(f"Coordinates outside {width}x{height} display")
    inside = [n for n in REFS.values() if n["bounds"][0] <= x < n["bounds"][2] and n["bounds"][1] <= y < n["bounds"][3]]
    hit = min(inside, key=lambda n: (n["bounds"][2] - n["bounds"][0]) * (n["bounds"][3] - n["bounds"][1])) if inside else None
    device().click(x, y)
    label = (hit["text"] or hit["desc"] or hit["id"]) if hit else ""
    return screen(f"tapped ({x},{y})" + (f" hit {hit['type']} '{label[:60]}'" if hit else ""))


def focused_value(node):
    snap = read_screen()
    current = same_node(node, snap[2]) if node else None
    if current is None:
        cands = [n for n in snap[2] if n["input"] and n["focused"]]
        current = cands[0] if cands else None
    return (None if current is None else current["text"]), current, snap


def ui_object(node):
    """Selector for one remembered input: resource id when present, else its class and position."""
    d = device()
    if node is None:
        obj = d(focused=True)
        return obj if obj.exists else None
    if node.get("rid"):
        obj = d(resourceId=node["rid"])
        if obj.exists and obj.count == 1:
            return obj
    cands = d(className="android.widget." + node["type"]) if "." not in node["type"] else d(className=node["type"])
    for i in range(cands.count):
        b = cands[i].info.get("visibleBounds") or {}
        if (b.get("left"), b.get("top")) == tuple(node["bounds"][:2]):
            return cands[i]
    obj = d(focused=True)
    return obj if obj.exists else None


def set_field(node, text):
    obj = ui_object(node)
    if obj is None:
        raise ValueError("No focused or remembered text field; tap the field first")
    obj.set_text(text)


def field_text(node):
    """The field's own text through u2: exact Unicode (the screen dump shows emoji as dots)."""
    obj = ui_object(node)
    return None if obj is None else obj.get_text()


def type_text(args):
    """Replace a field's whole content with exactly TEXT and verify the field's value."""
    text = args.text
    node = REFS.get(args.ref.strip()) if args.ref else None
    if args.ref and not node:
        raise ValueError(f"Unknown ref {args.ref!r}; use refs from the latest screen")
    if node and not node["focused"]:
        tap_node(node)
        time.sleep(0.3)
        _, current, _ = focused_value(node)
        node = current or node
    target = node or STATE["focus"]
    if target is None:
        target = next((n for n in read_screen()[2] if n["input"] and n["focused"]), None)
    secret = bool((target or {}).get("password"))
    attempts = 0
    while True:
        set_field(target, text)
        time.sleep(0.2)
        value = field_text(target)
        if secret or value == text or attempts == 2:
            break
        attempts += 1
    snap = read_screen()
    current = (same_node(target, snap[2]) if target else None) or next(
        (n for n in snap[2] if n["input"] and n["focused"]), None)
    if current is not None:
        STATE["focus"] = current
    status = "set (password field, value hidden)" if secret else ("verified" if value == text else "MISMATCH")
    label = (current or target or {}).get("desc") or (current or target or {}).get("id") or "focused field"
    note = f"typed into '{label}': {status}" + ("" if secret else f", field value={value!r}")
    if attempts:
        note += f" (repaired after {attempts} retype{'s' if attempts > 1 else ''})"
    return note + "\n" + render(*snap)


def launcher_activity(package):
    resolved = device().shell(["cmd", "package", "resolve-activity", "--brief", "-a", "android.intent.action.MAIN",
                               "-c", "android.intent.category.LAUNCHER", package]).output
    components = [line.strip() for line in resolved.splitlines() if line.strip().startswith(package + "/")]
    if not components:
        raise ValueError("No launcher activity for " + package)
    return components[0]


def launch(args):
    """Start an app by its resolved launcher activity, or an explicit pkg/activity component.
    Explicit activity start replaces u2's monkey launch, which can re-enable auto-rotation."""
    component = args.target if "/" in args.target else launcher_activity(args.target)
    out = device().shell(["am", "start", "-n", component]).output
    if "Error" in out:
        raise ValueError(out.strip())
    return screen(f"launched {component}", settle=0.8)


def press(args):
    device().press(args.key)
    return screen(f"pressed {args.key}", settle=0.5)


def swipe(args):
    """up reveals content below (about two thirds of a screen), down reveals content above."""
    width, height = size()
    top = STATE["keyboard_top"] if STATE["keyboard_top"] is not None else height
    cx, cy = width // 2, min(height // 2, top // 2)
    span_y, span_x = int(min(height, top) * 0.33), int(width * 0.35)
    start, end = {"up": ((cx, cy + span_y), (cx, cy - span_y)), "down": ((cx, cy - span_y), (cx, cy + span_y)),
                  "left": ((cx + span_x, cy), (cx - span_x, cy)), "right": ((cx - span_x, cy), (cx + span_x, cy))}[args.direction]
    before = [(n["text"], tuple(n["bounds"])) for n in REFS.values()]
    drag(start, end)
    app, kb_top, nodes = read_screen()
    moved = not before or [(n["text"], n["bounds"]) for n in nodes] != before
    return f"swiped {args.direction}" + ("" if moved else " (nothing moved; already at the end)") + "\n" + render(app, kb_top, nodes)


def screenshot(args):
    """JPEG at half the tap space by default (multiply image x,y by 2 for `tap X Y`); --full for PNG."""
    image = device().screenshot()
    path = Path(args.path or SHOTS / f"screen-{time.strftime('%Y%m%d-%H%M%S')}.{'png' if args.full else 'jpg'}")
    path.parent.mkdir(parents=True, exist_ok=True)
    if args.full:
        image.save(path, format="PNG")
        return f"{path} {image.width}x{image.height}; tap pixels = image pixels"
    small = image.convert("RGB").resize((image.width // 2, image.height // 2))
    small.save(path, format="JPEG", quality=70)
    return f"{path} {small.width}x{small.height}; tap pixels = image pixels x2"


def wake(args):
    """Turn the screen on (it does not pass a PIN or pattern lock)."""
    device().screen_on()
    return screen("screen on", settle=0.6)


def notifications(args):
    device().open_notification()
    return screen("notification shade", settle=0.6)


def stop(args):
    """End the keeper and uiautomator2's server on the phone (u2.jar stays for the next start)."""
    pid = keeper_pid()
    if pid:
        try:
            os.kill(pid, signal.SIGTERM)  # on Windows this ends the process at once, without its cleanup
        except OSError:
            pass
        if WINDOWS:
            state_file("keeper").unlink(missing_ok=True)
        deadline = time.time() + 15
        while keeper_pid() and time.time() < deadline:
            time.sleep(0.2)
    import adbutils
    dev = adbutils.adb.device(SERIAL)
    dev.shell("pkill -f com.wetest.uia2.Main")
    left = dev.shell("ps -A -o ARGS | grep -c '^app_process.*wetest'").strip()
    state_file().unlink(missing_ok=True)
    return f"u2 server stopped; server processes left on the phone: {left}"


def main():
    parser = argparse.ArgumentParser(prog="phone u2", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("observe", help="current screen with element refs").set_defaults(fn=observe)
    p = sub.add_parser("tap", help="tap REF, X Y, or --text/--desc/--id")
    p.add_argument("target", nargs="*")
    p.add_argument("--text"); p.add_argument("--desc"); p.add_argument("--id")
    p.set_defaults(fn=tap)
    p = sub.add_parser("type", help="replace a field's content with TEXT and verify it")
    p.add_argument("text"); p.add_argument("--ref")
    p.set_defaults(fn=type_text)
    p = sub.add_parser("swipe"); p.add_argument("direction", choices=["up", "down", "left", "right"]); p.set_defaults(fn=swipe)
    p = sub.add_parser("press"); p.add_argument("key", choices=["back", "home", "enter", "recent"]); p.set_defaults(fn=press)
    p = sub.add_parser("launch", help="PACKAGE or PACKAGE/ACTIVITY"); p.add_argument("target"); p.set_defaults(fn=launch)
    p = sub.add_parser("screenshot"); p.add_argument("path", nargs="?"); p.add_argument("--full", action="store_true"); p.set_defaults(fn=screenshot)
    sub.add_parser("wake", help="turn the screen on").set_defaults(fn=wake)
    sub.add_parser("notifications").set_defaults(fn=notifications)
    sub.add_parser("stop", help="end the u2 server on the phone").set_defaults(fn=stop)
    sub.add_parser("_keep", help=argparse.SUPPRESS).set_defaults(fn=keep)
    args = parser.parse_args()
    if args.cmd == "tap":
        args.ref = args.x = args.y = None
        if len(args.target) == 2:
            args.x, args.y = map(int, args.target)
        elif len(args.target) == 1:
            args.ref = args.target[0]
        elif args.target:
            parser.error("tap takes one REF or X Y")
    if args.cmd == "_keep":
        return keep(args)
    load_refs()
    print(args.fn(args))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # one plain line for the caller; no traceback noise
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise SystemExit(1)
