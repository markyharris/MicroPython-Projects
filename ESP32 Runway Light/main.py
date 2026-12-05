# Runway Light v2 - main.
#
# Shows one airport's METAR flight category as a color on an addressable
# LED - built for a single 12 V WS2811 high-power pixel module bolted to the
# metal bracket inside a runway light lens, and still able to drive a strip.
#
# What v2 changes from v1, and why:
#   - One pixel at a capped brightness instead of a 50-LED strip at 100%:
#     the strip build cooked its wires and embrittled its plastic inside
#     the sealed globe. Brightness is the heat control, and a chip
#     temperature derate backs it up.
#   - METARs come from aviationweather.gov's JSON API (v1's XML dataserver
#     feed and its XML libraries are gone).
#   - Settings live on an admin page (and in runway_config.json), not in
#     edited code variables.
#   - Failures degrade instead of rebooting: a failed fetch keeps the last
#     category, three failures stop trusting it, the watchdog catches true
#     hangs, and only repeated loop errors restart the board.
#   - Standard fittings from Mark's other builds: setup-AP re-homing,
#     hourly update check with manual apply, /api/status for Project
#     Finder, and the boot IP blink code on the pixel.

import gc
import machine
import neopixel
import ntptime
import os
import time

import admin
import config as config_mod
import metar
import version as version_mod
import wifimgr

try:
    import esp32
except Exception:
    esp32 = None

# Flight-category colors (v1 values, unchanged).
VFR_COLOR = (0, 255, 0)        # green
MVFR_COLOR = (0, 0, 255)       # blue
IFR_COLOR = (255, 0, 0)        # red
LIFR_COLOR = (153, 0, 153)     # magenta
NOWX_COLOR = (15, 15, 15)      # grey - no weather
LIGHTNING_COLOR = (200, 200, 10)  # yellow
OFF_COLOR = (0, 0, 0)
WHITE = (255, 255, 255)

FC_COLORS = {
    "VFR": VFR_COLOR,
    "MVFR": MVFR_COLOR,
    "IFR": IFR_COLOR,
    "LIFR": LIFR_COLOR,
}

# Thermal derate guard rails on the ESP32's internal sensor. It reads high
# and rough, so these are a safety net, not a thermometer: full brightness
# up to the knee, easing to the floor at the hot end.
DERATE_KNEE_F = 175.0
DERATE_HOT_F = 205.0
DERATE_FLOOR = 0.25

# Boot IP blink code: white / amber / violet for the hundreds / tens / ones
# digit of the last IP octet (the Nov 16 house spec).
BLINK_COLORS = ((255, 255, 255), (255, 140, 0), (148, 0, 211))


class State:
    def __init__(self, cfg):
        self.cfg = cfg
        self.cfg_dirty = False
        self.ip = None
        self.ssid = None
        self.rssi = None
        self.category = None
        self.wx = ""
        self.wind_kt = None
        self.gust_kt = None
        self.metar_age_min = None
        self.last_fetch = "not yet"
        self.chip_temp_f = None
        self.update = None
        self.update_msg = ""
        self.want_reboot = False
        self.want_rehome = False
        self.want_update = False
        self.want_update_check = False
        self.boot_ticks = time.ticks_ms()
        self.time_ok = False


st = None
wdt = None
wlan = None
np = None
_derate = 1.0


def _feed():
    if wdt is not None:
        try:
            wdt.feed()
        except Exception:
            pass


def sleep_s(seconds):
    # Sleep in small slices so the watchdog stays fed through long waits.
    end = time.ticks_add(time.ticks_ms(), int(seconds * 1000))
    while time.ticks_diff(end, time.ticks_ms()) > 0:
        _feed()
        time.sleep(0.2)


# ---------- the pixel ----------

def _apply_order(color):
    if st.cfg["color_order"] == "GRB":
        return (color[1], color[0], color[2])
    return color


