# Runway Light v2 - self-update from this project's GitHub folder.
#
# The pattern from Mark's other MicroPython builds: read the manifest fresh
# from the repo on every check, compare git blob SHA-1 hashes, download only
# what changed, verify every file, then swap the whole set in - main.py last,
# old files kept as .bak until the new build proves itself. A failed
# download or hash check changes nothing on the board. runway_config.json
# and wifi.dat are never in the manifest, so settings and Wi-Fi credentials
# survive every update. Checks flag an update; applying one is always the
# owner's button press on the admin page.

import binascii
import gc
import os
import uhashlib
import ujson
import usocket

try:
    import ssl
except ImportError:
    import ussl as ssl

RAW_BASE = ("https://raw.githubusercontent.com/markyharris/MicroPython-Projects"
            "/main/ESP32%20Runway%20Light/")
MANIFEST_NAME = "update_manifest.json"
SOCK_TIMEOUT = 10
REQUEST_FILE = "update_request.txt"
RESULT_FILE = "update_result.txt"


def _hash_header(h, size):
    h.update(b"blob ")
    h.update(str(size).encode())
    h.update(b"\x00")


def _blob_sha(data):
    h = uhashlib.sha1()
    _hash_header(h, len(data))
    h.update(data)
    return binascii.hexlify(h.digest()).decode()


def _local_sha(path):
    try:
        h = uhashlib.sha1()
        _hash_header(h, os.stat(path)[6])
        with open(path, "rb") as f:
            while True:
                chunk = f.read(1024)
                if not chunk:
                    break
                h.update(chunk)
        return binascii.hexlify(h.digest()).decode()
    except Exception:
        return None


def _https_get(url, feed=None):
    """GET an https URL, hand-rolled like the METAR client: HTTP/1.0,
    Connection: close, 10 s socket timeouts, body read in bounded
    chunks. urequests used to do this job, but its read-until-close
    stalls ~30 s against GitHub's CDN (watchdog abort, Dec 4) and its
    read-all buffering fragments the heap the TLS handshake needs."""
    rest = url.split("://", 1)[1]
    host, _, path = rest.partition("/")
    path = "/" + path
    ai = usocket.getaddrinfo(host, 443, 0, usocket.SOCK_STREAM)[0]
    s = usocket.socket(ai[0], ai[1], ai[2])
    try:
        s.settimeout(SOCK_TIMEOUT)
        s.connect(ai[-1])
        s = ssl.wrap_socket(s, server_hostname=host)
        s.write(b"GET " + path.encode() + b" HTTP/1.0\r\nHost: " +
                host.encode() + b"\r\nConnection: close\r\n\r\n")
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
            if feed:
                feed()
        return status, b"".join(chunks)
    finally:
        try:
            s.close()
        except Exception:
            pass


def _get(url, feed=None):
    try:
        status, body = _https_get(url, feed=feed)
        if status != 200:
            print("update: HTTP", status, url)
            return None
        return body
    except Exception as e:
        print("update: fetch failed:", e)
        return None


def _manifest(feed=None):
    raw = _get(RAW_BASE + MANIFEST_NAME, feed=feed)
    if raw is None:
        return None, "could not reach GitHub"
    try:
        m = ujson.loads(raw)
        if not isinstance(m.get("files"), list):
            raise ValueError("no files list")
        return m, None
    except Exception:
        return None, "bad update manifest"


def check(feed=None):
    """Compare the board against the repo. Returns a dict:
    available (bool), version (repo version string), changed (list of
    board paths), error (str or None)."""
    out = {"available": False, "version": None, "changed": [], "error": None}
    gc.collect()
    manifest, err = _manifest(feed=feed)
    if manifest is None:
        out["error"] = err
        return out
    out["version"] = manifest.get("version")
    out["manifest"] = manifest
    for entry in manifest["files"]:
        if _local_sha(entry["path"]) != entry["sha"]:
            out["changed"].append(entry["path"])
    out["available"] = len(out["changed"]) > 0
    return out


def _drop_new(entries):
    for entry in entries:
        try:
            os.remove(entry["path"] + ".new")
        except Exception:
            pass


