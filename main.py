import gc
import asyncio
import machine
import micropython
import random
import time

from micropython import const
from picovector import ANTIALIAS_FAST, PicoVector
from presto import Presto


try:
    machine.freq(264000000)
except Exception:
    pass

try:
    import rp2
    try:
        from secrets import WIFI_COUNTRY
    except Exception:
        WIFI_COUNTRY = "CA"
    rp2.country(WIFI_COUNTRY)
except Exception as err:
    print("WiFi country setup failed:", err)


GRID_W = const(120)
GRID_H = const(120)
CELL = const(2)
CELLS = const(GRID_W * GRID_H)
BLACK_INDEX = const(0)
FADE_LEVELS = const(31)
LIVE_START = const(32)
LIVE_LEVELS = const(48)
FAMILY_COUNT = const(5)

STEP_MS = const(70)
STALE_LIMIT = const(36)
RESEED_LIMIT = const(96)
TOUCH_DEBOUNCE_MS = const(260)
TIME_SCALE = const(1)
TIME_SPACING = const(1)
TIME_OFFSET_PATH = "/time_offset.txt"
TZ_OFFSET_PATH = "/tz_offset.txt"
TIME_ARM_PATH = "/time_arm.txt"
LAST_NTP_OK_PATH = "/last_ntp_ok.txt"
CLOCK_FONT = "Roboto-Medium.af"
DEFAULT_UTC_OFFSET_SECONDS = const(-7 * 60 * 60)
NTP_SYNC_INTERVAL_MS = const(6 * 60 * 60 * 1000)


presto = Presto(ambient_light=False)
presto.set_backlight(1.0)
display = presto.display
WIDTH, HEIGHT = display.get_bounds()
vector = PicoVector(display)
vector.set_antialiasing(ANTIALIAS_FAST)

current = bytearray(CELLS)
next_cells = bytearray(CELLS)
energy = bytearray(CELLS)
age = bytearray(CELLS)
shade = bytearray(CELLS)
cell_family = bytearray(CELLS)
next_family = bytearray(CELLS)

palette_index = 0
density_index = 1
paused = False
screen_off = False
last_touch_ms = 0
last_step_ms = 0
frame = 0
stale_frames = 0
previous_population = 0
clock_epoch = None
clock_tick_base = 0
last_ntp_sync_ms = 0 - NTP_SYNC_INTERVAL_MS
clock_bounds = (WIDTH - 72, HEIGHT - 22, 72, 22)


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def gamma(v):
    return v * v


def make_palette(fade_a, fade_b, live_a, live_b, live_c, hot):
    pens = [display.create_pen(0, 0, 0)]

    for i in range(1, FADE_LEVELS + 1):
        t = i / FADE_LEVELS
        base = mix(fade_a, fade_b, t)
        brightness = gamma(t) * 0.70
        pens.append(display.create_pen(
            int(base[0] * brightness),
            int(base[1] * brightness),
            int(base[2] * brightness),
        ))

    for i in range(LIVE_LEVELS):
        t = i / (LIVE_LEVELS - 1)
        if t < 0.48:
            base = mix(live_a, live_b, t / 0.48)
        elif t < 0.82:
            base = mix(live_b, live_c, (t - 0.48) / 0.34)
        else:
            base = mix(live_c, hot, (t - 0.82) / 0.18)

        lift = 0.58 + gamma(t) * 0.38
        pens.append(display.create_pen(
            min(238, int(base[0] * lift)),
            min(238, int(base[1] * lift)),
            min(238, int(base[2] * lift)),
        ))

    return pens


PALETTES = (
    make_palette(
        (32, 0, 0), (255, 0, 0),
        (198, 73, 109), (255, 0, 0), (198, 73, 109), (255, 0, 0),
    ),
    make_palette(
        (24, 6, 14), (198, 73, 109),
        (255, 0, 0), (198, 73, 109), (255, 0, 0), (198, 73, 109),
    ),
    make_palette(
        (20, 8, 28), (140, 83, 162),
        (198, 73, 109), (140, 83, 162), (81, 71, 210), (140, 83, 162),
    ),
    make_palette(
        (8, 6, 36), (81, 71, 210),
        (140, 83, 162), (81, 71, 210), (140, 83, 162), (81, 71, 210),
    ),
    make_palette(
        (0, 0, 36), (0, 0, 255),
        (81, 71, 210), (0, 0, 255), (81, 71, 210), (0, 0, 255),
    ),
)

