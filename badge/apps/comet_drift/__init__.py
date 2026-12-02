"""
Comet Drift: tilt the badge to steer a glowing comet through space.

Collect sparks to grow your combo, dodge the drifting black holes,
and watch the case lights flash on every pickup.

Controls:
* Tilt the badge = steer (D-pad works too)
* Select = start / restart, recalibrate "level" while playing
* Back = pause
"""

import os
import sys
import math
import random

APP_DIR = "/system/apps/comet_drift"
try:
    os.chdir(APP_DIR)
    sys.path.insert(0, APP_DIR)
except OSError:
    pass

from badgeware import State

badge.mode(HIRES | VSYNC)
screen.antialias = image.X2

W = screen.width
H = screen.height
GRAVITY = 16384.0  # raw IMU units per 1 g

# ---------------------------------------------------------------- palette
BG = color.rgb(6, 8, 20)
STAR_DIM = color.rgb(90, 100, 140)
STAR_BRIGHT = color.rgb(220, 230, 255)
COMET = color.rgb(255, 245, 220)
COMET_GLOW = color.rgb(120, 200, 255, 70)
HOLE_RIM = color.rgb(170, 80, 255, 140)
HOLE_CORE = color.rgb(0, 0, 0)
TEXT = color.rgb(235, 240, 255)
TEXT_DIM = color.rgb(130, 140, 175)
DANGER = color.rgb(255, 70, 110)
SHADE = color.rgb(0, 0, 0, 170)

SPARK_HUES = (
    color.rgb(255, 210, 60),
    color.rgb(80, 255, 170),
    color.rgb(255, 110, 200),
    color.rgb(110, 190, 255),
)

TITLE_FONT = font.ark
BODY_FONT = font.sins

# ---------------------------------------------------------------- save data
saved = {"best": 0}
try:
    State.load("comet_drift", saved)
except Exception:
    pass

# ---------------------------------------------------------------- world
stars = [(random.randint(0, W - 1), random.randint(0, H - 1), random.random()) for _ in range(70)]

MODE_TITLE = 0
MODE_PLAY = 1
MODE_PAUSE = 2
MODE_OVER = 3

mode = MODE_TITLE
px = W / 2
py = H / 2
vx = 0.0
vy = 0.0
trail = []
sparks = []
holes = []
particles = []
score = 0
combo = 1
combo_timer = 0
lives = 3
invuln_until = 0
play_ms = 0
next_hole_ms = 0
flash = 0.0
new_best = False

# tilt calibration ("level" pose) and smoothed tilt
rest = None
tilt_x = 0.0
tilt_y = 0.0


def calibrate():
    global rest
    reading = badge.imu()[:3]
    rest = list(reading) if any(reading) else None


def read_tilt(dt):
    """Return smoothed (-1..1, -1..1) tilt relative to the calibrated pose."""
    global tilt_x, tilt_y, rest
    ax, ay, az = badge.imu()[:3]
    if not (ax or ay or az):
        return 0.0, 0.0
    if rest is None:
        rest = [ax, ay, az]
    # Left/right roll moves X; tipping the top of the badge toward/away from
    # you changes the Y and Z components, which we fold together.
    tx = -(ax - rest[0]) / GRAVITY * 2.2
    ty = ((az - rest[2]) - (ay - rest[1])) / GRAVITY * 1.6
    if badge.upside_down():
        tx, ty = -tx, -ty
    k = min(1.0, dt / 90)
    tilt_x += (max(-1.0, min(1.0, tx)) - tilt_x) * k
    tilt_y += (max(-1.0, min(1.0, ty)) - tilt_y) * k
    return tilt_x, tilt_y


def spawn_spark():
    for _ in range(10):
        x = random.randint(16, W - 16)
        y = random.randint(28, H - 16)
        if (x - px) ** 2 + (y - py) ** 2 > 60 * 60:
            break
    sparks.append([x, y, random.choice(SPARK_HUES), random.random() * 6.28])


def spawn_hole():
    edge = random.randint(0, 3)
    speed = 18 + min(play_ms / 1000, 90) * 0.6
    if edge == 0:
        x, y = -20, random.randint(30, H - 20)
    elif edge == 1:
        x, y = W + 20, random.randint(30, H - 20)
    elif edge == 2:
        x, y = random.randint(20, W - 20), -20
    else:
        x, y = random.randint(20, W - 20), H + 20
    # aim roughly at the comet, with some wobble
    ang = math.atan2(py - y, px - x) + (random.random() - 0.5) * 0.8
    r = random.randint(9, 15) + min(int(play_ms / 15000), 6)
    holes.append([x, y, math.cos(ang) * speed, math.sin(ang) * speed, r])


def burst(x, y, pen, n=14, power=90):
    for _ in range(n):
        a = random.random() * 6.28
        s = power * (0.3 + random.random())
        particles.append([x, y, math.cos(a) * s, math.sin(a) * s, 1.0, pen])
    if len(particles) > 90:
        del particles[: len(particles) - 90]


