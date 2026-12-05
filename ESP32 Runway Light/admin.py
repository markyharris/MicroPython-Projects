# Runway Light v2 - admin web page and Project Finder status endpoint.
#
# Runs in its own thread on port 80. The main loop owns the light and the
# watchdog; this page only records what the owner asks for (settings are
# saved immediately, actions are flagged) and main carries the actions out
# at a safe point in its cycle. Page style follows the house pattern:
# headed sections with an accent color each, sliders with live readouts,
# and every action returning to this page.

import gc
import socket
import time
import ujson
import _thread

import config as config_mod
import version as version_mod
import wifimgr

PORT = 80

FAVICON = (b"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'>"
           b"<rect width='16' height='16' rx='3' fill='#111827'/>"
           b"<circle cx='8' cy='8' r='4.5' fill='#f59e0b'/></svg>")

CAT_STYLE = {
    "VFR": "#16a34a",
    "MVFR": "#2563eb",
    "IFR": "#dc2626",
    "LIFR": "#c026d3",
}

# The page template lives in admin_page.html on the board's
# flash and is read fresh on each page load. As a resident
# constant it held ~13 KB of heap around the clock - heap
# the TLS handshake needs (bench finding, Dec 4, 2026).
PAGE_FILE = "admin_page.html"


def _uptime_s(st):
    try:
        s = time.ticks_diff(time.ticks_ms(), st.boot_ticks) // 1000
        return s if s > 0 else 0
    except Exception:
        return 0


def _fmt_uptime(st):
    s = _uptime_s(st)
    d, s = s // 86400, s % 86400
    h, s = s // 3600, s % 3600
    m = s // 60
    if d:
        return "%dd %dh %dm" % (d, h, m)
    if h:
        return "%dh %dm" % (h, m)
    return "%dm" % m


def _fmt_age(st):
    if st.metar_age_min is None:
        return "-"
    if st.metar_age_min < 90:
        return "%d min" % int(st.metar_age_min)
    return "%.1f h" % (st.metar_age_min / 60.0)


def _fmt_temp(st):
    if st.chip_temp_f is None:
        return "-"
    return "%.0f F" % st.chip_temp_f


def _update_msg(st):
    if st.update_msg:
        return wifimgr._esc(st.update_msg)
    if st.update is None:
        return "Not checked yet this boot."
    if st.update.get("error"):
        return "Last check failed: " + wifimgr._esc(st.update["error"])
    if st.update.get("available"):
        return ("<b>Update available:</b> version %s (%d file(s) changed)"
                % (wifimgr._esc(str(st.update.get("version"))),
                   len(st.update.get("changed", []))))
    return "Up to date (version %s)." % wifimgr._esc(str(st.update.get("version")))


def _ck(on):
    return "checked" if on else ""


def _load_page():
    try:
        with open(PAGE_FILE) as f:
            return f.read()
    except Exception:
        return None


