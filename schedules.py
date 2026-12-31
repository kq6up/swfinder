"""Reads the EiBi and HFCC shortwave schedules and works out what is on the air."""
import datetime as dt, io, os, re, shutil, subprocess, urllib.request, zipfile
from engine import HOME, dist_az

DIR = os.path.join(HOME, "schedules")
UTC = dt.timezone.utc
D2 = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
MON = {m: i + 1 for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}
BANDS = [("120 m", 2300, 2500), ("90 m", 3150, 3400), ("75 m", 3900, 4000), ("60 m", 4750, 5100),
         ("49 m", 5730, 6300), ("41 m", 6850, 7600), ("31 m", 9250, 9999), ("25 m", 11500, 12200),
         ("22 m", 13570, 13870), ("19 m", 15100, 15900), ("16 m", 17450, 17900), ("15 m", 18860, 19030),
         ("13 m", 21430, 21900), ("11 m", 25600, 26100)]
# rough centres of EiBi's target areas, used only to guess whether a beam points this way
TARGET = {"NAm": (42, -98), "ENA": (41, -77), "WNA": (42, -118), "CNA": (41, -95), "CAm": (15, -87), "Car": (18, -70),
          "SAm": (-15, -60), "LAm": (-5, -70), "Eu": (50, 10), "WEu": (48, 2), "EEu": (53, 35), "NEu": (61, 15),
          "SEu": (41, 12), "SEE": (43, 23), "CEu": (50, 14), "Af": (5, 20), "NAf": (28, 8), "SAf": (-28, 25),
          "WAf": (9, -2), "EAf": (1, 38), "CAf": (1, 18), "ME": (30, 45), "NE": (33, 40), "SAs": (22, 78), "SEA": (10, 106),
          "FE": (36, 118), "CAs": (42, 66), "As": (35, 90), "Oc": (-18, 165), "Am": (15, -85), "NIn": (28, 77), "SIn": (12, 78), "EIn": (24, 88), "WIn": (20, 73), "Cau": (42, 45), "NAO": (45, -40), "Pac": (0, 170), "Sib": (60, 100), "Tib": (31, 90)}


def band_of(khz):
    return next((n for n, a, b in BANDS if a <= khz <= b), None)


def season(day):
    """('B26', first day, last day) of the broadcast season containing `day`."""
    def last_sun(y, m):
        d = dt.date(y, m, 31)
        return d - dt.timedelta(days=(d.weekday() + 1) % 7)
    y = day.year
    a, b = last_sun(y, 3), last_sun(y, 10)
    if day < a:
        return "B%02d" % ((y - 1) % 100), last_sun(y - 1, 10), a
    return ("A%02d" % (y % 100), a, b) if day < b else ("B%02d" % (y % 100), b, last_sun(y + 1, 3))


# ---------------------------------------------------------------- downloading
def fetch(url):
    try:
        q = urllib.request.Request(url, headers={"User-Agent": "swfinder/1.0 (personal shortwave listening tool)"})
        with urllib.request.urlopen(q, timeout=60) as r:
            return r.read(30_000_000)
    except Exception as e:
        if shutil.which("curl"):       # python.org builds on the Mac can lack root certificates
            r = subprocess.run(["curl", "-fsSL", "--max-time", "60", "--", url], capture_output=True)
            if r.returncode == 0:
                return r.stdout
        raise RuntimeError("Could not download %s (%s)" % (url, e))


def update(day):
    s = season(day)[0].lower()
    os.makedirs(DIR, exist_ok=True)
    done, failed = [], []
    for name, urls in (
            ("sked.csv", ["http://%seibispace.de/dx/sked-%s.csv" % (w, s) for w in ("", "www.")]),
            ("README.TXT", ["http://%seibispace.de/dx/README.TXT" % w for w in ("", "www.")]),
            ("hfcc.zip", ["https://new.hfcc.org/data/%s/%sallx2.zip" % (s, s),
                          "http://www.hfcc.org/data/%s/%sallx2.zip" % (s, s)])):
        err = None
        for u in urls:
            try:
                save(name, fetch(u))
                done.append(name)
                break
            except Exception as e:
                err = str(e)
        else:
            failed.append(err)
    return done, failed