def reset_game():
    global mode, px, py, vx, vy, score, combo, combo_timer, lives
    global invuln_until, play_ms, next_hole_ms, new_best
    mode = MODE_PLAY
    px, py = W / 2, H / 2
    vx = vy = 0.0
    trail.clear()
    sparks.clear()
    holes.clear()
    particles.clear()
    for _ in range(4):
        spawn_spark()
    score = 0
    combo = 1
    combo_timer = 0
    lives = 3
    invuln_until = badge.ticks + 1500
    play_ms = 0
    next_hole_ms = 2500
    new_best = False
    calibrate()


def game_over():
    global mode, new_best
    mode = MODE_OVER
    if score > saved["best"]:
        saved["best"] = score
        new_best = True
        try:
            State.save("comet_drift", saved)
        except Exception:
            pass
    burst(px, py, DANGER, 40, 140)


# ---------------------------------------------------------------- simulation
def step(dt_ms):
    global px, py, vx, vy, score, combo, combo_timer, lives
    global invuln_until, play_ms, next_hole_ms, flash
    dt = dt_ms / 1000

    tx, ty = read_tilt(dt_ms)
    dx, dy = badge.direction().x, badge.direction().y
    ax = (tx + dx) * 420
    ay = (ty + dy) * 420

    vx = (vx + ax * dt) * (1 - 1.6 * dt)
    vy = (vy + ay * dt) * (1 - 1.6 * dt)
    px += vx * dt
    py += vy * dt

    # bounce off the walls
    r = 5
    if px < r:
        px, vx = r, abs(vx) * 0.6
    elif px > W - r:
        px, vx = W - r, -abs(vx) * 0.6
    if py < 22 + r:
        py, vy = 22 + r, abs(vy) * 0.6
    elif py > H - r:
        py, vy = H - r, -abs(vy) * 0.6

    trail.append((px, py))
    if len(trail) > 16:
        trail.pop(0)

    # sparks
    for s in sparks[:]:
        s[3] += dt * 4
        if (s[0] - px) ** 2 + (s[1] - py) ** 2 < 13 * 13:
            sparks.remove(s)
            score += combo
            combo = min(combo + 1, 9)
            combo_timer = 2200
            flash = 1.0
            burst(s[0], s[1], s[2])
            spawn_spark()

    if combo_timer > 0:
        combo_timer -= dt_ms
        if combo_timer <= 0:
            combo = 1

    # black holes: drift, pull the comet, and hurt on contact
    play_ms += dt_ms
    next_hole_ms -= dt_ms
    if next_hole_ms <= 0:
        spawn_hole()
        next_hole_ms = max(900, 3200 - play_ms / 25)

    now = badge.ticks
    for h in holes[:]:
        h[0] += h[2] * dt
        h[1] += h[3] * dt
        ddx, ddy = h[0] - px, h[1] - py
        dist2 = ddx * ddx + ddy * ddy
        if dist2 < (h[4] * 5) ** 2 and dist2 > 1:
            pull = 9000 * h[4] / dist2
            d = math.sqrt(dist2)
            vx += ddx / d * pull * dt
            vy += ddy / d * pull * dt
        if dist2 < (h[4] + 3) ** 2 and now > invuln_until:
            lives -= 1
            invuln_until = now + 1800
            burst(px, py, DANGER, 24, 120)
            holes.remove(h)
            vx, vy = -vx, -vy
            if lives <= 0:
                game_over()
                return
            continue
        if h[0] < -60 or h[0] > W + 60 or h[1] < -60 or h[1] > H + 60:
            holes.remove(h)


def step_particles(dt_ms):
    dt = dt_ms / 1000
    for p in particles[:]:
        p[0] += p[2] * dt
        p[1] += p[3] * dt
        p[2] *= 1 - 2.5 * dt
        p[3] *= 1 - 2.5 * dt
        p[4] -= dt * 1.4
        if p[4] <= 0:
            particles.remove(p)


# ---------------------------------------------------------------- drawing
def centred(text, y, pen, fnt=BODY_FONT):
    screen.font = fnt
    w, _ = screen.measure_text(text)
    screen.pen = pen
    screen.text(text, (W - w) / 2, y)


def draw_background():
    screen.pen = BG
    screen.rectangle(0, 0, W, H)
    t = badge.ticks / 1000
    for x, y, tw in stars:
        # gentle parallax drift + twinkle
        sx = (x - t * (4 + tw * 10) - tilt_x * tw * 10) % W
        sy = (y - tilt_y * tw * 10) % H
        twinkle = math.sin(t * 3 + tw * 20) > 0.6
        screen.pen = STAR_BRIGHT if twinkle else STAR_DIM
        screen.rectangle(int(sx), int(sy), 1 + int(tw * 1.5), 1 + int(tw * 1.5))