def _page(st):
    cfg = st.cfg
    cat = st.category or "NOWX"
    color = CAT_STYLE.get(cat, "#6b7280")
    wind = "-"
    if st.wind_kt is not None:
        wind = "%d kt" % st.wind_kt
        if st.gust_kt:
            wind += " gusting %d" % st.gust_kt
    order_opts = ""
    for opt in ("GRB", "RGB"):
        sel = " selected" if cfg["color_order"] == opt else ""
        order_opts += '<option value="%s"%s>%s</option>' % (opt, sel, opt)
    page = _load_page()
    if page is None:
        return ("<html><body><h1>Runway Light</h1><p>admin_page.html "
                "is missing from the board - re-upload it and refresh."
                "</p></body></html>")
    repl = {
        "@@VERSION@@": version_mod.VERSION,
        "@@IP@@": st.ip or "-",
        "@@CAT_COLOR@@": color,
        "@@CAT_LABEL@@": cat,
        "@@AIRPORT_NOW@@": wifimgr._esc(cfg["airport"]),
        "@@WX@@": wifimgr._esc(st.wx) if st.wx else "-",
        "@@WIND@@": wind,
        "@@AGE@@": _fmt_age(st),
        "@@FETCH@@": wifimgr._esc(st.last_fetch),
        "@@SSID@@": wifimgr._esc(st.ssid or "-"),
        "@@RSSI@@": str(st.rssi) if st.rssi is not None else "-",
        "@@TEMP@@": _fmt_temp(st),
        "@@UPTIME@@": _fmt_uptime(st),
        "@@MEM@@": "%d KB" % (gc.mem_free() // 1024),
        "@@BRIGHTNESS@@": str(cfg["brightness_pct"]),
        "@@DIM@@": str(cfg["dim_pct"]),
        "@@DIM_START@@": cfg["dim_start"],
        "@@BRIGHT_START@@": cfg["bright_start"],
        "@@PIN@@": str(cfg["pin"]),
        "@@NUM_LEDS@@": str(cfg["num_leds"]),
        "@@ORDER_OPTS@@": order_opts,
        "@@AIRPORT@@": wifimgr._esc(cfg["airport"]),
        "@@INTERVAL@@": str(cfg["update_interval_min"]),
        "@@MAX_AGE@@": str(cfg["metar_max_age_hr"]),
        "@@HI_WIND@@": str(cfg["hi_wind_kt"]),
        "@@HI_WIND_PCT@@": str(cfg["hi_wind_pct"]),
        "@@CK_LIGHTNING@@": _ck(cfg["show_lightning"]),
        "@@CK_HIWINDS@@": _ck(cfg["show_hiwinds"]),
        "@@CK_THERMAL@@": _ck(cfg["thermal_derate"]),
        "@@TZ@@": str(cfg["tz_offset"]),
        "@@CK_AUTOCHECK@@": _ck(cfg["auto_update_check"]),
        "@@UPDATE_MSG@@": _update_msg(st),
    }
    for token in repl:
        page = page.replace(token, repl[token])
    return page


def _status_json(st):
    upd = st.update or {}
    data = {
        "device": "runway-light",
        "name": "Runway Light",
        "version": version_mod.VERSION,
        "ip": st.ip,
        "airport": st.cfg.get("airport", ""),
        "category": st.category or "NOWX",
        "update_available": bool(upd.get("available")),
        "uptime_s": _uptime_s(st),
    }
    return ujson.dumps(data)


def _to_int(fields, key, default):
    try:
        return int(fields[key])
    except Exception:
        return default


def _to_float(fields, key, default):
    try:
        return float(fields[key])
    except Exception:
        return default


def _save(st, body):
    f = wifimgr._parse_form(body)
    cfg = dict(st.cfg)
    cfg["airport"] = f.get("airport", cfg["airport"])
    cfg["pin"] = _to_int(f, "pin", cfg["pin"])
    cfg["num_leds"] = _to_int(f, "num_leds", cfg["num_leds"])
    cfg["color_order"] = f.get("color_order", cfg["color_order"])
    cfg["brightness_pct"] = _to_int(f, "brightness_pct", cfg["brightness_pct"])
    cfg["dim_pct"] = _to_int(f, "dim_pct", cfg["dim_pct"])
    cfg["dim_start"] = f.get("dim_start", cfg["dim_start"])
    cfg["bright_start"] = f.get("bright_start", cfg["bright_start"])
    cfg["hi_wind_kt"] = _to_int(f, "hi_wind_kt", cfg["hi_wind_kt"])
    cfg["hi_wind_pct"] = _to_int(f, "hi_wind_pct", cfg["hi_wind_pct"])
    cfg["update_interval_min"] = _to_int(f, "update_interval_min",
                                        cfg["update_interval_min"])
    cfg["metar_max_age_hr"] = _to_float(f, "metar_max_age_hr",
                                        cfg["metar_max_age_hr"])
    cfg["tz_offset"] = _to_float(f, "tz_offset", cfg["tz_offset"])
    cfg["show_lightning"] = "show_lightning" in f
    cfg["show_hiwinds"] = "show_hiwinds" in f
    cfg["thermal_derate"] = "thermal_derate" in f
    cfg["auto_update_check"] = "auto_update_check" in f
    st.cfg = config_mod.save(cfg)
    st.cfg_dirty = True
    print("admin: settings saved")


def _handle(client, st):
    method, path, body = wifimgr._read_request(client)
    path = path.split("?")[0]
    if path == "/favicon.ico":
        wifimgr._send(client, FAVICON, ctype="image/svg+xml")
    elif path == "/api/status":
        wifimgr._send(client, _status_json(st), ctype="application/json")
    elif path == "/" or path == "":
        wifimgr._send(client, _page(st))
    elif path == "/save" and method == "POST":
        _save(st, body)
        wifimgr._send(client, "", status="303 See Other",
                      extra="Location: /\r\n")
    elif path == "/update-check" and method == "POST":
        # Flag only: the check itself runs in the main loop, where the
        # TLS handshake has the best chance of fitting in RAM. Running
        # it here, in the admin thread, ENOMEM'd on the bench.
        st.want_update_check = True
        st.update_msg = "Restarting to check - refresh in about 30 seconds."
        wifimgr._send(client, "", status="303 See Other",
                      extra="Location: /\r\n")
    elif path == "/update-apply" and method == "POST":
        if st.update and st.update.get("available"):
            st.want_update = True
            st.update_msg = "Restarting to update - refresh in about a minute."
        else:
            st.update_msg = "No update waiting - check first."
        wifimgr._send(client, "", status="303 See Other",
                      extra="Location: /\r\n")
    elif path == "/reboot" and method == "POST":
        st.want_reboot = True
        wifimgr._send(client, "", status="303 See Other",
                      extra="Location: /\r\n")
    elif path == "/rehome" and method == "POST":
        st.want_rehome = True
        wifimgr._send(client, "", status="303 See Other",
                      extra="Location: /\r\n")
    else:
        wifimgr._send(client, "Not found", status="404 Not Found",
                      ctype="text/plain")


def serve(st):
    addr = socket.getaddrinfo("0.0.0.0", PORT)[0][-1]
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(addr)
    srv.listen(2)
    print("admin: listening on port", PORT)
    while True:
        client = None
        try:
            client, _ = srv.accept()
            _handle(client, st)
        except Exception as e:
            # A browser preconnect socket that never sends a request
            # times out here (errno 116) - normal, not an error.
            if not (isinstance(e, OSError) and e.args and e.args[0] == 116):
                print("admin: request error:", e)
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass
            time.sleep(0.1)
        gc.collect()


def start(st):
    # The thread stack comes out of a tight RAM budget on the classic
    # ESP32: 24 KB fit in v2.0.0 and stopped fitting once the ssl module
    # joined the resident set (bench, Dec 4). Walk down a ladder of
    # sizes instead of demanding one.
    for size in (12 * 1024, 8 * 1024, 0):
        try:
            _thread.stack_size(size)
        except Exception:
            pass
        try:
            _thread.start_new_thread(serve, (st,))
            print("admin: thread stack", size or "default")
            return
        except Exception:
            continue
    print("admin: could not start a thread - admin page unavailable")
