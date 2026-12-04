# Runway Light v2 - settings.
#
# Defaults live here. Anything changed on the admin page is saved to
# runway_config.json on the board and loaded at boot. The self-updater never
# touches runway_config.json (or wifi.dat), so settings and Wi-Fi
# credentials survive every update.

import ujson
import os

CONFIG_FILE = "runway_config.json"

DEFAULTS = {
    "airport": "KFLG",         # station whose METAR drives the light
    "pin": 27,                 # GPIO driving the LED data line
    "num_leds": 1,             # 1 = single high-power pixel module
    "color_order": "GRB",      # "RGB" or "GRB" (WS2811 modules are usually GRB)
    "brightness_pct": 60,      # master brightness, percent (the heat cap)
    "dim_pct": 5,              # brightness percent in the night window (0 = off)
    "dim_start": "21:30",      # night window start, local 24h "HH:MM"
    "bright_start": "06:30",   # night window end
    "hi_wind_kt": 15,          # blink at/above this wind speed
    "hi_wind_pct": 10,         # low-phase brightness percent for the wind blink
    "show_lightning": True,    # flash yellow when lightning is in the METAR
    "show_hiwinds": True,      # blink when winds reach hi_wind_kt
    "update_interval_min": 5,  # minutes between METAR fetches
    "metar_max_age_hr": 2.5,   # older than this counts as no weather
    "tz_offset": -7.0,         # hours from UTC (Arizona = -7 year-round)
    "thermal_derate": True,    # ease brightness down if the chip runs hot
    "auto_update_check": True, # hourly update check (applying stays manual)
}


def _clean(cfg):
    # Keep only known keys, coerced to the right types and clamped to sane
    # ranges, so a hand-edited or half-written config file can never wedge
    # the boot or hurt the hardware.
    out = {}
    for key in DEFAULTS:
        want = DEFAULTS[key]
        val = cfg.get(key, want)
        if isinstance(want, bool):
            out[key] = bool(val)
        elif isinstance(want, float):
            try:
                out[key] = float(val)
            except Exception:
                out[key] = want
        elif isinstance(want, int):
            try:
                out[key] = int(val)
            except Exception:
                out[key] = want
        else:
            out[key] = str(val)
    out["pin"] = max(0, min(39, out["pin"]))
    out["num_leds"] = max(1, min(300, out["num_leds"]))
    out["brightness_pct"] = max(0, min(100, out["brightness_pct"]))
    out["dim_pct"] = max(0, min(100, out["dim_pct"]))
    out["hi_wind_pct"] = max(0, min(100, out["hi_wind_pct"]))
    out["hi_wind_kt"] = max(0, min(150, out["hi_wind_kt"]))
    out["update_interval_min"] = max(1, min(120, out["update_interval_min"]))
    out["metar_max_age_hr"] = max(0.5, min(12.0, out["metar_max_age_hr"]))
    out["tz_offset"] = max(-12.0, min(14.0, out["tz_offset"]))
    if out["color_order"] not in ("RGB", "GRB"):
        out["color_order"] = "GRB"
    out["airport"] = out["airport"].strip().upper()
    if not out["airport"]:
        out["airport"] = "KFLG"
    for key in ("dim_start", "bright_start"):
        if not _valid_hhmm(out[key]):
            out[key] = DEFAULTS[key]
    return out


def _valid_hhmm(s):
    # Hand-rolled "HH:MM" check (no str.isdigit family - kept MicroPython-safe
    # and strict): exactly 5 chars, digits around a colon, in range.
    if not isinstance(s, str) or len(s) != 5 or s[2] != ":":
        return False
    for c in (s[0], s[1], s[3], s[4]):
        if c < "0" or c > "9":
            return False
    hh = int(s[0:2])
    mm = int(s[3:5])
    return 0 <= hh <= 23 and 0 <= mm <= 59


def load():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_FILE) as f:
            saved = ujson.load(f)
        if isinstance(saved, dict):
            cfg.update(saved)
    except Exception:
        pass
    return _clean(cfg)


def save(cfg):
    cfg = _clean(cfg)
    tmp = CONFIG_FILE + ".tmp"
    with open(tmp, "w") as f:
        f.write(ujson.dumps(cfg))
    try:
        os.remove(CONFIG_FILE)
    except Exception:
        pass
    os.rename(tmp, CONFIG_FILE)
    return cfg
