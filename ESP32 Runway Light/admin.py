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
import updater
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

PAGE = """<!DOCTYPE html>
<html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Runway Light</title>
<link rel="icon" href="/favicon.ico">
<style>
body{font-family:sans-serif;background:#f3f4f6;color:#111827;margin:0;padding:16px}
.wrap{max-width:640px;margin:0 auto}
h1{font-size:22px;margin:4px 0}
.sub{color:#6b7280;font-size:13px;margin-bottom:14px}
.sec{background:#fff;border-radius:8px;padding:12px 16px;margin-bottom:14px;
border-left:6px solid #64748b;box-shadow:0 1px 2px rgba(0,0,0,.08)}
.sec h2{font-size:16px;margin:2px 0 10px}
table{width:100%;border-collapse:collapse}
td{padding:5px 4px;vertical-align:middle}
td.k{color:#4b5563;width:42%}
input[type=text],input[type=number]{width:110px;padding:6px}
input[type=time]{padding:6px}
input[type=range]{width:55%}
select{padding:6px}
.btn{padding:9px 20px;font-size:15px;border:0;border-radius:6px;background:#2563eb;color:#fff;cursor:pointer}
.btn.grey{background:#6b7280}
.btn.red{background:#b91c1c}
.btn.green{background:#16a34a}
.dot{display:inline-block;width:12px;height:12px;border-radius:50%;background:@@CAT_COLOR@@}
.note{color:#6b7280;font-size:13px}
</style></head>
<body><div class="wrap">
<h1><span class="dot"></span> Runway Light</h1>
<div class="sub">Firmware @@VERSION@@ &middot; this light: @@IP@@</div>

<div class="sec" style="border-left-color:#64748b"><h2>Status</h2>
<table>
<tr><td class="k">Airport</td><td>@@AIRPORT_NOW@@</td></tr>
<tr><td class="k">Showing</td><td><b style="color:@@CAT_COLOR@@">@@CAT_LABEL@@</b></td></tr>
<tr><td class="k">Weather</td><td>@@WX@@</td></tr>
<tr><td class="k">Wind</td><td>@@WIND@@</td></tr>
<tr><td class="k">METAR age</td><td>@@AGE@@</td></tr>
<tr><td class="k">Last fetch</td><td>@@FETCH@@</td></tr>
<tr><td class="k">Wi-Fi</td><td>@@SSID@@ (@@RSSI@@ dBm)</td></tr>
<tr><td class="k">Chip temperature</td><td>@@TEMP@@</td></tr>
<tr><td class="k">Uptime</td><td>@@UPTIME@@</td></tr>
<tr><td class="k">Free memory</td><td>@@MEM@@</td></tr>
</table></div>

<form method="post" action="/save">
<div class="sec" style="border-left-color:#d97706"><h2>Display</h2>
<table>
<tr><td class="k">Brightness</td><td><input type="range" name="brightness_pct" min="0" max="100" value="@@BRIGHTNESS@@" oninput="this.nextElementSibling.textContent=this.value+'%'"> <span>@@BRIGHTNESS@@%</span></td></tr>
<tr><td class="k">Night brightness</td><td><input type="range" name="dim_pct" min="0" max="100" value="@@DIM@@" oninput="this.nextElementSibling.textContent=this.value+'%'"> <span>@@DIM@@%</span></td></tr>
<tr><td class="k">Night starts</td><td><input type="time" name="dim_start" value="@@DIM_START@@"></td></tr>
<tr><td class="k">Night ends</td><td><input type="time" name="bright_start" value="@@BRIGHT_START@@"></td></tr>
<tr><td class="k">Data pin (GPIO)</td><td><input type="number" name="pin" min="0" max="39" value="@@PIN@@"></td></tr>
<tr><td class="k">LED count</td><td><input type="number" name="num_leds" min="1" max="300" value="@@NUM_LEDS@@"></td></tr>
<tr><td class="k">Color order</td><td><select name="color_order">@@ORDER_OPTS@@</select></td></tr>
</table>
<p class="note">Brightness is the heat control: one high-power pixel at 60% throws
a fraction of the heat the old LED strip did at full power.</p></div>

<div class="sec" style="border-left-color:#0284c7"><h2>Weather</h2>
<table>
<tr><td class="k">Airport</td><td><input type="text" name="airport" maxlength="5" value="@@AIRPORT@@"></td></tr>
<tr><td class="k">Fetch every (minutes)</td><td><input type="number" name="update_interval_min" min="1" max="120" value="@@INTERVAL@@"></td></tr>
<tr><td class="k">Max METAR age (hours)</td><td><input type="number" name="metar_max_age_hr" step="0.5" min="0.5" max="12" value="@@MAX_AGE@@"></td></tr>
<tr><td class="k">High-wind blink at (kt)</td><td><input type="number" name="hi_wind_kt" min="0" max="150" value="@@HI_WIND@@"></td></tr>
<tr><td class="k">Wind blink low level</td><td><input type="range" name="hi_wind_pct" min="0" max="100" value="@@HI_WIND_PCT@@" oninput="this.nextElementSibling.textContent=this.value+'%'"> <span>@@HI_WIND_PCT@@%</span></td></tr>
<tr><td class="k">Lightning flash</td><td><input type="checkbox" name="show_lightning" @@CK_LIGHTNING@@></td></tr>
<tr><td class="k">High-wind blink</td><td><input type="checkbox" name="show_hiwinds" @@CK_HIWINDS@@></td></tr>
<tr><td class="k">Thermal derate</td><td><input type="checkbox" name="thermal_derate" @@CK_THERMAL@@></td></tr>
<tr><td class="k">Time zone offset (hours)</td><td><input type="number" name="tz_offset" step="0.5" min="-12" max="14" value="@@TZ@@"></td></tr>
</table></div>

<div class="sec" style="border-left-color:#16a34a"><h2>Updates</h2>
<table>
<tr><td class="k">Check hourly</td><td><input type="checkbox" name="auto_update_check" @@CK_AUTOCHECK@@></td></tr>
</table>
<p class="note">Checks only flag a waiting update here. Applying it is always
your button press below - the light never updates itself unasked.</p>
<p><input class="btn" type="submit" value="Save settings"></p>
</div>
</form>

<div class="sec" style="border-left-color:#16a34a"><h2>Software update</h2>
<p>@@UPDATE_MSG@@</p>
<form method="post" action="/update-check" style="display:inline">
<input class="btn grey" type="submit" value="Check for updates"></form>
<form method="post" action="/update-apply" style="display:inline"
onsubmit="return confirm('Apply the update now? The light restarts when it is done.')">
<input class="btn green" type="submit" value="Update now"></form>
</div>

<div class="sec" style="border-left-color:#b91c1c"><h2>Actions</h2>
<form method="post" action="/reboot" style="display:inline"
onsubmit="return confirm('Restart the light now?')">
<input class="btn grey" type="submit" value="Reboot"></form>
<form method="post" action="/rehome" style="display:inline"
onsubmit="return confirm('Erase the saved Wi-Fi and restart into the setup portal? Use this to move the light to a new network or owner.')">
<input class="btn red" type="submit" value="Re-home (erase Wi-Fi)"></form>
</div>

</div></body></html>
"""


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
    page = PAGE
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
        st.update = updater.check()
        st.update_msg = ""
        wifimgr._send(client, "", status="303 See Other",
                      extra="Location: /\r\n")
    elif path == "/update-apply" and method == "POST":
        if st.update and st.update.get("available"):
            st.want_update = True
            st.update_msg = "Update starting - the light restarts when done."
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


def start(st):
    # The thread stack comes out of a tight RAM budget on the classic
    # ESP32: 24 KB fit in v2.0.0 and stopped fitting once the ssl module
    # joined the resident set (bench, Dec 4). Walk down a ladder of
    # sizes instead of demanding one.
    for size in (16 * 1024, 12 * 1024, 8 * 1024, 0):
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
