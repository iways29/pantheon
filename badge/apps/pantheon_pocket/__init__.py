"""
Pantheon Pocket: a physical console for The Unreal Lab's Pantheon brain.

Screens (LEFT / RIGHT to move between them):
  PULSE  - live brain orb: one node per connected AI, lit by recent activity.
           Spin the badge and the orb spins with you (gyro).
  JUDGE  - facts the judge is holding for you. Hold SELECT to approve,
           hold BACK to refuse, UP / DOWN to flip between cards.
  AGENTS - every AI connected to the brain and when it last used it.
  FOCUS  - lay the badge face-down to start a deep-work session, flip it
           back to log it to Pantheon.
  BEACON - meet another badge running Pantheon Pocket and swap cards over
           the radio link; leads are queued and sent to Pantheon.

Everywhere:
  * Shake the badge to sync now.
  * The ambient light sensor drives the backlight; dark desk = dim screen.
  * The four case LEDs show brain state (breathing = facts waiting for you).

Configuration lives in secrets.py (see README.md). With no PANTHEON_URL the
app runs in demo mode with sample data so you can try every screen.
"""

import os
import sys
import math
import json
import random

APP_DIR = "/system/apps/pantheon_pocket"
try:
    os.chdir(APP_DIR)
    sys.path.insert(0, APP_DIR)
except OSError:
    pass

from badgeware import State

try:
    from badgeware import display, get_backlight
except ImportError:
    display = None
    get_backlight = None

try:
    import machine
except ImportError:
    machine = None

badge.mode(HIRES | VSYNC)
screen.antialias = image.X2

W = screen.width
H = screen.height
G = 16384.0  # raw IMU units per 1 g

# ------------------------------------------------------------------ config
try:
    import secrets as _cfg
except ImportError:
    _cfg = None


def cfg(name, default=""):
    return getattr(_cfg, name, default) if _cfg else default


PANTHEON_URL = cfg("PANTHEON_URL").rstrip("/")
PANTHEON_TOKEN = cfg("PANTHEON_TOKEN")
CARD_NAME = cfg("BADGE_NAME", "Captain")
CARD_ORG = cfg("BADGE_ORG", "The Unreal Lab")
CARD_LINK = cfg("BADGE_LINK", "")
DEMO = not PANTHEON_URL or not cfg("WIFI_SSID")

SYNC_EVERY_MS = 60000
HOLD_DECIDE_MS = 900

# ------------------------------------------------------------------ palette
BG = color.rgb(8, 7, 14)
PANEL = color.rgb(22, 20, 34)
PANEL_EDGE = color.rgb(48, 44, 70)
TEXT = color.rgb(236, 232, 245)
DIM = color.rgb(130, 124, 156)
FAINT = color.rgb(70, 66, 92)
GOLD = color.rgb(255, 196, 77)
GOLD_GLOW = color.rgb(255, 196, 77, 60)
VIOLET = color.rgb(150, 110, 255)
VIOLET_GLOW = color.rgb(150, 110, 255, 50)
GOOD = color.rgb(80, 230, 150)
BAD = color.rgb(255, 90, 110)
SHADE = color.rgb(0, 0, 0, 180)

TITLE = font.ark
BODY = font.sins

# ------------------------------------------------------------------ state
saved = {"focus_today": 0, "focus_total": 0, "leads": [], "outbox": []}
try:
    State.load("pantheon_pocket", saved)
except Exception:
    pass


def persist():
    try:
        State.save("pantheon_pocket", saved)
    except Exception:
        pass


feed = {"facts_total": 0, "held": [], "agents": [], "recent": []}
sync_status = "starting"
last_sync = -SYNC_EVERY_MS
sync_requested = True
toast_text = ""
toast_until = 0
toast_pen = TEXT

SCREENS = ("PULSE", "JUDGE", "AGENTS", "FOCUS", "BEACON")
screen_index = 0
screen_changed_at = 0


def toast(text, pen=TEXT, ms=1800):
    global toast_text, toast_until, toast_pen
    toast_text, toast_pen, toast_until = text, pen, badge.ticks + ms


