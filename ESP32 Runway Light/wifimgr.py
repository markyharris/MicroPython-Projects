# Runway Light v2 - Wi-Fi connection and re-homing portal.
#
# Keeps v1's wifi.dat profile file ("ssid;password" lines), so a board
# upgraded from v1 keeps its network. When no saved network connects, the
# board starts its own access point, "RunwayLight-Setup", with a setup page
# at http://192.168.4.1 - that is how the light moves to a new network or
# owner with no keyboard, monitor or reflash. The page shown after a
# successful join displays the light's new address before it restarts.

import machine
import network
import socket
import time
import _thread

AP_SSID = "RunwayLight-Setup"
PROFILES = "wifi.dat"
AP_IP = "192.168.4.1"

wlan_sta = network.WLAN(network.STA_IF)
wlan_ap = network.WLAN(network.AP_IF)

_scan_ssids = []


# ---------- profiles ----------

def read_profiles():
    profiles = {}
    try:
        with open(PROFILES) as f:
            for line in f:
                line = line.strip("\n")
                if ";" in line:
                    ssid, password = line.split(";", 1)
                    profiles[ssid] = password
    except Exception:
        pass
    return profiles


def write_profiles(profiles):
    with open(PROFILES, "w") as f:
        for ssid, password in profiles.items():
            f.write("%s;%s\n" % (ssid, password))


def wipe_profiles():
    try:
        import os
        os.remove(PROFILES)
    except Exception:
        pass


# ---------- station connection ----------

def do_connect(ssid, password, timeout_s=12):
    wlan_sta.active(True)
    if wlan_sta.isconnected():
        wlan_sta.disconnect()
        time.sleep(0.3)
    print("wifi: connecting to", ssid)
    try:
        if password:
            wlan_sta.connect(ssid, password)
        else:
            wlan_sta.connect(ssid)
    except Exception as e:
        print("wifi: connect error:", e)
        return False
    start = time.time()
    while time.time() - start < timeout_s:
        if wlan_sta.isconnected():
            print("wifi: connected, config:", wlan_sta.ifconfig())
            return True
        time.sleep(0.25)
    print("wifi: timed out on", ssid)
    return False


def _scan():
    # A wedged radio can return an empty scan or raise; toggle and retry once.
    for attempt in (1, 2):
        try:
            wlan_sta.active(True)
            nets = wlan_sta.scan()
            if nets:
                return nets
        except Exception as e:
            print("wifi: scan failed:", e)
        try:
            wlan_sta.active(False)
            time.sleep(0.5)
            wlan_sta.active(True)
        except Exception:
            pass
    return []


def get_connection():
    """Connected WLAN(STA) object, or None. Falls into the setup portal
    when nothing saved connects (the portal restarts the board on success,
    so returning from it without a connection means it could not run)."""
    if wlan_sta.isconnected():
        return wlan_sta
    profiles = read_profiles()
    if profiles:
        seen = {}
        for entry in _scan():
            try:
                seen[entry[0].decode("utf-8")] = entry[3]
            except Exception:
                pass
        # Strongest saved network first.
        candidates = [s for s in profiles if s in seen]
        candidates.sort(key=lambda s: seen[s], reverse=True)
        for ssid in candidates:
            if do_connect(ssid, profiles[ssid]):
                return wlan_sta
    start_portal()
    return wlan_sta if wlan_sta.isconnected() else None


def quick_reconnect():
    """One pass over the saved profiles; used by the main loop after a
    dropout. Returns True when the link is back."""
    if wlan_sta.isconnected():
        return True
    profiles = read_profiles()
    for ssid in profiles:
        if do_connect(ssid, profiles[ssid], timeout_s=8):
            return True
    return wlan_sta.isconnected()


# ---------- small HTTP helpers ----------

