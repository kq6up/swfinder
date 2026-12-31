#!/usr/bin/env python3
"""SW Finder: what shortwave stations should I be able to hear right now?

    python3 swfinder.py            start the app and open it in your browser
    python3 swfinder.py --build    (re)compile VOACAP and run its self-test
    python3 swfinder.py --list     print the top 25 in the terminal instead

Needs Python 3.9 or later and gfortran. Nothing else.
"""
import sys
if sys.version_info < (3, 9):
    sys.exit("SW Finder needs Python 3.9 or later.")
import datetime as dt, functools, gzip, json, os, threading, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
import engine, ranking, schedules, logbook

PORT = int(os.environ.get("SWFINDER_PORT", "8073"))
CONF = os.path.join(engine.HOME, "settings.json")
DEFAULT = dict(lat=34.02, lon=-117.29, place="DM14ia", index="sfi", sfi=120.0, ssn=80.0, k=2.0, noise=145,
               antenna="wire", quality="fair", solar_date="")
RANGE = dict(lat=(-90, 90), lon=(-180, 180), sfi=(60, 400), ssn=(0, 400), k=(0, 9))
CHOICE = dict(index=("sfi", "ssn"), noise=(140, 145, 150, 164), antenna=tuple(engine.RX_ANT), quality=tuple(ranking.NEED))

lock, settings = threading.RLock(), dict(DEFAULT)
sched, state = schedules.Schedules(), dict(error="")


@functools.lru_cache(1)
def zips():
    with gzip.open(os.path.join(engine.HERE, "zips.txt.gz"), "rt") as f:
        return {z: (float(la), float(lo)) for z, la, lo in map(str.split, f)}


def find_zip(z):
    """Center of a US ZIP code. PO box ZIPs have no area, so those use the nearest number in the same region."""
    t = zips()
    if z in t:
        return dict(lat=t[z][0], lon=t[z][1], used=z)
    near = min((k for k in t if k[:3] == z[:3]), key=lambda k: abs(int(k) - int(z)), default=None)
    if not near:
        raise ValueError("%s is not a US ZIP code I know. Try a grid square instead." % z)
    return dict(lat=t[near][0], lon=t[near][1], used=near)


def clean(new):
    s = dict(settings)
    for k, v in new.items():
        if k in RANGE:
            v = float(v)
            if not RANGE[k][0] <= v <= RANGE[k][1]:
                raise ValueError("%s must be between %g and %g" % (k.upper(), *RANGE[k]))
            s[k] = v
        elif k in CHOICE:
            if v not in CHOICE[k]:
                raise ValueError("Unknown choice for " + k)
            s[k] = v
        elif k in ("place", "solar_date"):
            s[k] = str(v)[:40]
    return s


def load():
    global settings
    try:
        with open(CONF) as f:
            settings = clean(json.load(f))
    except (OSError, ValueError):
        pass
    reload()


def reload():
    try:
        sched.load(dt.datetime.now(schedules.UTC).date())
        state["error"] = ""
    except Exception as e:
        state["error"] = str(e)


def status():
    return dict(settings=settings, schedule=sched.meta, built=engine.built(), error=state["error"],
                bands=[b[0] for b in schedules.BANDS])


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, kind="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def local(self):
        """Only this computer's own page may talk to the app."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ("127.0.0.1", "localhost") and (self.command == "GET" or self.headers.get("X-SWFinder") == "1")

    def do_GET(self):
        self.handle_any(None)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 30_000_000:
            return self.send(413, dict(error="That file is too big to be a schedule."))
        self.handle_any(self.rfile.read(n))

    def handle_any(self, body):
        global settings
        u = urlparse(self.path)
        if not self.local():
            return self.send(403, dict(error="Not allowed"))
        try:
            if u.path == "/" and body is None:
                with open(os.path.join(engine.HERE, "web", "index.html"), "rb") as f:
                    return self.send(200, f.read(), "text/html; charset=utf-8")
            if u.path == "/api/log" and body is None:
                return self.send(200, dict(entries=logbook.entries()))
            if u.path == "/api/log.csv" and body is None:
                return self.send(200, logbook.export_csv(), "text/csv; charset=utf-8")
            if u.path == "/api/log" and body is not None:
                try:
                    entry = logbook.add(json.loads(body))
                except ValueError as e:
                    return self.send(400, dict(error=str(e)))
                return self.send(201, entry)
            if u.path == "/api/status":
                return self.send(200, status())
            if u.path == "/api/zip":
                return self.send(200, find_zip(parse_qs(u.query).get("z", [""])[0][:5]))
            if u.path == "/api/suggest":
                t = float(parse_qs(u.query).get("t", ["0"])[0])
                when = (dt.datetime.fromtimestamp(t, schedules.UTC) if t else dt.datetime.now(schedules.UTC)).replace(second=0, microsecond=0)
                with lock:
                    if sched.meta.get("season") != schedules.season(when.date())[0] and not t:
                        reload()
                    r = ranking.suggest(sched, when, settings)
                r["time"] = when.timestamp()
                return self.send(200, r)
            if body is None:
                return self.send(404, dict(error="Not found"))
            if u.path == "/api/settings":
                with lock:
                    settings = clean(json.loads(body))
                    os.makedirs(engine.HOME, exist_ok=True)
                    with open(CONF, "w") as f:
                        json.dump(settings, f, indent=1)
                return self.send(200, status())
            if u.path == "/api/build":
                with lock:
                    engine.build()
                return self.send(200, status())
            if u.path == "/api/update":
                done, failed = schedules.update(dt.datetime.now(schedules.UTC).date())
                with lock:
                    reload()
                return self.send(200, dict(status(), done=done, failed=failed))
            if u.path == "/api/upload":
                schedules.save(parse_qs(u.query).get("name", ["file"])[0], body)
                with lock:
                    reload()
                return self.send(200, status())
            self.send(404, dict(error="Not found"))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            self.send(500, dict(error=str(e) or type(e).__name__))


def main():
    if "--build" in sys.argv or not engine.built():
        try:
            engine.build()
        except RuntimeError as e:
            print(e)
            if "--build" in sys.argv or "--list" in sys.argv:
                sys.exit(1)
        if "--build" in sys.argv:
            return
    load()
    if "--list" in sys.argv:
        if not sched.e and not sched.h:
            sys.exit(state["error"] or "No schedules yet. Start the app and press Update schedules.")
        now = dt.datetime.now(schedules.UTC)
        for r in [r for r in ranking.suggest(sched, now, settings)["rows"] if not r["util"] and not r["drm"]][:25]:
            print("%3d%%  %8g  %-24s %-20s %s" % (r["chance"] * 100, r["khz"], r["name"][:24], r["lang"][:20], r["site"][:30]))
        return
    url = "http://127.0.0.1:%d/" % PORT
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    except OSError:
        print("Already running, or port %d is taken. Opening %s" % (PORT, url))
        return webbrowser.open(url)
    print("SW Finder is running at %s   (Ctrl-C to stop)" % url)
    if "--no-browser" not in sys.argv:
        threading.Timer(.4, webbrowser.open, [url]).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