def _set_raw(color, frac):
    c = _apply_order(color)
    out = (int(c[0] * frac), int(c[1] * frac), int(c[2] * frac))
    for i in range(st.cfg["num_leds"]):
        np[i] = out
    np.write()


def show(color, pct):
    # pct is a percent of full; the thermal derate rides on top of it.
    if pct <= 0:
        _set_raw(OFF_COLOR, 0)
    else:
        _set_raw(color, (pct / 100.0) * _derate)


def _rebuild_pixel():
    global np
    np = neopixel.NeoPixel(machine.Pin(st.cfg["pin"]),
                           st.cfg["num_leds"], timing=1)
    show(OFF_COLOR, 0)


# ---------- time of day / brightness ----------

def _hhmm_to_min(s):
    return int(s[0:2]) * 60 + int(s[3:5])


def is_night():
    if not st.time_ok:
        return False
    t = time.localtime(int(time.time() + st.cfg["tz_offset"] * 3600))
    now = t[3] * 60 + t[4]
    start = _hhmm_to_min(st.cfg["dim_start"])
    end = _hhmm_to_min(st.cfg["bright_start"])
    if start <= end:
        return start <= now < end
    return now >= start or now < end


def brightness_now():
    return st.cfg["dim_pct"] if is_night() else st.cfg["brightness_pct"]


def read_chip_temp():
    global _derate
    st.chip_temp_f = None
    if esp32 is not None:
        try:
            st.chip_temp_f = esp32.raw_temperature()
        except Exception:
            st.chip_temp_f = None
    if not st.cfg["thermal_derate"] or st.chip_temp_f is None:
        _derate = 1.0
        return
    t = st.chip_temp_f
    if t <= DERATE_KNEE_F:
        _derate = 1.0
    elif t >= DERATE_HOT_F:
        _derate = DERATE_FLOOR
    else:
        span = DERATE_HOT_F - DERATE_KNEE_F
        _derate = 1.0 - (1.0 - DERATE_FLOOR) * (t - DERATE_KNEE_F) / span


# ---------- startup shows ----------

