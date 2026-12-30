"""Builds and drives VOACAP (the voacapl Fortran source in engine/src).

Every number that says how well a path works comes out of that Fortran program.
This file writes its input deck, runs it, and reads the result back.
"""
import math, os, re, shutil, subprocess, sys, tempfile, threading
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "engine", "src")
DATA = os.path.join(HERE, "engine", "itshfbc")
HOME = os.path.join(os.path.expanduser("~"), ".swfinder")
EXE = os.path.join(HOME, "bin", "voacapl")

# VOACAP takes 11 frequencies a run, so two runs cover 2.4 to 26 MHz.
GRID = [2.4, 3.25, 3.95, 4.85, 5.4, 5.95, 6.6, 7.3, 8.3, 9.4, 9.9,
        10.6, 11.7, 12.4, 13.7, 14.6, 15.4, 16.6, 17.7, 19.0, 21.6, 25.8]
REF_KW = 100.0      # every run uses 100 kW into VOA's 17 dBi reference antenna;
REF_DBI = 17.0      # real power and beam are applied afterwards, in dB
RX_ANT = {"wire": "default/isotrope", "whip": "default/swwhip.voa"}


# ---------------------------------------------------------------- building
def built():
    return os.access(EXE, os.X_OK)


def build(log=print):
    gf = shutil.which("gfortran") or next(
        (p for p in ("/opt/homebrew/bin/gfortran", "/usr/local/bin/gfortran") if os.path.exists(p)), None)
    if not gf:
        hint = "brew install gcc" if sys.platform == "darwin" else "install gcc-gfortran (Slackware) or gfortran (Debian)"
        raise RuntimeError("gfortran was not found. On this system: " + hint)
    srcs = [s for s in open(os.path.join(HERE, "engine", "sources.txt")).read().split() if s]
    with tempfile.TemporaryDirectory() as tmp:
        flags = ["-O2", "-std=legacy", "-cpp", "-w", '-DVERSION="0.7.5"', "-J", tmp, "-I", tmp]
        fixed = ["-fno-backslash", "-ffixed-line-length-none", "-fno-sign-zero"]

        def one(s):
            obj = os.path.join(tmp, s.replace("/", "_") + ".o")
            d = os.path.join(SRC, os.path.dirname(s))
            extra = fixed if s.endswith(".for") and not s.startswith("modules/") else []
            r = subprocess.run([gf, *flags, *extra, "-I", d, "-c", os.path.basename(s), "-o", obj],
                               cwd=d, capture_output=True, text=True)
            if r.returncode:
                raise RuntimeError("Compiling %s failed:\n%s" % (s, r.stderr[-1500:]))
            return obj

        mods = [s for s in srcs if s.startswith("modules/")]
        rest = [s for s in srcs if not s.startswith("modules/")]
        log("Compiling VOACAP (%d Fortran files)..." % len(srcs))
        objs = [one(s) for s in mods]            # modules first: the rest use them
        with ThreadPoolExecutor(os.cpu_count() or 2) as ex:
            objs += list(ex.map(one, rest))
        out = os.path.join(tmp, "voacapl")
        r = subprocess.run([gf, "-o", out, *objs], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError("Linking failed:\n" + r.stderr[-1500:])
        os.makedirs(os.path.dirname(EXE), exist_ok=True)
        shutil.copy(out, EXE + ".new")
        os.chmod(EXE + ".new", 0o755)
        os.replace(EXE + ".new", EXE)
    worst = self_test()
    log("Built. Largest SNR difference from VOACAP's own reference output: %g dB" % worst)
    return worst


def self_test():
    """Run VOACAP's bundled test case; return the largest SNR difference in dB."""
    t = os.path.join(HERE, "engine", "test")
    deck = open(os.path.join(t, "test01.dat")).read().replace("\r", "")
    ref = open(os.path.join(t, "test01.out"), encoding="latin-1").read()

    def snr(txt):
        return [int(float(v)) for l in txt.replace("\r", "").split("\n") if l.rstrip().endswith(" SNR")
                for v in l.split()[:-1] if v != "-"]
    a, b = snr(ref), snr(run_deck(deck))
    if not a or len(a) != len(b):
        os.unlink(EXE)
        raise RuntimeError("The compiled engine did not reproduce VOACAP's test case.")
    worst = max(abs(x - y) for x, y in zip(a, b))
    if worst > 3:
        os.unlink(EXE)
        raise RuntimeError("The compiled engine is %d dB off VOACAP's test case, so it was not kept." % worst)
    return worst


# ---------------------------------------------------------------- running
def run_deck(deck):
    base = "/tmp" if os.path.isdir("/tmp") else None    # VOACAP wants short paths
    with tempfile.TemporaryDirectory(prefix="swf", dir=base) as d:
        os.symlink(DATA, os.path.join(d, "i"))
        with open(os.path.join(d, "a.dat"), "w") as f:
            f.write(deck)
        r = subprocess.run([EXE, "--run-dir=" + d, "-s", os.path.join(d, "i"), "a.dat", "a.out"],
                           cwd=d, capture_output=True, text=True, timeout=300)
        out = os.path.join(d, "a.out")
        if r.returncode or not os.path.exists(out):
            raise RuntimeError("VOACAP stopped: " + (r.stderr or r.stdout)[-400:])
        with open(out, encoding="latin-1") as f:
            return f.read()


def _deck(paths, month, ssn, noise, rx, ant):
    o = ["LINEMAX    9999       number of lines-per-page", "COEFFS    CCIR",
         "TIME          1   24    1    1", "MONTH      %4d%5.2f" % month, "SUNSPOT %7.1f" % ssn,
         "ANTENNA       1    1    2   30     0.000[%-21s]%5.1f%10.4f" % ("default/const17.voa", 0, REF_KW),
         "ANTENNA       2    2    2   30     0.000[%-21s]%5.1f%10.4f" % (RX_ANT[ant], 0, 0)]
    ll = lambda v, p, n: "%.2f%s" % (abs(v), p if v >= 0 else n)
    for (la, lo, way) in paths:
        o += ["LABEL     TX                  RX",
              "CIRCUIT   %6s%10s%10s%10s  %s     0" % (ll(la, "N", "S"), ll(lo, "E", "W"),
                                                       ll(rx[0], "N", "S"), ll(rx[1], "E", "W"), way),
              "SYSTEM       1.%4.0f. 3.00  90. 73.0 3.00 0.10" % noise,
              "FPROB      1.00 1.00 1.00 0.00"]
        for g in (GRID[:11], GRID[11:]):
            o += ["FREQUENCY " + "".join("%5.2f" % f for f in g), "METHOD       30    0", "EXECUTE"]
    return "\n".join(o + ["QUIT"]) + "\n"


WANT = {"SNR": "snr", "SNR LW": "lw", "SNR UP": "up", "S DBW": "sig", "MODE": "mode", "TANGLE": "angle"}


def _parse(txt, n):
    """-> for each path, 24 hours of {snr,lw,up,sig,mode,angle: 22 values}, plus muf."""
    blocks, cur = [], None
    for l in txt.replace("\r", "").split("\n"):
        tag = l[66:].strip()
        if tag == "FREQ" and re.match(r"\s+\d+\.0\s*\d", l):
            cur = {"hour": int(float(l[1:6])), "muf": float(l[6:11])}
            blocks.append(cur)
        elif cur is not None and tag in WANT:
            cells = [l[11 + 5 * i:16 + 5 * i].strip() for i in range(11)]
            k = WANT[tag]
            cur[k] = cells if k == "mode" else [float(c) if c not in ("-", "") else None for c in cells]
    if len(blocks) != n * 48:
        raise RuntimeError("Unexpected VOACAP output: %d blocks for %d paths" % (len(blocks), n))
    res = []
    for p in range(n):
        hrs = [None] * 24
        for h in range(24):
            a, b = blocks[p * 48 + h], blocks[p * 48 + 24 + h]
            if a["hour"] != b["hour"]:
                raise RuntimeError("VOACAP output is out of step")
            m = {k: a[k] + b[k] for k in WANT.values()}
            m["muf"] = a["muf"]
            hrs[a["hour"] % 24] = m
        res.append(hrs)
    return res


_cache, _lock = {}, threading.Lock()


def predict(sites, month, ssn, noise, rx, ant):
    """sites: iterable of (lat, lon, 'S'|'L'). Returns {site: 24 hourly dicts}. Cached."""
    base = (month, round(ssn), noise, round(rx[0], 2), round(rx[1], 2), ant)
    keys = {s: base + (round(s[0], 1), round(s[1], 1), s[2]) for s in sites}
    with _lock:
        todo = sorted({k[-3:] for k in keys.values() if k not in _cache})
        chunks = [todo[i:i + 25] for i in range(0, len(todo), 25)]

        def go(c):
            return c, _parse(run_deck(_deck(c, month, round(ssn), noise, rx, ant)), len(c))
        with ThreadPoolExecutor(min(8, os.cpu_count() or 2)) as ex:
            for c, res in ex.map(go, chunks):
                for s, r in zip(c, res):
                    _cache[base + s] = r
        if len(_cache) > 6000:
            keep = set(keys.values())
            for k in [k for k in _cache if k not in keep]:
                del _cache[k]
        return {s: _cache[k] for s, k in keys.items()}


def at(hours, t, mhz):
    """Interpolate the prediction to a time (hours UTC, fractional) and frequency."""
    f = min(max(mhz, GRID[0]), GRID[-1])
    i = next(i for i in range(1, len(GRID)) if f <= GRID[i])
    wf = (f - GRID[i - 1]) / (GRID[i] - GRID[i - 1])
    h0 = int(t) % 24
    wh = t - int(t)
    r = {}
    for k in ("snr", "lw", "up", "sig", "angle"):
        v = []
        for h in (h0, (h0 + 1) % 24):
            a, b = hours[h][k][i - 1], hours[h][k][i]
            v.append(a + (b - a) * wf)
        r[k] = v[0] + (v[1] - v[0]) * wh
    near = hours[h0 if wh < .5 else (h0 + 1) % 24]
    r["mode"] = near["mode"][i if wf >= .5 else i - 1]
    r["muf"] = hours[h0]["muf"] * (1 - wh) + hours[(h0 + 1) % 24]["muf"] * wh
    return r


def chance(p, adj, need):
    """Share of days in the month the SNR should reach `need` (dB-Hz), as VOACAP's REL does it:
    a two-sided normal curve through the median and the decile spreads."""
    med = p["snr"] + adj
    sd = max((p["lw"] if need <= med else p["up"]) / 1.28, .5)
    return .5 * (1 + math.erf((med - need) / sd / math.sqrt(2)))


# ---------------------------------------------------------------- geometry
def dist_az(a, b, c, d):
    """Distance in km and bearing in degrees from (a, b) to (c, d)."""
    a, b, c, d = map(math.radians, (a, b, c, d))
    x = math.sin((c - a) / 2) ** 2 + math.cos(a) * math.cos(c) * math.sin((d - b) / 2) ** 2
    y = math.atan2(math.sin(d - b) * math.cos(c),
                   math.cos(a) * math.sin(c) - math.sin(a) * math.cos(c) * math.cos(d - b))
    return 12742 * math.asin(min(1, math.sqrt(x))), math.degrees(y) % 360


def polar_share(a, b, c, d, long=False):
    """Share of the path above 58 deg geomagnetic latitude (centred dipole, pole 80.7N 72.7W)."""
    def v(la, lo):
        la, lo = math.radians(la), math.radians(lo)
        return (math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la))
    p, q, pole = v(a, b), v(c, d), v(80.7, -72.7)
    w = math.acos(max(-1, min(1, sum(x * y for x, y in zip(p, q)))))
    if w < 1e-3 or math.pi - w < 1e-3:
        return 0.0
    n, hit = 40, 0
    for i in range(n + 1):
        t = i / n * (w - 2 * math.pi if long else w)
        k1, k2 = math.sin(w - t) / math.sin(w), math.sin(t) / math.sin(w)
        z = sum((k1 * x + k2 * y) * m for x, y, m in zip(p, q, pole))
        hit += abs(z) > math.sin(math.radians(58))
    return hit / (n + 1)