def draw_holes():
    t = badge.ticks / 1000
    for x, y, _vx, _vy, r in holes:
        screen.pen = color.rgb(120, 40, 200, 40)
        screen.shape(shape.circle(x, y, r * 2.2))
        screen.pen = HOLE_RIM
        screen.shape(shape.circle(x, y, r + 3 + math.sin(t * 6 + x) * 1.5))
        screen.pen = HOLE_CORE
        screen.shape(shape.circle(x, y, r))


def draw_sparks():
    for x, y, pen, phase in sparks:
        size = 5 + math.sin(phase) * 1.5
        screen.pen = pen
        screen.shape(shape.star(x, y, 5, size * 0.45, size))


def draw_particles():
    for x, y, _vx, _vy, life, pen in particles:
        screen.pen = pen
        screen.rectangle(int(x), int(y), 2 if life > 0.5 else 1, 2 if life > 0.5 else 1)


def draw_comet():
    blink = badge.ticks < invuln_until and (badge.ticks // 100) % 2 == 0
    if blink:
        return
    n = len(trail)
    for i, (x, y) in enumerate(trail):
        k = (i + 1) / n
        screen.pen = color.rgb(int(80 + 140 * k), int(150 + 80 * k), 255, int(200 * k))
        screen.shape(shape.circle(x, y, 1 + 4 * k))
    screen.pen = COMET_GLOW
    screen.shape(shape.circle(px, py, 11))
    screen.pen = COMET
    screen.shape(shape.circle(px, py, 5))


def draw_hud():
    screen.pen = SHADE
    screen.rectangle(0, 0, W, 20)
    screen.font = BODY_FONT
    screen.pen = TEXT
    screen.text("%d" % score, 8, 3)
    if combo > 1:
        screen.pen = SPARK_HUES[combo % len(SPARK_HUES)]
        screen.text("x%d" % combo, 60, 3)
    for i in range(lives):
        screen.pen = DANGER
        screen.shape(shape.circle(W - 12 - i * 14, 10, 4))
    screen.pen = TEXT_DIM
    label = "best %d" % saved["best"]
    w, _ = screen.measure_text(label)
    screen.text(label, W - 52 - w, 3)


def draw_title():
    pulse = (math.sin(badge.ticks / 300) + 1) / 2
    centred("COMET DRIFT", 60, TEXT, TITLE_FONT)
    centred("tilt the badge to steer", 110, TEXT_DIM)
    centred("grab sparks, dodge black holes", 130, TEXT_DIM)
    centred("best: %d" % saved["best"], 160, SPARK_HUES[0])
    centred("press SELECT to launch", 195, color.rgb(255, 255, 255, int(120 + 135 * pulse)))


def draw_over():
    screen.pen = SHADE
    screen.rectangle(0, 0, W, H)
    centred("LOST IN SPACE", 70, DANGER, TITLE_FONT)
    centred("score %d" % score, 120, TEXT)
    if new_best:
        centred("NEW BEST!", 145, SPARK_HUES[(badge.ticks // 150) % 4])
    centred("SELECT to fly again", 185, TEXT_DIM)


def draw_pause():
    screen.pen = SHADE
    screen.rectangle(0, 0, W, H)
    centred("PAUSED", 90, TEXT, TITLE_FONT)
    centred("BACK to resume", 140, TEXT_DIM)


def lights():
    global flash
    if mode == MODE_PLAY and flash > 0:
        badge.caselights(flash)
        flash = max(0.0, flash - badge.ticks_delta / 300)
    elif mode == MODE_TITLE:
        badge.caselights((math.sin(badge.ticks / 500) + 1) / 4)
    else:
        badge.caselights(0)


# ---------------------------------------------------------------- loop
def update():
    global mode
    dt_ms = min(badge.ticks_delta, 50)

    if mode == MODE_TITLE:
        read_tilt(dt_ms)
        if badge.pressed(BUTTON_SELECT):
            reset_game()
    elif mode == MODE_PLAY:
        if badge.pressed(BUTTON_BACK):
            mode = MODE_PAUSE
        else:
            if badge.pressed(BUTTON_SELECT):
                calibrate()
            step(dt_ms)
    elif mode == MODE_PAUSE:
        if badge.pressed(BUTTON_BACK) or badge.pressed(BUTTON_SELECT):
            mode = MODE_PLAY
    elif mode == MODE_OVER:
        if badge.pressed(BUTTON_SELECT):
            reset_game()

    step_particles(dt_ms)

    draw_background()
    if mode != MODE_TITLE:
        draw_holes()
        draw_sparks()
        if mode != MODE_OVER:
            draw_comet()
    draw_particles()
    if mode == MODE_TITLE:
        draw_title()
    else:
        draw_hud()
    if mode == MODE_PAUSE:
        draw_pause()
    elif mode == MODE_OVER:
        draw_over()
    lights()


def on_exit():
    badge.caselights(0)


run(update)