def blink_ip(ip):
    # Last octet, digit by digit, three repeats, then weather duty.
    try:
        last = int(ip.split(".")[3])
    except Exception:
        return
    digits = (last // 100, (last // 10) % 10, last % 10)
    for _ in range(3):
        for pos in range(3):
            d = digits[pos]
            color = BLINK_COLORS[pos]
            if d == 0:
                show(color, 60)
                sleep_s(0.9)
                show(OFF_COLOR, 0)
                sleep_s(0.25)
            else:
                for _i in range(d):
                    show(color, 60)
                    sleep_s(0.3)
                    show(OFF_COLOR, 0)
                    sleep_s(0.25)
            sleep_s(0.65)
        sleep_s(2.5)
    show(OFF_COLOR, 0)


def _wheel(pos):
    if pos < 85:
        return (pos * 3, 255 - pos * 3, 0)
    if pos < 170:
        pos -= 85
        return (255 - pos * 3, 0, pos * 3)
    pos -= 170
    return (0, pos * 3, 255 - pos * 3)


def rainbow():
    # v1's startup rainbow, bounded: one hue sweep, then done.
    n = st.cfg["num_leds"]
    frac = (brightness_now() / 100.0) * _derate
    if frac <= 0:
        frac = 0.6
    steps = 128
    for j in range(steps):
        _feed()
        base = (j * 256) // steps
        for i in range(n):
            c = _wheel((base + (i * 256) // n) & 255)
            c = _apply_order(c)
            np[i] = (int(c[0] * frac), int(c[1] * frac), int(c[2] * frac))
        np.write()
        time.sleep(0.015)


def fade_white():
    # v1's "new data" cue: a white flash fading out at each good fetch.
    b = brightness_now()
    if b <= 0:
        return
    for step in range(25, -1, -1):
        _feed()
        _set_raw(WHITE, (step / 25.0) * (b / 100.0) * _derate)
        time.sleep(0.02)


# ---------- weather display ----------

def _has_lightning(wx):
    # wx_string tokens are things like "-TSRA" or "VCTS": substring checks
    # catch them all (v1's exact match missed the prefixed forms). No
    # non-thunderstorm phenomenon code contains "TS".
    return ("TS" in wx) or ("LTG" in wx) or ("FC" in wx) or ("SQ" in wx)


def _lightning_flash(color):
    b = brightness_now()
    for _ in range(2):
        show(LIGHTNING_COLOR, b)
        sleep_s(0.2)
        show(color, b)
        sleep_s(0.3)


def display_cycle(seconds):
    end = time.ticks_add(time.ticks_ms(), int(seconds * 1000))
    color = FC_COLORS.get(st.category, NOWX_COLOR)
    while time.ticks_diff(end, time.ticks_ms()) > 0:
        b = brightness_now()
        show(color, b)
        sleep_s(4)
        if st.cfg["show_lightning"] and st.wx and _has_lightning(st.wx):
            _lightning_flash(color)
        if (st.cfg["show_hiwinds"] and st.wind_kt is not None
                and st.wind_kt >= st.cfg["hi_wind_kt"]):
            show(color, b * st.cfg["hi_wind_pct"] / 100.0)
            sleep_s(1)
            show(color, b)
            sleep_s(1)
        _housekeeping()


# ---------- housekeeping ----------

def _wifi_recover():
    print("main: Wi-Fi down - reconnecting")
    while not wlan.isconnected():
        show(NOWX_COLOR, 25)
        sleep_s(1)
        show(OFF_COLOR, 0)
        sleep_s(1)
        if wifimgr.quick_reconnect():
            break
    st.ip = wlan.ifconfig()[0]
    print("main: Wi-Fi back, ip:", st.ip)


def _request_update_mode(mode):
    # GitHub work happens in a bare boot (see boot.py): write the
    # request and restart. The result comes back in a file the next
    # boot loads with _load_update_result().
    try:
        with open("update_request.txt", "w") as f:
            f.write(mode)
    except Exception:
        pass
    print("main: restarting for update", mode)
    sleep_s(1)
    machine.reset()


def _load_update_result():
    try:
        with open("update_result.txt") as f:
            raw = f.read().strip()
    except Exception:
        return
    try:
        os.remove("update_result.txt")
    except Exception:
        pass
    parts = raw.split(":", 2)
    if len(parts) < 3:
        return
    mode, kind, payload = parts
    if mode == "check":
        if kind == "available":
            ver, _, files = payload.partition(":")
            st.update = {"available": True, "version": ver,
                         "changed": [x for x in files.split(",") if x],
                         "error": None, "manifest": None}
        elif kind == "current":
            st.update = {"available": False, "version": payload,
                         "changed": [], "error": None, "manifest": None}
        elif kind == "error":
            st.update = {"available": False, "version": None,
                         "changed": [], "error": payload,
                         "manifest": None}
    elif mode == "apply":
        if kind == "ok":
            st.update = {"available": False, "version": payload,
                         "changed": [], "error": None, "manifest": None}
            st.update_msg = "Update applied."
        elif kind == "current":
            st.update = {"available": False, "version": payload,
                         "changed": [], "error": None, "manifest": None}
        elif kind == "error":
            st.update_msg = "Update failed: " + payload


def _housekeeping():
    if st.cfg_dirty:
        st.cfg_dirty = False
        _rebuild_pixel()
        print("main: settings reloaded")
    if wlan is not None and not wlan.isconnected():
        _wifi_recover()
    if st.want_reboot:
        print("main: reboot requested from admin")
        sleep_s(1)
        machine.reset()
    if st.want_rehome:
        print("main: re-home requested from admin")
        wifimgr.wipe_profiles()
        sleep_s(1)
        machine.reset()
    if st.want_update_check:
        st.want_update_check = False
        _request_update_mode("check")
    if st.want_update:
        st.want_update = False
        _request_update_mode("apply")


def sync_time(tries=3):
    ntptime.host = "pool.ntp.org"
    for _ in range(tries):
        try:
            ntptime.settime()
            st.time_ok = True
            print("main: clock set from NTP")
            return True
        except Exception as e:
            print("main: NTP failed:", e)
            sleep_s(2)
    return False


def _force_setup_check():
    # Holding the BOOT button (GPIO 0) low for ~3 s at power-up wipes the
    # saved Wi-Fi and drops into the setup portal (the ticker pattern).
    try:
        btn = machine.Pin(0, machine.Pin.IN, machine.Pin.PULL_UP)
        if btn.value() == 0:
            t0 = time.ticks_ms()
            while btn.value() == 0:
                if time.ticks_diff(time.ticks_ms(), t0) > 3000:
                    print("main: BOOT held - wiping Wi-Fi profiles")
                    wifimgr.wipe_profiles()
                    return
                time.sleep(0.1)
    except Exception:
        pass


def _start_wdt():
    global wdt
    for timeout in (30000, 15000, 5000):
        try:
            wdt = machine.WDT(id=0, timeout=timeout)
            print("main: watchdog on,", timeout, "ms")
            return
        except Exception:
            wdt = None
    print("main: watchdog unavailable on this build")


def main():
    global st, wlan
    st = State(config_mod.load())
    _force_setup_check()
    _rebuild_pixel()
    led = machine.Pin(2, machine.Pin.OUT)
    led.value(0)

    wlan = wifimgr.get_connection()
    if wlan is None:
        print("main: no network - restarting in 60 s")
        time.sleep(60)
        machine.reset()
    st.ip = wlan.ifconfig()[0]
    try:
        st.ssid = wlan.config("essid")
    except Exception:
        st.ssid = None
    led.value(1)

    _start_wdt()
    _load_update_result()
    admin.start(st)
    sync_time()
    print("main: Runway Light v" + version_mod.VERSION +
          " - admin at http://" + st.ip + "/")
    blink_ip(st.ip)
    rainbow()

    last_ntp_try = time.time()
    first_fetch_done = False
    fetch_fails = 0
    loop_errors = 0
    while True:
        try:
            _housekeeping()
            read_chip_temp()
            try:
                st.rssi = wlan.status("rssi")
            except Exception:
                st.rssi = None
            cfg = st.cfg
            gc.collect()
            data = metar.fetch(cfg["airport"], cfg["metar_max_age_hr"])
            if data is not None:
                st.category = data["category"]
                st.wx = data["wx"]
                st.wind_kt = data["wind_kt"]
                st.gust_kt = data["gust_kt"]
                st.metar_age_min = data["age_min"]
                st.last_fetch = "ok"
                fetch_fails = 0
                loop_errors = 0
                print("main:", cfg["airport"], st.category, "|",
                      st.wx or "no wx", "| wind", st.wind_kt, "kt")
                fade_white()
                if not first_fetch_done:
                    first_fetch_done = True
                    import updater
                    updater.cleanup_backups()
                    del updater
                    import sys
                    sys.modules.pop("updater", None)
                    gc.collect()
            else:
                st.last_fetch = "failed - keeping last"
                fetch_fails += 1
                if fetch_fails >= 3:
                    st.category = None  # stop trusting stale data
            now = time.time()
            if now - last_ntp_try > 3600 and (not st.time_ok
                                              or now - last_ntp_try > 86400):
                last_ntp_try = now
                sync_time(tries=1)
            gc.collect()
            display_cycle(cfg["update_interval_min"] * 60)
        except Exception as e:
            print("main: loop error:", e)
            loop_errors += 1
            if loop_errors >= 5:
                print("main: repeated errors - restarting")
                sleep_s(5)
                machine.reset()
            sleep_s(5)


main()
