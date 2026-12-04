# Runway Light v2 - METAR fetch from aviationweather.gov's JSON API.
# v1 parsed the old XML dataserver feed; the JSON API needs no XML
# libraries on the board and is the feed the FAA documents now.
#
# The fetch is hand-rolled on usocket/ussl with timeouts and a
# Content-Length-bounded read. The bundled urequests reads until the
# server closes the connection, and this server holds it open - one
# fetch took 32 s on the bench, long enough to starve the watchdog.
# Bounded reads return as soon as the body has arrived.

import time
import ujson
import usocket

try:
    import ssl
except ImportError:
    import ussl as ssl

HOST = "aviationweather.gov"
PATH = "/api/data/metar?ids=%s&format=json&hours=%s"
SOCK_TIMEOUT = 10


def _http_get(path):
    """GET https://HOST + path. Returns (status, body bytes)."""
    ai = usocket.getaddrinfo(HOST, 443, 0, usocket.SOCK_STREAM)[0]
    s = usocket.socket(ai[0], ai[1], ai[2])
    try:
        s.settimeout(SOCK_TIMEOUT)
        s.connect(ai[-1])
        s = ssl.wrap_socket(s, server_hostname=HOST)
        s.write(b"GET " + path.encode() + b" HTTP/1.0\r\nHost: " +
                HOST.encode() + b"\r\n\r\n")
        line = s.readline()
        parts = line.split(None, 2)
        status = int(parts[1]) if len(parts) > 1 else 0
        length = None
        while True:
            line = s.readline()
            if not line or line == b"\r\n":
                break
            low = line.lower()
            if low.startswith(b"content-length:"):
                try:
                    length = int(line.split(b":", 1)[1].strip())
                except Exception:
                    length = None
        chunks = []
        got = 0
        while length is None or got < length:
            want = 1024
            if length is not None:
                want = min(want, length - got)
            data = s.read(want)
            if not data:
                break
            chunks.append(data)
            got += len(data)
        return status, b"".join(chunks)
    finally:
        try:
            s.close()
        except Exception:
            pass


def _age_min(m):
    # Prefer reportTime (an ISO string): parsing it into a tuple and
    # running it through mktime keeps the math in the board's own time
    # frame. The API's obsTime is a Unix-epoch count, which is NOT the
    # same frame as MicroPython's time.time() on ESP32 - subtracting
    # them directly gave ages of minus thirty years on the bench.
    rt = m.get("reportTime")
    if isinstance(rt, str) and len(rt) >= 19:
        try:
            tup = (int(rt[0:4]), int(rt[5:7]), int(rt[8:10]),
                   int(rt[11:13]), int(rt[14:16]), int(rt[17:19]), 0, 0)
            return (time.time() - time.mktime(tup)) / 60.0
        except Exception:
            pass
    obs = m.get("obsTime")
    if isinstance(obs, (int, float)) and obs > 0:
        # 946684800 = seconds between the Unix epoch and MicroPython's.
        return (time.time() + 946684800 - obs) / 60.0
    return None


def fetch(airport, max_age_hr):
    """Latest METAR for a station, or None when the fetch itself failed.

    On success returns a dict:
      category  "VFR" / "MVFR" / "IFR" / "LIFR", or None when the station
                reported no category or the report is older than max_age_hr
      wx        weather string ("" when none reported)
      wind_kt   sustained wind in knots (int)
      gust_kt   gust in knots (int) or None
      age_min   minutes since the observation, or None when unknown
      raw       the raw METAR text
    """
    hours = int(max_age_hr) + 2
    try:
        status, body = _http_get(PATH % (airport, hours))
        if status != 200:
            print("metar: HTTP", status)
            return None
        data = ujson.loads(body)
    except Exception as e:
        print("metar: fetch failed:", e)
        return None

    if not isinstance(data, list) or not data:
        return None
    m = data[0]
    if not isinstance(m, dict):
        return None

    age_min = _age_min(m)

    category = m.get("fltCat")
    if age_min is not None and age_min > max_age_hr * 60:
        category = None  # a stale report counts as no weather

    wind = m.get("wspd")
    if not isinstance(wind, (int, float)):
        wind = 0
    gust = m.get("wgst")
    if not isinstance(gust, (int, float)):
        gust = None

    return {
        "category": category,
        "wx": m.get("wxString") or "",
        "wind_kt": int(wind),
        "gust_kt": int(gust) if gust is not None else None,
        "age_min": age_min,
        "raw": m.get("rawOb") or "",
    }