TIME_SHADOW = display.create_pen(4, 6, 16)
TIME_TEXT = display.create_pen(140, 83, 162)
clock_vector_enabled = True

try:
    vector.set_font(CLOCK_FONT, 14)
except Exception:
    clock_vector_enabled = False


def active_palette():
    return PALETTES[palette_index]


def load_int(path):
    try:
        with open(path, "r") as f:
            return int(f.read().strip())
    except Exception:
        return None


def load_utc_offset():
    offset = load_int(TZ_OFFSET_PATH)
    if offset is not None:
        return offset

    try:
        from secrets import UTC_OFFSET_SECONDS
        return UTC_OFFSET_SECONDS
    except Exception:
        return DEFAULT_UTC_OFFSET_SECONDS


utc_offset_seconds = load_utc_offset()


def set_clock_epoch(epoch):
    global clock_epoch, clock_tick_base
    clock_epoch = epoch
    clock_tick_base = time.ticks_ms()


def save_clock_epoch(epoch):
    try:
        with open(TIME_OFFSET_PATH, "w") as f:
            f.write(str(epoch))
    except Exception:
        pass


def load_armed_clock_epoch():
    try:
        with open(TIME_ARM_PATH, "r") as f:
            f.read()
    except Exception:
        return None

    try:
        import os
        os.remove(TIME_ARM_PATH)
    except Exception:
        pass

    return load_int(TIME_OFFSET_PATH)


armed_epoch = load_armed_clock_epoch()
if armed_epoch is not None:
    set_clock_epoch(armed_epoch)


def sync_ntp(force=False):
    global last_ntp_sync_ms

    now = time.ticks_ms()
    if not force and time.ticks_diff(now, last_ntp_sync_ms) < NTP_SYNC_INTERVAL_MS:
        return False
    last_ntp_sync_ms = now

    try:
        if not presto.wifi.isconnected():
            connected = asyncio.get_event_loop().run_until_complete(
                presto.wifi.connect(timeout=12, retries=2)
            )
            if not connected:
                return False

        import ntptime
        ntptime.settime()
        local_epoch = time.time() + utc_offset_seconds
        set_clock_epoch(local_epoch)
        save_clock_epoch(local_epoch)
        try:
            with open(LAST_NTP_OK_PATH, "w") as f:
                f.write(str(local_epoch))
        except Exception:
            pass
        try:
            import os
            os.remove(TIME_ARM_PATH)
        except Exception:
            pass
        return True
    except Exception as err:
        print("NTP sync failed:", err)
        return False


def local_time_tuple():
    if clock_epoch is not None:
        elapsed = time.ticks_diff(time.ticks_ms(), clock_tick_base) // 1000
        now = time.localtime(clock_epoch + elapsed)
    else:
        return None

    if now[0] < 2024:
        return None
    return now


def time_12h():
    now = local_time_tuple()
    if now is None:
        return ""

    hour = now[3]
    minute = now[4]
    suffix = "AM" if hour < 12 else "PM"
    hour = hour % 12
    if hour == 0:
        hour = 12
    return "{}:{:02d} {}".format(hour, minute, suffix)


