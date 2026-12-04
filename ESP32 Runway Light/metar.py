# Runway Light v2 - METAR fetch from aviationweather.gov's JSON API.
# v1 parsed the old XML dataserver feed; the JSON API needs no XML
# libraries on the board and is the feed the FAA documents now.

import time
import ujson
import urequests

API = "https://aviationweather.gov/api/data/metar?ids=%s&format=json&hours=%s"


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
    resp = None
    try:
        resp = urequests.get(API % (airport, hours))
        if resp.status_code != 200:
            print("metar: HTTP", resp.status_code)
            return None
        data = ujson.loads(resp.text)
    except Exception as e:
        print("metar: fetch failed:", e)
        return None
    finally:
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass

    if not isinstance(data, list) or not data:
        return None
    m = data[0]
    if not isinstance(m, dict):
        return None

    age_min = None
    obs = m.get("obsTime")
    if isinstance(obs, (int, float)) and obs > 0:
        age_min = (time.time() - obs) / 60.0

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