# ------------------------------------------------------------------ demo data
DEMO_FEED = {
    "facts_total": 128,
    "held": [
        {"id": "d1", "claim": "Pantheon phase 2 will add a mini brain per agent so each AI keeps local context.",
         "source": "agent:Kallu Don", "reason": "Conflicts with an earlier roadmap decision."},
        {"id": "d2", "claim": "ASHVAA's first paid pilot is priced per scanned repository per month.",
         "source": "agent:ChatGPT", "reason": "New price; the owner confirms prices."},
        {"id": "d3", "claim": "Mumba.ai will ship branching conversations to mobile before web.",
         "source": "agent:gemini", "reason": "Unclear source."},
    ],
    "agents": [
        {"name": "Claude", "mins_ago": 1},
        {"name": "Kallu Don", "mins_ago": 14},
        {"name": "ChatGPT", "mins_ago": 2900},
        {"name": "gemini", "mins_ago": 600},
    ],
    "recent": [
        {"claim": "Pantheon stays on Vercel and Supabase for phase 1.", "source": "agent:Claude"},
        {"claim": "Held-fact cards work inside Claude.ai and ChatGPT.", "source": "agent:Claude"},
    ],
}

# ------------------------------------------------------------------ network
wifi = None
requests = None
if not DEMO:
    try:
        import wifi
        import requests
        wifi.connect(timeout=15, retries=3)
    except Exception:
        wifi = None


def headers():
    return {"Authorization": "Bearer " + PANTHEON_TOKEN, "Content-Type": "application/json"}


def http(method, path, body=None):
    url = PANTHEON_URL + path
    data = json.dumps(body) if body is not None else None
    if method == "GET":
        r = requests.get(url, headers=headers(), timeout=8)
    else:
        r = requests.post(url, headers=headers(), data=data, timeout=8)
    try:
        if r.status_code >= 300:
            raise OSError("HTTP %d" % r.status_code)
        return r.json() if method == "GET" else True
    finally:
        r.close()


def online():
    if DEMO or wifi is None:
        return False
    try:
        return wifi.connect()
    except Exception:
        return False


def queue(kind, payload):
    """Queue an action for Pantheon; it is sent on the next sync."""
    item = {"type": kind}
    item.update(payload)
    saved["outbox"].append(item)
    del saved["outbox"][:-30]
    persist()


def flush_outbox():
    while saved["outbox"]:
        item = saved["outbox"][0]
        path = "/api/badge/decide" if item["type"] == "decide" else "/api/badge/event"
        http("POST", path, item)
        saved["outbox"].pop(0)
        persist()


def sync():
    global feed, sync_status, last_sync, sync_requested
    sync_requested = False
    last_sync = badge.ticks
    if DEMO:
        if not feed["agents"]:
            feed = json.loads(json.dumps(DEMO_FEED))
        sync_status = "demo"
        saved["outbox"].clear()
        lights_burst()
        return
    if not online():
        sync_status = "wifi..."
        last_sync = badge.ticks - SYNC_EVERY_MS + 5000  # retry soon
        return
    draw_syncing()
    try:
        flush_outbox()
        fresh = http("GET", "/api/badge/feed")
        for key in ("held", "agents", "recent"):
            fresh.setdefault(key, [])
        fresh.setdefault("facts_total", 0)
        feed = fresh
        sync_status = "live"
        lights_burst()
    except Exception as e:
        sync_status = "offline"
        toast("sync failed: %s" % e, BAD)


def draw_syncing():
    screen.pen = SHADE
    screen.rectangle(0, H - 22, W, 22)
    screen.font = BODY
    screen.pen = GOLD
    screen.text("syncing with Pantheon...", 10, H - 18)
    badge.update()