def save(name, data):
    """Check a schedule file is what it claims to be, then keep it."""
    low = name.lower()
    if data[:2] == b"PK" or low.endswith(".zip"):
        read_hfcc(data)
        out = "hfcc.zip"
    elif data[:400].lower().startswith(b"khz"):
        if len(read_eibi(data, {}, dt.date.today())) < 50:
            raise RuntimeError("That EiBi file has almost no broadcasts in it.")
        out = "sked.csv"
    elif b"ransmitter site codes" in data:
        if len(read_readme(data)["sites"]) < 50:
            raise RuntimeError("Could not read the transmitter sites in that README.")
        out = "README.TXT"
    else:
        raise RuntimeError("%s is not an EiBi CSV, EiBi README or HFCC zip." % name)
    os.makedirs(DIR, exist_ok=True)
    tmp = os.path.join(DIR, out + ".new")
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, os.path.join(DIR, out))
    return out


# ---------------------------------------------------------------- EiBi
COORD = re.compile(r"(\d{1,2})([NS])\s?(\d{1,2})(?:'(\d{2})?(?:\"|''|')?)?\s*-?\s*(\d{1,3})([EW])(\d{1,2})(?:'(\d{2})?)?")


def _coord(m):
    g = m.groups()
    la = int(g[0]) + int(g[2]) / 60 + int(g[3] or 0) / 3600
    lo = int(g[4]) + int(g[6]) / 60 + int(g[7] or 0) / 3600
    return (-la if g[1] == "S" else la, -lo if g[5] == "W" else lo)


def read_readme(data):
    """Site codes, language names and country names from EiBi's README.TXT."""
    L = data.decode("cp1252", "replace").replace("\r", "").split("\n")

    def start(rx):
        return max((i for i, l in enumerate(L) if re.match(rx, l, re.I)), default=len(L))
    i1, i2, i3, i4 = (start(r"\s*%s\)\s+%s" % x) for x in
                      (("I", "Lang?uage codes"), ("II", "Country codes"), ("III", "Target"), ("IV", "Transmitter")))
    langs, countries, sites = {}, {}, {}
    for l in L[i1 + 1:i2]:
        m = re.match(r"\s{2,4}(\S{1,3})\s{1,6}(\S.*)$", l)
        if m:
            langs[m[1]] = re.split(r"\s*[(:\[/]|\s{2,}|, ", m[2])[0].strip()
    for l in L[i2 + 1:i3]:
        for m in re.finditer(r"(?:^|\s{2,})([A-Z]{1,3})\s{1,3}([A-Z][^\s].*?)(?=\s{2,}|$)", l):
            countries[m[1]] = m[2].strip()
    c = None
    for l in L[i4 + 1:]:
        m = re.match(r"\s+([A-Z]{1,3}):\s*(.*)$", l)
        if m:
            c, l = m[1], m[2]
            sites.setdefault(c, {})
        elif not c:
            continue
        l = re.sub(r"^except:?\s*", "", l.strip())
        k = COORD.search(l)
        if not k:
            continue
        n = re.match(r"([A-Za-z][A-Za-z0-9]?)-(.*)$", l)
        plain = m and "except" in l
        code = "" if plain or not n else n[1]
        name = (l if code == "" else n[2])[:k.start() - (0 if code == "" else len(code) + 1)]
        name = re.sub(r"\s*\([^)]*(?:;|kW|CNR|CRI)[^)]*\)?|\s*\"[^\"]*\"", "", name)
        sites[c].setdefault(code, (_coord(k), re.sub(r"[\s(\"]+$", "", name) or c))
    return {"sites": sites, "langs": langs, "countries": countries}