@micropython.viper
def evolve(cur: ptr8, nxt: ptr8, en: ptr8, ag: ptr8, sh: ptr8, fam: ptr8, nfam: ptr8, width: int, height: int) -> int:
    population = 0
    changes = 0
    y = 0

    while y < height:
        ym = height - 1 if y == 0 else y - 1
        yp = 0 if y == height - 1 else y + 1
        row = y * width
        row_m = ym * width
        row_p = yp * width
        x = 0

        while x < width:
            xm = width - 1 if x == 0 else x - 1
            xp = 0 if x == width - 1 else x + 1
            idx = row + x

            i0 = row_m + xm
            i1 = row_m + x
            i2 = row_m + xp
            i3 = row + xm
            i4 = row + xp
            i5 = row_p + xm
            i6 = row_p + x
            i7 = row_p + xp

            neighbours = (
                int(cur[i0]) + int(cur[i1]) + int(cur[i2]) +
                int(cur[i3]) + int(cur[i4]) +
                int(cur[i5]) + int(cur[i6]) + int(cur[i7])
            )

            was_alive = int(cur[idx])
            alive = 0
            if was_alive != 0:
                if neighbours == 2 or neighbours == 3:
                    alive = 1
            elif neighbours == 3:
                alive = 1

            nxt[idx] = alive
            if alive != was_alive:
                changes += 1

            family = int(fam[idx])

            if alive != 0:
                population += 1
                a = int(ag[idx])
                if was_alive != 0:
                    a += 1
                    if a > 255:
                        a = 255
                else:
                    a = 1
                    c0 = 0
                    c1 = 0
                    c2 = 0
                    c3 = 0
                    c4 = 0

                    if int(cur[i0]) != 0:
                        f = int(fam[i0])
                        if f == 0:
                            c0 += 1
                        elif f == 1:
                            c1 += 1
                        elif f == 2:
                            c2 += 1
                        elif f == 3:
                            c3 += 1
                        else:
                            c4 += 1
                    if int(cur[i1]) != 0:
                        f = int(fam[i1])
                        if f == 0:
                            c0 += 1
                        elif f == 1:
                            c1 += 1
                        elif f == 2:
                            c2 += 1
                        elif f == 3:
                            c3 += 1
                        else:
                            c4 += 1
                    if int(cur[i2]) != 0:
                        f = int(fam[i2])
                        if f == 0:
                            c0 += 1
                        elif f == 1:
                            c1 += 1
                        elif f == 2:
                            c2 += 1
                        elif f == 3:
                            c3 += 1
                        else:
                            c4 += 1
                    if int(cur[i3]) != 0:
                        f = int(fam[i3])
                        if f == 0:
                            c0 += 1
                        elif f == 1:
                            c1 += 1
                        elif f == 2:
                            c2 += 1
                        elif f == 3:
                            c3 += 1
                        else:
                            c4 += 1
                    if int(cur[i4]) != 0:
                        f = int(fam[i4])
                        if f == 0:
                            c0 += 1
                        elif f == 1:
                            c1 += 1
                        elif f == 2:
                            c2 += 1
                        elif f == 3:
                            c3 += 1
                        else:
                            c4 += 1
                    if int(cur[i5]) != 0:
                        f = int(fam[i5])
                        if f == 0:
                            c0 += 1
                        elif f == 1:
                            c1 += 1
                        elif f == 2:
                            c2 += 1
                        elif f == 3:
                            c3 += 1
                        else:
                            c4 += 1
                    if int(cur[i6]) != 0:
                        f = int(fam[i6])
                        if f == 0:
                            c0 += 1
                        elif f == 1:
                            c1 += 1
                        elif f == 2:
                            c2 += 1
                        elif f == 3:
                            c3 += 1
                        else:
                            c4 += 1
                    if int(cur[i7]) != 0:
                        f = int(fam[i7])
                        if f == 0:
                            c0 += 1
                        elif f == 1:
                            c1 += 1
                        elif f == 2:
                            c2 += 1
                        elif f == 3:
                            c3 += 1
                        else:
                            c4 += 1

                    family = 0
                    best = c0
                    if c1 > best:
                        family = 1
                        best = c1
                    if c2 > best:
                        family = 2
                        best = c2
                    if c3 > best:
                        family = 3
                        best = c3
                    if c4 > best:
                        family = 4

                nfam[idx] = family
                ag[idx] = a
                en[idx] = 255

                bucket = (a >> 2) + ((neighbours - 2) << 1)
                if bucket > LIVE_LEVELS - 1:
                    bucket = LIVE_LEVELS - 1
                if bucket < 0:
                    bucket = 0
                sh[idx] = LIVE_START + bucket
            else:
                nfam[idx] = family
                ag[idx] = 0
                e = (int(en[idx]) * 214) >> 8
                en[idx] = e
                if e > 6:
                    bucket = e >> 3
                    if bucket > FADE_LEVELS:
                        bucket = FADE_LEVELS
                    sh[idx] = bucket
                else:
                    sh[idx] = BLACK_INDEX

            x += 1

        y += 1

    total = width * height
    i = 0
    while i < total:
        cur[i] = nxt[i]
        fam[i] = nfam[i]
        i += 1

    return (population << 16) | changes