def _unquote(s):
    # URL-decode a form value: '+' is a space, %XX is a byte. Hand-rolled
    # (with int(...,16) guarded) so any password character survives.
    out = []
    i = 0
    while i < len(s):
        c = s[i]
        if c == "+":
            out.append(" ")
            i += 1
        elif c == "%" and i + 2 < len(s):
            try:
                out.append(chr(int(s[i + 1:i + 3], 16)))
                i += 3
            except Exception:
                out.append(c)
                i += 1
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _parse_form(body):
    fields = {}
    if not body:
        return fields
    for pair in body.split("&"):
        if "=" in pair:
            k, v = pair.split("=", 1)
            fields[_unquote(k)] = _unquote(v)
        elif pair:
            fields[_unquote(pair)] = ""
    return fields


def _sendall(client, data):
    # send() everywhere; a plain loop instead of socket.sendall, which a
    # few MicroPython ports do not provide.
    while data:
        n = client.send(data)
        if not n:
            break
        data = data[n:]


def _send(client, body, status="200 OK", ctype="text/html", extra=""):
    if isinstance(body, str):
        body = body.encode()
    head = "HTTP/1.0 %s\r\nContent-Type: %s\r\nContent-Length: %d\r\n%s\r\n" % (
        status, ctype, len(body), extra)
    _sendall(client, head.encode())
    if body:
        _sendall(client, body)
    client.close()


def _redirect(client):
    _send(client, "", status="302 Found", extra="Location: http://%s/\r\n" % AP_IP)


def _read_request(client):
    client.settimeout(5.0)
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = client.recv(512)
        if not chunk:
            break
        buf += chunk
    head, _, rest = buf.partition(b"\r\n\r\n")
    lines = head.decode().split("\r\n")
    parts = lines[0].split(" ")
    method = parts[0] if parts else ""
    path = parts[1] if len(parts) > 1 else "/"
    length = 0
    for line in lines[1:]:
        if line.lower().startswith("content-length:"):
            try:
                length = int(line.split(":", 1)[1].strip())
            except Exception:
                length = 0
    body = rest
    while len(body) < length:
        chunk = client.recv(min(512, length - len(body)))
        if not chunk:
            break
        body += chunk
    return method, path, body[:length].decode()


def _esc(s):
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
             .replace('"', "&quot;"))


# ---------- captive DNS ----------

def _dns_thread():
    # Answer every A query with the portal address so phones and laptops
    # pop the setup page on their own. Runs only while the portal is up.
    try:
        udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        udp.bind(("0.0.0.0", 53))
    except Exception as e:
        print("wifi: DNS bind failed:", e)
        return
    while True:
        try:
            data, addr = udp.recvfrom(512)
            if len(data) < 13:
                continue
            resp = bytearray(data)
            resp[2] = 0x81
            resp[3] = 0x80
            resp[6] = 0
            resp[7] = 1  # ANCOUNT = 1
            # Question section ends at the first zero byte after the header.
            i = 12
            while i < len(data) and data[i] != 0:
                i += data[i] + 1
            qend = i + 5  # zero byte + QTYPE + QCLASS
            answer = b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04\xc0\xa8\x04\x01"
            udp.sendto(bytes(resp[:qend]) + answer, addr)
        except Exception:
            pass


# ---------- portal pages ----------

def _page_root():
    global _scan_ssids
    nets = _scan()
    ssids = []
    for entry in nets:
        try:
            s = entry[0].decode("utf-8")
        except Exception:
            continue
        if s and s not in ssids:
            ssids.append(s)
    ssids.sort()
    _scan_ssids = ssids
    rows = []
    for i, s in enumerate(ssids):
        rows.append('<label style="display:block;padding:6px 0">'
                    '<input type="radio" name="net" value="%d"> %s</label>'
                    % (i, _esc(s)))
    return """<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Runway Light Setup</title></head>
<body style="font-family:sans-serif;max-width:480px;margin:24px auto;padding:0 16px">
<h1 style="color:#b45309">Runway Light Setup</h1>
<p>Pick your Wi-Fi network, enter its password, and tap Connect. The light
will join that network and show you its new address.</p>
<form method="post" action="/configure">
%s
<p>Or type a network name (for a hidden network):<br>
<input type="text" name="ssid_manual" style="width:100%%;padding:8px"></p>
<p>Password:<br><input type="password" id="pw" name="password" style="width:100%%;padding:8px"></p>
<p><label><input type="checkbox" onchange="document.getElementById('pw').type=this.checked?'text':'password'"> Show password</label></p>
<p><input type="submit" value="Connect" style="padding:10px 28px;font-size:16px"></p>
</form>
</body></html>""" % ("\n".join(rows) if rows else "<p><i>No networks found in range - type the name below.</i></p>")