# ------------------------------------------------------------------ sensors
class Motion:
    """Shake detection, face-down detection and gyro spin from the IMU."""

    def __init__(self):
        self.mag_hist = []
        self.shake_cooldown = 0
        self.face_up_sign = 1
        self.flat_since = None
        self.face_down = False
        self.spin = 0.0
        self.tilt_x = 0.0
        self.tilt_y = 0.0
        self.ok = False

    def update(self, dt):
        ax, ay, az, gx, gy, gz = badge.imu()
        if not (ax or ay or az):
            return False
        self.ok = True
        mag = math.sqrt(ax * ax + ay * ay + az * az) / G
        self.mag_hist.append(abs(mag - 1.0))
        if len(self.mag_hist) > 8:
            self.mag_hist.pop(0)

        shaken = False
        if self.shake_cooldown > 0:
            self.shake_cooldown -= dt
        elif sum(1 for m in self.mag_hist if m > 0.9) >= 3:
            shaken = True
            self.shake_cooldown = 1500
            self.mag_hist.clear()

        # Learn which way is "screen up": while someone is pressing buttons the
        # screen is facing them, so any flat reading then is face-up.
        flat = abs(az) > 0.85 * G and mag < 1.2
        if flat and (badge.pressed() or badge.held()):
            self.face_up_sign = 1 if az > 0 else -1
        down = flat and (az > 0) != (self.face_up_sign > 0)
        if down:
            if self.flat_since is None:
                self.flat_since = badge.ticks
            self.face_down = badge.ticks - self.flat_since > 1200
        else:
            self.flat_since = None
            self.face_down = False

        # gyro spin drives the orb; tilt gives the starfield parallax
        self.spin += max(-4.0, min(4.0, gz / 4000.0)) * dt / 1000
        k = min(1.0, dt / 150)
        self.tilt_x += (max(-1, min(1, ax / G)) - self.tilt_x) * k
        self.tilt_y += (max(-1, min(1, ay / G)) - self.tilt_y) * k
        return shaken


class Light:
    """Ambient light from the phototransistor on GPIO43 / ADC3 (LIGHT_SENSE)."""

    def __init__(self):
        self.adc = None
        self.level = 0.6
        self.lo = 65535
        self.hi = 0
        self.dark_since = None
        self.manual = None
        try:
            pin = getattr(machine.Pin.board, "LIGHT_SENSE", None) or 43
            self.adc = machine.ADC(pin)
        except Exception:
            self.adc = None

    def update(self, dt):
        if self.adc is None:
            return
        raw = self.adc.read_u16()
        self.lo = min(self.lo, raw)
        self.hi = max(self.hi, raw)
        span = max(2000, self.hi - self.lo)
        target = (raw - self.lo) / span
        self.level += (target - self.level) * min(1.0, dt / 800)

    def backlight(self):
        if self.manual is not None:
            return self.manual
        return 0.25 + 0.75 * max(0.0, min(1.0, self.level))


motion = Motion()
light = Light()
original_backlight = None
if get_backlight:
    try:
        original_backlight = get_backlight() / 100
    except Exception:
        original_backlight = None


def set_backlight(v):
    if display is not None:
        try:
            display.backlight(max(0.1, min(1.0, v)))
        except Exception:
            pass


# ------------------------------------------------------------------ case LEDs
led_burst_until = 0
led_mode = None


def lights_burst(mode="chase", ms=900):
    global led_burst_until, led_mode
    led_burst_until = badge.ticks + ms
    led_mode = mode