def apply(feed=None, manifest=None):
    """Download, verify and swap in every changed file.
    Returns (ok, message). The caller reboots on success.
    Pass the manifest check() already fetched: re-fetching it here
    costs a second TLS handshake right after an admin page render,
    and that handshake is the one that ran out of memory on the
    bench (Dec 4)."""
    gc.collect()
    if manifest is None:
        manifest, err = _manifest(feed=feed)
        if manifest is None:
            return (False, err)
    changed = [e for e in manifest["files"]
               if _local_sha(e["path"]) != e["sha"]]
    if not changed:
        return (True, "already up to date")

    # Phase 1: fetch and verify the whole set before touching a live file.
    for entry in changed:
        if feed:
            feed()
        gc.collect()
        data = _get(RAW_BASE + entry["path"], feed=feed)
        if data is None:
            _drop_new(changed)
            return (False, "download failed: " + entry["path"])
        if _blob_sha(data) != entry["sha"]:
            _drop_new(changed)
            return (False, "hash check failed: " + entry["path"])
        with open(entry["path"] + ".new", "wb") as f:
            f.write(data)
        data = None

    # Phase 2: swap, main.py last, keeping the old files as .bak.
    ordered = [e for e in changed if e["path"] != "main.py"]
    ordered += [e for e in changed if e["path"] == "main.py"]
    for entry in ordered:
        if feed:
            feed()
        path = entry["path"]
        try:
            os.remove(path + ".bak")
        except Exception:
            pass
        try:
            os.rename(path, path + ".bak")
        except Exception:
            pass
        os.rename(path + ".new", path)
    return (True, "updated to " + str(manifest.get("version")))


def run_boot_mode():
    """Run one update check or apply in a bare boot and reset.

    Called from boot.py when REQUEST_FILE exists. GitHub's TLS
    handshake is the fattest memory consumer this project has, and
    in the running program (admin thread, page renders, weather
    fetches) whether it fits is a coin flip - the bench proved it
    both ways within an hour (Dec 4). In a bare boot, with only
    wifimgr and this module loaded, it fits every time. So the
    admin page's Check and Update buttons now just drop the request
    file and reboot; this mode does the network work, leaves the
    outcome in RESULT_FILE for the normal boot to display, and
    resets. Never raises: any failure becomes an error result, and
    the request file is deleted first so a failure cannot loop."""
    import machine

    mode = "check"
    try:
        with open(REQUEST_FILE) as f:
            mode = f.read().strip() or "check"
    except Exception:
        pass
    try:
        os.remove(REQUEST_FILE)
    except Exception:
        pass

    result = "error:unknown"
    try:
        import wifimgr
        wlan = None
        profiles = wifimgr.read_profiles()
        if profiles:
            seen = {}
            for entry in wifimgr._scan():
                try:
                    seen[entry[0].decode("utf-8")] = entry[3]
                except Exception:
                    pass
            for ssid in profiles:
                if ssid in seen and wifimgr.do_connect(ssid,
                                                       profiles[ssid]):
                    wlan = wifimgr.wlan_sta
                    break
        if wlan is None:
            result = "error:no Wi-Fi connection"
        else:
            r = check()
            if r["error"]:
                result = "error:" + r["error"]
            elif mode == "apply":
                if not r["available"]:
                    result = "current:%s:" % r["version"]
                else:
                    ok, msg = apply(manifest=r["manifest"])
                    result = ("ok:%s:" % r["version"]) if ok \
                        else "error:" + msg
            elif r["available"]:
                result = "available:%s:%s" % (
                    r["version"], ",".join(r["changed"]))
            else:
                result = "current:%s:" % r["version"]
    except Exception as e:
        result = "error:%s" % e
    try:
        with open(RESULT_FILE, "w") as f:
            f.write(mode + ":" + result)
    except Exception:
        pass
    machine.reset()


def cleanup_backups():
    # Called by main.py once the new build has run healthily: the .bak
    # safety copies have done their job.
    for folder in (".", "lib"):
        try:
            names = os.listdir(folder)
        except Exception:
            continue
        for name in names:
            if name.endswith(".bak"):
                path = name if folder == "." else folder + "/" + name
                try:
                    os.remove(path)
                except Exception:
                    pass