def _page_done(ssid, ip):
    return """<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Runway Light - Connected</title></head>
<body style="font-family:sans-serif;max-width:480px;margin:24px auto;padding:0 16px">
<h1 style="color:#15803d">Connected to %s</h1>
<p>The light has joined your network. Its admin page is at:</p>
<p style="font-size:20px;text-align:center"><b>http://%s/</b></p>
<p>Write that address down - it is where you change the airport, brightness
and every other setting. The light restarts in 10 seconds; after that, this
setup network goes away and your device can rejoin your normal Wi-Fi.</p>
</body></html>""" % (_esc(ssid), ip)


def _page_failed(ssid):
    return """<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Runway Light - Not connected</title></head>
<body style="font-family:sans-serif;max-width:480px;margin:24px auto;padding:0 16px">
<h1 style="color:#b91c1c">Could not connect to %s</h1>
<p>Check the password and that the network is in range, then
<a href="/">go back</a> and try again.</p>
</body></html>""" % _esc(ssid)


_CAPTIVE_PATHS = ("generate_204", "hotspot-detect.html", "connecttest.txt",
                  "ncsi.txt", "redirect", "canonical.html", "success.txt",
                  "fwlink", "kindle-wifi/wifiredirect.html")


def start_portal():
    print("wifi: starting setup portal", AP_SSID)
    wlan_sta.active(True)
    wlan_ap.active(True)
    try:
        wlan_ap.config(essid=AP_SSID, authmode=0)
    except Exception as e:
        print("wifi: AP config failed:", e)
    try:
        _thread.start_new_thread(_dns_thread, ())
    except Exception:
        pass
    addr = socket.getaddrinfo("0.0.0.0", 80)[0][-1]
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(addr)
    srv.listen(2)
    print("wifi: portal at http://" + AP_IP + "/")
    while True:
        client = None
        try:
            client, _ = srv.accept()
            method, path, body = _read_request(client)
            path = path.split("?")[0]
            if path == "/" or path == "":
                _send(client, _page_root())
            elif path == "/configure" and method == "POST":
                fields = _parse_form(body)
                ssid = fields.get("ssid_manual", "").strip()
                if not ssid:
                    idx = fields.get("net", "")
                    try:
                        ssid = _scan_ssids[int(idx)]
                    except Exception:
                        ssid = ""
                password = fields.get("password", "")
                if not ssid:
                    _send(client, _page_failed("(no network chosen)"))
                elif do_connect(ssid, password, timeout_s=15):
                    profiles = read_profiles()
                    profiles[ssid] = password
                    write_profiles(profiles)
                    ip = wlan_sta.ifconfig()[0]
                    _send(client, _page_done(ssid, ip))
                    print("wifi: setup complete, restarting")
                    time.sleep(10)
                    machine.reset()
                else:
                    _send(client, _page_failed(ssid))
            elif path.strip("/") in _CAPTIVE_PATHS or path == "/favicon.ico":
                if path == "/favicon.ico":
                    _send(client, "", ctype="image/x-icon")
                else:
                    _redirect(client)
            else:
                _redirect(client)
        except Exception as e:
            print("wifi: portal error:", e)
            if client is not None:
                try:
                    client.close()
                except Exception:
                    pass