def update_lights():
    t = badge.ticks
    if t < led_burst_until:
        if led_mode == "chase":
            i = (t // 90) % 4
            badge.caselights(*[1.0 if n == i else 0.1 for n in range(4)])
        elif led_mode == "approve":
            badge.caselights(*([1.0] * 4 if (t // 120) % 2 == 0 else [0.0] * 4))
        elif led_mode == "refuse":
            badge.caselights(1.0, 0, 0, 1.0)
        elif led_mode == "spark":
            badge.caselights(*[random.random() for _ in range(4)])
        return
    if focus.active:
        badge.caselights(0)
        return
    held = len(feed["held"])
    if held:
        b = 0.15 + 0.45 * (math.sin(t / 450) + 1) / 2
        badge.caselights(*[b if n < min(held, 4) else 0.05 for n in range(4)])
        return
    # otherwise each LED is one agent: lit when it used the brain recently
    vals = []
    for n in range(4):
        if n < len(feed["agents"]):
            m = feed["agents"][n].get("mins_ago", 9999)
            vals.append(0.6 if m < 15 else (0.15 if m < 240 else 0.0))
        else:
            vals.append(0.0)
    badge.caselights(*vals)


# ------------------------------------------------------------------ text helpers
def wrap(text, max_w):
    screen.font = BODY
    lines, line = [], ""
    for word in text.split():
        trial = word if not line else line + " " + word
        if screen.measure_text(trial)[0] <= max_w:
            line = trial
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def centred(text, y, pen, fnt=BODY):
    screen.font = fnt
    w, _ = screen.measure_text(text)
    screen.pen = pen
    screen.text(text, (W - w) / 2, y)


def ago(mins):
    if mins < 1:
        return "now"
    if mins < 60:
        return "%dm" % mins
    if mins < 1440:
        return "%dh" % (mins // 60)
    return "%dd" % (mins // 1440)


def short_source(src):
    return src.split(":", 1)[-1].replace(" (manual OAuth)", "")


# ------------------------------------------------------------------ background
STARS = [(random.randint(0, W), random.randint(0, H), random.random()) for _ in range(50)]


def draw_background():
    screen.pen = BG
    screen.rectangle(0, 0, W, H)
    t = badge.ticks / 1000
    for x, y, d in STARS:
        sx = (x + motion.tilt_x * d * 14) % W
        sy = (y + motion.tilt_y * d * 14) % H
        screen.pen = FAINT if math.sin(t * 2 + d * 30) < 0.7 else DIM
        screen.rectangle(int(sx), int(sy), 1 + int(d * 1.5), 1 + int(d * 1.5))


def draw_header():
    screen.pen = color.rgb(0, 0, 0, 120)
    screen.rectangle(0, 0, W, 20)
    screen.font = BODY
    screen.pen = GOLD
    screen.text("PANTHEON", 8, 3)
    # screen dots
    for i in range(len(SCREENS)):
        screen.pen = GOLD if i == screen_index else FAINT
        screen.shape(shape.circle(W / 2 - 24 + i * 12, 10, 3 if i == screen_index else 2))
    # status: sync + battery
    pen = GOOD if sync_status == "live" else (GOLD if sync_status == "demo" else BAD)
    screen.pen = pen
    screen.shape(shape.circle(W - 46, 10, 3))
    try:
        level = badge.battery_level()
    except Exception:
        level = None
    if level is not None:
        screen.pen = DIM
        screen.rectangle(W - 36, 5, 24, 10)
        screen.pen = BG
        screen.rectangle(W - 35, 6, 22, 8)
        screen.pen = GOOD if level > 30 else BAD
        screen.rectangle(W - 34, 7, int(20 * max(0, min(100, level)) / 100), 6)
        screen.pen = DIM
        screen.rectangle(W - 12, 8, 2, 4)


def draw_footer(text):
    screen.font = BODY
    screen.pen = FAINT
    w, _ = screen.measure_text(text)
    screen.text(text, (W - w) / 2, H - 16)


# ------------------------------------------------------------------ PULSE
def draw_pulse():
    t = badge.ticks / 1000
    cx, cy = W / 2, 112
    agents = feed["agents"]
    n = max(1, len(agents))
    held = len(feed["held"])
    beat = (math.sin(t * (4 if held else 2)) + 1) / 2

    # orbit rings
    for r, pen in ((70, color.rgb(60, 50, 100, 90)), (46, color.rgb(60, 50, 100, 60))):
        screen.pen = pen
        screen.shape(shape.circle(cx, cy, r).stroke(1))

    # synapses + agent nodes
    positions = []
    for i, a in enumerate(agents):
        ang = motion.spin + t * 0.25 + i * 6.283 / n
        x, y = cx + math.cos(ang) * 70, cy + math.sin(ang) * 46
        positions.append((x, y, a))
        m = a.get("mins_ago", 9999)
        live = m < 15
        screen.pen = color.rgb(255, 196, 77, 160 if live else 40)
        screen.line(cx, cy, x, y)
        if live:
            # a packet of thought travelling along the synapse
            k = (t * 0.8 + i * 0.3) % 1
            screen.pen = GOLD
            screen.shape(shape.circle(cx + (x - cx) * k, cy + (y - cy) * k, 2))
    for x, y, a in positions:
        m = a.get("mins_ago", 9999)
        pen = GOOD if m < 15 else (GOLD if m < 240 else FAINT)
        screen.pen = pen
        screen.shape(shape.circle(x, y, 6))
        screen.font = BODY
        label = a.get("name", "?")[:10]
        w, _ = screen.measure_text(label)
        screen.pen = DIM
        screen.text(label, x - w / 2, y + 8)

    # core
    screen.pen = GOLD_GLOW if held else VIOLET_GLOW
    screen.shape(shape.circle(cx, cy, 24 + beat * 6))
    screen.pen = GOLD if held else VIOLET
    screen.shape(shape.circle(cx, cy, 16 + beat * 2))
    screen.font = TITLE
    num = str(feed["facts_total"])
    w, h = screen.measure_text(num)
    screen.pen = BG
    screen.text(num, cx - w / 2, cy - h / 2)

    # bottom line: what needs you
    if held:
        centred("%d fact%s waiting for you  >" % (held, "" if held == 1 else "s"), H - 40, GOLD)
    elif feed["recent"]:
        r = feed["recent"][int(t / 5) % len(feed["recent"])]
        lines = wrap(r["claim"], W - 30)
        centred(lines[0] if lines else "", H - 40, DIM)
    draw_footer("shake to sync - spin me")


# ------------------------------------------------------------------ JUDGE
card_index = 0
hold_start = None
hold_kind = None
wrapped_cache = {}


def judge_input():
    global card_index, hold_start, hold_kind, sync_requested
    held = feed["held"]
    if not held:
        return
    card_index %= len(held)
    if badge.pressed(BUTTON_DOWN):
        card_index = (card_index + 1) % len(held)
    if badge.pressed(BUTTON_UP):
        card_index = (card_index - 1) % len(held)
    for kind, button in (("approve", BUTTON_SELECT), ("refuse", BUTTON_BACK)):
        if badge.pressed(button):
            hold_start, hold_kind = badge.ticks, kind
        if hold_kind == kind and badge.released(button):
            hold_start = hold_kind = None
    if hold_start is not None and badge.ticks - hold_start >= HOLD_DECIDE_MS:
        fact = held.pop(card_index)
        queue("decide", {"id": fact["id"], "decision": hold_kind})
        lights_burst(hold_kind, 700)
        toast("approved - stored in the brain" if hold_kind == "approve" else "refused",
              GOOD if hold_kind == "approve" else BAD)
        if hold_kind == "approve":
            feed["facts_total"] += 1
        hold_start = hold_kind = None
        if held:
            card_index %= len(held)
        sync_requested = True


def draw_judge():
    held = feed["held"]
    if not held:
        centred("Inbox zero", 90, GOOD, TITLE)
        centred("The judge isn't holding anything for you.", 130, DIM)
        draw_footer("shake to check again")
        return
    fact = held[card_index % len(held)]
    x, y, w, h = 14, 30, W - 28, H - 70
    # stacked cards behind
    for k in range(min(2, len(held) - 1), 0, -1):
        screen.pen = color.rgb(30, 28, 46)
        screen.shape(shape.rounded_rectangle(x + k * 4, y + k * 4, w, h, 8))
    screen.pen = PANEL_EDGE
    screen.shape(shape.rounded_rectangle(x, y, w, h, 8))
    screen.pen = PANEL
    screen.shape(shape.rounded_rectangle(x + 1, y + 1, w - 2, h - 2, 7))

    screen.font = BODY
    screen.pen = GOLD
    screen.text("HELD %d/%d" % (card_index % len(held) + 1, len(held)), x + 10, y + 8)
    src = "from " + short_source(fact.get("source", "?"))
    sw, _ = screen.measure_text(src)
    screen.pen = DIM
    screen.text(src, x + w - 10 - sw, y + 8)

    key = fact.get("id")
    if key not in wrapped_cache:
        wrapped_cache[key] = (wrap(fact.get("claim", ""), w - 20), wrap(fact.get("reason", ""), w - 20))
    lines, reason = wrapped_cache[key]
    screen.pen = TEXT
    ly = y + 28
    for line in lines[:6]:
        screen.text(line, x + 10, ly)
        ly += 15
    if reason:
        screen.pen = FAINT
        for line in reason[:2]:
            ly += 2
            screen.text(line, x + 10, ly + 4)
            ly += 13

    # hold-to-decide ring
    if hold_start is not None:
        k = min(1.0, (badge.ticks - hold_start) / HOLD_DECIDE_MS)
        pen = GOOD if hold_kind == "approve" else BAD
        screen.pen = color.rgb(0, 0, 0, 140)
        screen.shape(shape.rounded_rectangle(x, y, w, h, 8))
        screen.pen = pen
        screen.shape(shape.arc(W / 2, y + h / 2, 20, 26, 0, 360 * k))
        centred(hold_kind.upper(), y + h / 2 + 32, pen)

    draw_footer("hold SELECT approve - hold BACK refuse - UP/DN")


# ------------------------------------------------------------------ AGENTS
def draw_agents():
    centred("CONNECTED AIs", 30, GOLD)
    y = 52
    for a in feed["agents"][:7]:
        m = a.get("mins_ago", 9999)
        pen = GOOD if m < 15 else (GOLD if m < 240 else FAINT)
        screen.pen = PANEL
        screen.shape(shape.rounded_rectangle(14, y, W - 28, 22, 5))
        if m < 15:
            pulse = (math.sin(badge.ticks / 200) + 1) / 2
            screen.pen = color.rgb(80, 230, 150, int(60 + 80 * pulse))
            screen.shape(shape.circle(28, y + 11, 7))
        screen.pen = pen
        screen.shape(shape.circle(28, y + 11, 4))
        screen.font = BODY
        screen.pen = TEXT
        screen.text(a.get("name", "?")[:22], 40, y + 4)
        label = ago(m)
        lw, _ = screen.measure_text(label)
        screen.pen = DIM
        screen.text(label, W - 24 - lw, y + 4)
        y += 26
    if not feed["agents"]:
        centred("no AIs connected yet", 100, DIM)
    draw_footer("green = used the brain in the last 15 min")


# ------------------------------------------------------------------ FOCUS
class Focus:
    def __init__(self):
        self.active = False
        self.auto = False
        self.started = 0

    def update(self):
        if motion.face_down and not self.active:
            self.active = True
            self.auto = True
            self.started = badge.ticks
            set_backlight(0.1)
        elif self.active and self.auto and not motion.face_down and motion.flat_since is None:
            self.finish()

    def toggle_manual(self):
        if self.active:
            self.finish()
        else:
            self.active = True
            self.auto = False
            self.started = badge.ticks

    def finish(self):
        self.active = False
        mins = (badge.ticks - self.started) // 60000
        if mins >= 1:
            saved["focus_today"] += mins
            saved["focus_total"] += mins
            queue("event", {"kind": "focus", "minutes": mins})
            toast("logged %d min of focus" % mins, GOOD)
            lights_burst("spark", 1200)
        else:
            toast("too short to log", DIM)
        persist()


focus = Focus()


def draw_focus():
    t = badge.ticks
    if focus.active:
        secs = (t - focus.started) // 1000
        cx, cy = W / 2, 108
        screen.pen = color.rgb(150, 110, 255, 40)
        screen.shape(shape.circle(cx, cy, 64))
        screen.pen = VIOLET
        screen.shape(shape.arc(cx, cy, 56, 62, 0, (secs % 60) * 6))
        centred("%02d:%02d" % (secs // 60, secs % 60), cy - 12, TEXT, TITLE)
        centred("deep work", cy + 16, DIM)
        draw_footer("flip face-up (or SELECT) to log it")
    else:
        centred("FOCUS", 46, VIOLET, TITLE)
        centred("Put the badge face-down to start", 86, TEXT)
        centred("a deep-work session. Flip it back", 104, TEXT)
        centred("and the minutes go to Pantheon.", 122, TEXT)
        centred("today %d min - all time %d min" % (saved["focus_today"], saved["focus_total"]), 158, GOLD)
        draw_footer("or press SELECT to start manually")


# ------------------------------------------------------------------ BEACON
try:
    from badgeware import link as badgelink
except ImportError:
    badgelink = None


class Beacon:
    """Swap Pantheon cards with another badge running this app."""

    def __init__(self):
        self.link = None
        self.outgoing = json.dumps({"n": CARD_NAME, "o": CARD_ORG, "u": CARD_LINK}).encode()
        self.reset()

    def reset(self):
        self.parts = {}
        self.chunks = None
        self.sent = 0
        self.got = None
        self.acked = False

    def start(self):
        if self.link is None and badgelink is not None:
            try:
                self.link = badgelink.Link("pantheon")
            except Exception:
                self.link = None

    def stop(self):
        if self.link is not None:
            try:
                self.link.leave()
            except Exception:
                pass

    def update(self):
        if self.link is None:
            return
        try:
            self.link.pump()
            if self.link.linked:
                if self.chunks is None:
                    size = max(1, self.link.capacity() - 3)
                    self.chunks = [self.outgoing[i:i + size] for i in range(0, len(self.outgoing), size)]
                while self.sent < len(self.chunks):
                    msg = b"C" + bytes((self.sent, len(self.chunks))) + self.chunks[self.sent]
                    if not self.link.send(msg):
                        break
                    self.sent += 1
                for m in self.link.receive():
                    self.handle(m)
                if self.got is not None and self.acked:
                    self.finish()
            else:
                if self.sent:
                    self.reset()
            self.link.update()
        except Exception:
            pass

    def handle(self, m):
        kind = m[:1]
        if kind == b"K":
            self.acked = True
        elif kind == b"C" and len(m) >= 3 and self.got is None:
            self.parts[m[1]] = m[3:]
            if len(self.parts) == m[2]:
                try:
                    self.got = json.loads(b"".join(self.parts[i] for i in range(m[2])))
                    self.link.send(b"K")
                except (KeyError, ValueError):
                    self.parts = {}

    def finish(self):
        card = self.got
        leads = saved["leads"]
        leads[:] = [l for l in leads if l.get("n") != card.get("n")]
        leads.insert(0, card)
        del leads[12:]
        queue("event", {"kind": "lead", "name": card.get("n", ""), "org": card.get("o", ""),
                        "link": card.get("u", ""), "where": "badge beacon"})
        toast("met %s" % card.get("n", "someone"), GOOD)
        lights_burst("spark", 1500)
        self.stop()
        self.link = None
        self.reset()


beacon = Beacon()


def draw_beacon():
    t = badge.ticks / 1000
    cx, cy = W / 2, 84
    for k in range(3):
        r = ((t * 30 + k * 22) % 66)
        screen.pen = color.rgb(255, 196, 77, int(180 * (1 - r / 66)))
        screen.shape(shape.circle(cx, cy, r + 4).stroke(2))
    screen.pen = GOLD
    screen.shape(shape.circle(cx, cy, 6))
    if badgelink is None:
        centred("radio link unavailable", 160, BAD)
    elif beacon.link is not None and beacon.link.linked:
        centred("linked - swapping cards...", 160, GOLD)
    else:
        centred("hold near another Pantheon badge", 160, TEXT)
    y = 182
    screen.font = BODY
    for lead in saved["leads"][:2]:
        centred("%s - %s" % (lead.get("n", "?"), lead.get("o", "")), y, DIM)
        y += 14
    draw_footer("%d leads queued for Pantheon" % len(saved["leads"]))


# ------------------------------------------------------------------ loop
def draw_toast():
    if badge.ticks < toast_until:
        screen.font = BODY
        w, _ = screen.measure_text(toast_text)
        screen.pen = color.rgb(0, 0, 0, 220)
        screen.shape(shape.rounded_rectangle((W - w) / 2 - 10, H - 46, w + 20, 22, 6))
        screen.pen = toast_pen
        screen.text(toast_text, (W - w) / 2, H - 42)


def switch_screen(delta):
    global screen_index, screen_changed_at
    old = SCREENS[screen_index]
    screen_index = (screen_index + delta) % len(SCREENS)
    screen_changed_at = badge.ticks
    if old == "BEACON":
        beacon.stop()
        beacon.link = None
    if SCREENS[screen_index] == "BEACON":
        beacon.start()


def update():
    global sync_requested
    dt = min(badge.ticks_delta, 100)

    if motion.update(dt):
        sync_requested = True
        toast("syncing...", GOLD, 900)
    light.update(dt)
    focus.update()
    if not focus.active:
        set_backlight(light.backlight())

    name = SCREENS[screen_index]
    if badge.pressed(BUTTON_LEFT):
        switch_screen(-1)
    elif badge.pressed(BUTTON_RIGHT):
        switch_screen(1)
    elif name == "JUDGE":
        judge_input()
    elif name == "FOCUS" and badge.pressed(BUTTON_SELECT):
        focus.toggle_manual()
    elif name == "PULSE" and badge.pressed(BUTTON_SELECT) and feed["held"]:
        switch_screen(1)

    if name == "BEACON":
        beacon.update()

    if not focus.active and (sync_requested or badge.ticks - last_sync > SYNC_EVERY_MS):
        sync()

    draw_background()
    name = SCREENS[screen_index]
    if name == "PULSE":
        draw_pulse()
    elif name == "JUDGE":
        draw_judge()
    elif name == "AGENTS":
        draw_agents()
    elif name == "FOCUS":
        draw_focus()
    elif name == "BEACON":
        draw_beacon()
    draw_header()
    draw_toast()
    update_lights()


def on_exit():
    badge.caselights(0)
    beacon.stop()
    if original_backlight is not None:
        set_backlight(original_backlight)
    persist()


run(update)