def _days(s, y0):
    """EiBi day field -> (test on the UTC date a broadcast starts, note). None = never use it."""
    s = s.strip()
    yes = lambda d: True
    if not s:
        return yes, ""
    if re.fullmatch(r"[1-7]+", s):
        w = {int(c) - 1 for c in s}
        return (lambda d: d.weekday() in w), ""
    m = re.fullmatch(r"(\d{1,2})([A-Z][a-z]{2})", s)
    if m and m[2] in MON:
        dd, mm = int(m[1]), MON[m[2]]
        return (lambda d: (d.day, d.month) == (dd, mm)), "one day only"
    m = re.fullmatch(r"(?:(\d)\.?|Last)([1-7]|(?:Mo|Tu|We|Th|Fr|Sa|Su)+)", s)
    if m:
        n = int(m[1]) if m[1] else 0
        wd = int(m[2]) - 1 if m[2].isdigit() else D2.index(m[2][:2])
        hit = lambda d: d.weekday() == wd and ((d + dt.timedelta(7)).month != d.month if n == 0 else (d.day - 1) // 7 + 1 == n)
        if len(m[2]) == 4:        # 1WeFr: first Wednesday, repeated the following Friday
            gap = (D2.index(m[2][2:]) - wd) % 7
            return (lambda d: hit(d) or hit(d - dt.timedelta(gap))), "monthly"
        return hit, "monthly"
    m = re.fullmatch(r"alt(Mo|Tu|We|Th|Fr|Sa|Su)", s)
    if m:
        wd = D2.index(m[1])
        return (lambda d: d.weekday() == wd), "every other week"
    if s == "MF-15":
        return (lambda d: d.weekday() < 5 and d.day <= 15), ""
    if re.fullmatch(r"(?:(?:Mo|Tu|We|Th|Fr|Sa|Su)[-,]?)+", s):
        w = set()
        for a, b in re.findall(r"(Mo|Tu|We|Th|Fr|Sa|Su)(?:-(Mo|Tu|We|Th|Fr|Sa|Su))?", s):
            i, j = D2.index(a), D2.index(b or a)
            while True:
                w.add(i)
                if i == j:
                    break
                i = (i + 1) % 7
        return (lambda d: d.weekday() in w), ""
    note = {"irr": "irregular", "alt": "alternate frequency", "tent": "unconfirmed", "test": "test",
            "LSB": "LSB", "USB": "USB"}.get(s)
    return (yes, note) if note else (None, s)          # harm, imod, Ram, Haj: leave out


def read_eibi(data, readme, day):
    sites = readme.get("sites", {})
    langs = readme.get("langs", {})
    _, s0, s1 = season(day)
    rows = []
    for l in data.decode("cp1252", "replace").replace("\r", "").split("\n")[1:]:
        c = l.split(";")
        if len(c) < 9 or not re.fullmatch(r"\d{4}-\d{4}", c[1]):
            continue
        khz = float(c[0])
        if khz < 2300 or khz > 26100 or c[8].strip() == "8":
            continue
        test, note = _days(c[2], s0.year)
        if test is None:
            continue
        ctry, code = c[3].strip(), c[7].strip()
        m = re.fullmatch(r"/([A-Z]{1,3})(?:-(\w+))?", code)
        if m:
            ctry, code = m[1], m[2] or ""
        T = sites.get(ctry, {})
        exact = code in T or (code == "" and len(T) == 1)
        site = T.get(code) or next(iter(T.values()), None)

        def when(x):
            m = re.fullmatch(r"(\d\d)(\d\d)", x.strip())
            if not m:
                return None
            try:
                return dt.date(s0.year if int(m[2]) >= s0.month else s1.year, int(m[2]), int(m[1]))
            except ValueError:
                return None
        heard = re.search(r"\[(\d\d)(\d\d)\]", c[9] + c[10] if len(c) > 10 else c[9])
        lang = c[5].strip()
        aim = sites.get(c[6].strip()) if c[6].strip() not in TARGET else None
        rows.append(dict(
            aim=next(iter(aim.values()))[0] if aim else None, src="E", khz=khz, start=_hm(c[1][:4]), stop=_hm(c[1][5:]), test=test, note=note,
            d0=when(c[9]) if len(c) > 9 else None, d1=when(c[10]) if len(c) > 10 else None,
            name=c[4].strip(), lang=", ".join(langs.get(x, x) for x in lang.split(",")) if lang else "",
            code=lang, target=c[6].strip(), pos=site[0] if site else None,
            site=(site[1] if exact else "near " + site[1]) if site else "", ctry=ctry, exact=exact,
            home=c[3].strip(), heard="20%s-%s" % (heard[2], heard[1]) if heard else ""))
    return rows


def _hm(s):
    return int(s[:2]) * 60 + int(s[2:4])


# ---------------------------------------------------------------- HFCC
def read_hfcc(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    T = {}
    for i in z.infolist():
        if not i.is_dir() and i.file_size < 30_000_000:
            T[os.path.basename(i.filename).lower()] = z.read(i).decode("cp1252", "replace").replace("\r", "")
    table = lambda key: next((v for n, v in T.items() if key in n and n.endswith(".txt")), "")
    sites, ants, brcs = {}, {}, {}
    for l in table("site").split("\n"):
        m = re.match(r"(\S{3})\s+(.*?)\s+(\d\d)([NS])(\d\d)\s*(\d{3})([EW])(\d\d)", l)
        if m and l[0] != ";":
            la, lo = int(m[3]) + int(m[5]) / 60, int(m[6]) + int(m[8]) / 60
            nm = re.sub(r"\s{2,}\S{1,3}$", "", l[4:34].rstrip()) if len(l) > 34 else m[2]
            adm = l[35:38].strip()
            sites[m[1]] = ((-la if m[4] == "S" else la, -lo if m[7] == "W" else lo), nm.strip(), adm)
    for l in table("antenna").split("\n"):
        m = re.match(r"\s*(\d{2,3})\s+(\S+)", l)
        if m:
            ants[int(m[1])] = m[2]
    for l in table("broadcas").split("\n"):
        m = re.match(r"([A-Z0-9]{3})\s+(\S.*)", l)
        if m:
            brcs[m[1]] = re.sub(r"\s{2,}.*", "", m[2]).strip()
    head = re.compile(r"\s*\d{4,5}\s+\d{4}\s+\d{4}\s")
    main = max(T.values(), key=lambda t: sum(1 for l in t.split("\n") if head.match(l)), default="")
    rows, bad = [], 0
    for l in main.split("\n"):
        if not head.match(l):
            continue
        l = l.ljust(160)
        try:
            days = {(int(c) + 5) % 7 for c in l[72:79] if c in "1234567"}      # HFCC: 1 = Sunday
            d = lambda s: dt.datetime.strptime(s, "%d%m%y").date()
            s = sites.get(l[47:50].strip())
            r = dict(src="H", khz=float(l[0:5]), start=_hm(l[6:10]), stop=_hm(l[11:15]),
                     test=(lambda w: lambda x: x.weekday() in w)(days), note="", d0=d(l[80:86]), d1=d(l[87:93]),
                     kw=float(l[51:55]), az=[float(a) for a in re.findall(r"\d+", l[56:63])], nd="N" in l[56:63],
                     ant=ants.get(int(l[68:71] or 0) if l[68:71].strip() else 0, ""), drm=l[94:95] == "N",
                     lang=l[102:112].strip(), brc=l[117:120].strip(), code="", target="", heard="", exact=True,
                     name=brcs.get(l[117:120].strip(), "") or l[117:120].strip() or "Unnamed",
                     pos=s[0] if s else None, site=s[1] if s else l[47:50].strip(), ctry=s[2] if s else l[113:116].strip())
            if not days:
                raise ValueError
            r["home"] = r["ctry"]
            rows.append(r)
        except ValueError:
            bad += 1
    if len(rows) < 20 or bad > len(rows) * .2 or sum(1 for r in rows if r["pos"]) < len(rows) * .5:
        raise RuntimeError("The HFCC file is not laid out as expected (%d rows read, %d unreadable, %d sites)."
                           % (len(rows), bad, len(sites)))
    return rows


# ---------------------------------------------------------------- on the air
def on_air(r, t):
    """Is row r on the air at UTC datetime t? Returns minutes left, or 0."""
    m, day = t.hour * 60 + t.minute, t.date()
    a, b = r["start"], r["stop"]
    if a < b:
        if not a <= m < b:
            return 0
        left = b - m
    elif m >= a:
        left = 1440 - m + b
    elif m < b:
        day, left = day - dt.timedelta(1), b - m
    else:
        return 0
    if (r["d0"] and day < r["d0"]) or (r["d1"] and day > r["d1"]) or not r["test"](day):
        return 0
    return left or 1440


class Schedules:
    def __init__(self):
        self.e, self.h, self.meta = [], [], {}

    def load(self, day):
        self.e, self.h = [], []
        meta = {"season": season(day)[0]}

        def raw(n):
            p = os.path.join(DIR, n)
            if os.path.exists(p):
                meta[n] = dt.datetime.fromtimestamp(os.path.getmtime(p)).strftime("%b %-d")
                with open(p, "rb") as f:
                    return f.read()
        rd = raw("README.TXT")
        info = read_readme(rd) if rd else {}
        csv, z = raw("sked.csv"), raw("hfcc.zip")
        if z:
            self.h = read_hfcc(z)
        if csv:
            self.e = read_eibi(csv, info, day)
        meta.update(eibi=len(self.e), hfcc=len(self.h), readme=bool(rd))
        self.meta = meta

    def active(self, t):
        """Broadcasts on the air at t: EiBi names, joined to HFCC power, beam and antenna."""
        H = {}
        for r in self.h:
            left = on_air(r, t)
            if left:
                H.setdefault(r["khz"], []).append((r, left))
        out, used = [], set()
        for r in self.e:
            left = on_air(r, t)
            if not left:
                continue
            best = None
            for h, _ in H.get(r["khz"], []):
                if not h["pos"]:
                    continue
                if r["pos"] and r["exact"]:
                    d = dist_az(*r["pos"], *h["pos"])[0]
                    if d > 150:
                        continue
                elif h["ctry"] != r["ctry"] and len(H[r["khz"]]) > 1:
                    continue
                else:
                    d = 150
                if best is None or d < best[0]:
                    best = (d, h)
            x = dict(r, left=left, conf="both" if best else "eibi")
            if best:
                h = best[1]
                used.add(id(h))
                x.update({k: h[k] for k in ("kw", "az", "nd", "ant", "drm")})
                # HFCC can register simultaneous beams as separate rows. Keep all
                # equivalent beams so ranking can evaluate the receiver direction;
                # choosing the first row alone makes predictions order-dependent.
                equivalent = ("brc", "pos", "kw", "nd", "ant", "drm", "start", "stop")
                beams = [h]
                beams += [other for other, _ in H.get(r["khz"], [])
                          if other is not h and all(other.get(k) == h.get(k) for k in equivalent)]
                x["az"] = sorted({az for beam in beams for az in beam.get("az", [])})
                used.update(id(beam) for beam in beams)
                if not (r["pos"] and r["exact"]):
                    x.update(pos=h["pos"], site=h["site"], ctry=h["ctry"])
            out.append(x)
        for L in H.values():
            for h, left in L:
                if id(h) not in used and h["pos"] and not any(
                        o["khz"] == h["khz"] and o["pos"] and dist_az(*o["pos"], *h["pos"])[0] < 150 for o in out):
                    out.append(dict(h, left=left, conf="hfcc"))
        return out