def clear_world():
    current[:] = b"\x00" * CELLS
    next_cells[:] = b"\x00" * CELLS
    energy[:] = b"\x00" * CELLS
    age[:] = b"\x00" * CELLS
    shade[:] = b"\x00" * CELLS
    cell_family[:] = b"\x00" * CELLS
    next_family[:] = b"\x00" * CELLS


def plant(x, y, family=None):
    if 0 <= x < GRID_W and 0 <= y < GRID_H:
        idx = y * GRID_W + x
        current[idx] = 1
        energy[idx] = 255
        age[idx] = 1
        shade[idx] = LIVE_START
        if family is None:
            family = ((x // 24) + (y // 24)) % FAMILY_COUNT
        cell_family[idx] = family


def stamp(x, y, pattern, family=None):
    if family is None:
        family = ((x // 24) + (y // 24)) % FAMILY_COUNT
    for dy, row in enumerate(pattern):
        for dx, cell in enumerate(row):
            if cell == "1":
                plant((x + dx) % GRID_W, (y + dy) % GRID_H, family)


def seed_world(clear=True):
    global previous_population, stale_frames

    if clear:
        clear_world()

    thresholds = (42, 62, 78)
    threshold = thresholds[density_index]

    for i in range(CELLS):
        if random.getrandbits(8) < threshold:
            current[i] = 1
            energy[i] = 255
            age[i] = random.getrandbits(4) + 1
            shade[i] = LIVE_START + min(LIVE_LEVELS - 1, age[i] >> 2)
            x = i % GRID_W
            y = i // GRID_W
            cell_family[i] = ((x // 24) + (y // 24) + random.randrange(2)) % FAMILY_COUNT

    stamp(random.randrange(GRID_W), random.randrange(GRID_H), ("010", "001", "111"), random.randrange(FAMILY_COUNT))
    stamp(random.randrange(GRID_W), random.randrange(GRID_H), ("11111",), random.randrange(FAMILY_COUNT))
    stamp(random.randrange(GRID_W), random.randrange(GRID_H), ("0110", "1001", "1001", "0110"), random.randrange(FAMILY_COUNT))

    previous_population = 0
    stale_frames = 0


def inject_bloom(count):
    for _ in range(count):
        cx = random.randrange(GRID_W)
        cy = random.randrange(GRID_H)
        stamp(cx, cy, ("010", "111", "010"), random.randrange(FAMILY_COUNT))


def render():
    display.set_pen(PALETTES[0][0])
    display.clear()

    for y in range(GRID_H):
        row = y * GRID_W
        sy = y * CELL
        x = 0
        while x < GRID_W:
            colour = shade[row + x]
            if colour == 0:
                x += 1
                continue

            family = (cell_family[row + x] + palette_index) % FAMILY_COUNT
            start = x
            x += 1
            while x < GRID_W and shade[row + x] == colour and ((cell_family[row + x] + palette_index) % FAMILY_COUNT) == family:
                x += 1

            display.set_pen(PALETTES[family][colour])
            sx = start * CELL
            span = (x - start) * CELL
            display.pixel_span(sx, sy, span)
            display.pixel_span(sx, sy + 1, span)


def draw_time():
    global clock_bounds

    text = time_12h()
    if not text:
        clock_bounds = (WIDTH - 72, HEIGHT - 22, 72, 22)
        return

    if clock_vector_enabled:
        vector.set_font_size(14)
        _, _, text_w, text_h = vector.measure_text(text)
        x = WIDTH - int(text_w) - 4
        y = HEIGHT - int(text_h) - 3
        clock_bounds = (x - 4, y - 4, int(text_w) + 8, int(text_h) + 8)

        display.set_pen(TIME_SHADOW)
        vector.text(text, x + 1, y + 1)
        display.set_pen(TIME_TEXT)
        vector.text(text, x, y)
    else:
        display.set_font("bitmap8")
        text_w = display.measure_text(text, TIME_SCALE, TIME_SPACING)
        x = WIDTH - text_w - 4
        y = HEIGHT - 12
        clock_bounds = (x - 4, y - 4, text_w + 8, 16)

        display.set_pen(TIME_SHADOW)
        display.text(text, x + 1, y + 1, WIDTH, scale=TIME_SCALE, spacing=TIME_SPACING)
        display.set_pen(TIME_TEXT)
        display.text(text, x, y, WIDTH, scale=TIME_SCALE, spacing=TIME_SPACING)


def update_leds(population):
    density = population / CELLS
    level = min(0.70, 0.08 + density * 5.0)
    base_hue = ((time.ticks_ms() // 45) % 360) / 360.0

    if palette_index == 1:
        base_hue = (0.78 + base_hue * 0.08) % 1.0
    elif palette_index == 2:
        base_hue = (0.66 + base_hue * 0.05) % 1.0
    else:
        base_hue = (0.00 + base_hue * 0.04) % 1.0

    for i in range(7):
        presto.set_led_hsv(i, (base_hue + i * 0.035) % 1.0, 0.95, level)


def in_clock_bounds(x, y):
    bx, by, bw, bh = clock_bounds
    return bx <= x < bx + bw and by <= y < by + bh


def handle_touch():
    global palette_index, density_index, paused, screen_off, last_touch_ms

    touch = presto.touch_a
    now = time.ticks_ms()
    if not touch.touched:
        return
    if time.ticks_diff(now, last_touch_ms) < TOUCH_DEBOUNCE_MS:
        return

    last_touch_ms = now
    x = touch.x
    y = touch.y

    if screen_off:
        screen_off = False
        presto.set_backlight(1.0)
        return

    if in_clock_bounds(x, y):
        screen_off = True
        presto.set_backlight(0.0)
        return

    if y < HEIGHT // 4:
        paused = not paused
    elif y > HEIGHT * 3 // 4:
        density_index = (density_index + 1) % 3
        seed_world(True)
    elif x < WIDTH // 3:
        palette_index = (palette_index - 1) % len(PALETTES)
    elif x > WIDTH * 2 // 3:
        palette_index = (palette_index + 1) % len(PALETTES)
    else:
        seed_world(True)


random.seed(time.ticks_ms())
sync_ntp(True)
seed_world(True)
gc.collect()

while True:
    now = time.ticks_ms()
    if not paused and time.ticks_diff(now, last_step_ms) >= STEP_MS:
        last_step_ms = now
        result = evolve(current, next_cells, energy, age, shade, cell_family, next_family, GRID_W, GRID_H)
        population = result >> 16
        changes = result & 0xFFFF

        if changes < 12 or abs(population - previous_population) < 4:
            stale_frames += 1
        else:
            stale_frames = 0

        if population < 48 or population > (CELLS * 7) // 10 or stale_frames > RESEED_LIMIT:
            seed_world(True)
            population = previous_population
        elif stale_frames > STALE_LIMIT:
            inject_bloom(3)
            stale_frames = 0

        previous_population = population

    render()
    draw_time()
    presto.update()
    handle_touch()

    if frame % 6 == 0:
        if screen_off:
            for i in range(7):
                presto.set_led_rgb(i, 0, 0, 0)
        else:
            update_leds(previous_population)
    if frame % 900 == 0:
        sync_ntp(False)
    if frame % 180 == 0:
        gc.collect()
    frame += 1
