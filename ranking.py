"""Turns VOACAP's numbers and the schedule into a ranked list of what to listen for."""
import datetime as dt, math, re
import engine as E
from schedules import TARGET, band_of

NEED = {"weak": 50, "fair": 60, "good": 73}          # required SNR in dB-Hz; 73 is VOA's broadcast standard
TIME_KW = {"WWV ": {2500: 2.5, 20000: 2.5, 25000: 1}, "WWVH": {2500: 5}, "CHU ": {3330: 3, 14670: 3}}
SMALL_KW = {"CFRX": 1, "CKZN": 1, "CKZU": 1, "CFVP": .1, "Radio Educaci": 1}      # low-power stations missing from HFCC
UTILITY = {"-HF", "-CW", "-TY", "-EC"}
UTIL_NAME = re.compile(r"volmet|coast ?guard|meteo|\bfax\b|navtex|\bnavy\b|air force|numbers|channel marker|hf trading", re.I)


def ssn_from_sfi(f):
    """Shallon's MINIPROP relation, solar flux = 63.75 + 0.728 R + 0.00089 R^2, solved for R."""
    return max(0.0, (-.728 + math.sqrt(max(0, .728 ** 2 - 4 * .00089 * (63.75 - f)))) / (2 * .00089))


def gain(r, brg):
    """(dBi toward `brg`, known?) from the ITU antenna code, or a cautious guess without one."""
    a = r.get("ant") or ""
    if not r.get("kw"):
        tgt = TARGET.get(r["target"]) or r.get("aim")
        if r["code"] == "-TS" or not r["pos"] or not tgt or r["target"] == r["home"]:
            return 3.0, False
        off = abs((E.dist_az(*r["pos"], *tgt)[1] - brg + 180) % 360 - 180)
        return (14.0 if off < 25 else 8.0 if off < 60 else 2.0), False
    m = re.match(r"([A-Z]+)(?:\([A-Z]\))?(\d+)/(\d+)", a)
    both = False
    if r.get("nd") or not r.get("az") or re.match(r"HQ|HX|VM|ND", a):
        return (5.0 if a.startswith("HQ") else 3.0), True
    if re.match(r"RH", a):
        g, bw = 17.0, 18.0
    elif a.startswith("LPH"):
        g, bw = 11.0, 65.0
    elif a.startswith("LPV"):
        g, bw = 9.0, 110.0
    elif m:                                     # curtain, m dipoles wide by n high
        w, n = int(m[2]), int(m[3])
        g = {1: 10, 2: 13, 3: 14.5, 4: 16}.get(w, 17) + {1: 0, 2: 3, 3: 4.7, 4: 6}.get(n, 7.5)
        bw = {1: 75, 2: 50, 3: 35, 4: 25}.get(w, 18)
        if not m[1].endswith("R"):              # CH and CT have no reflector: they fire both ways
            g, both = g - 3, True
    else:
        g, bw = 13.0, 50.0
    best = 99.0
    for az in r["az"]:
        off = abs((az - brg + 180) % 360 - 180)
        best = min(best, min(off, 180 - off) if both else off)
    return g - min(12 * (best / bw) ** 2, 16.0), True


def power(r):
    if r.get("kw"):
        return r["kw"], True
    for k, v in TIME_KW.items():
        if r["name"].startswith(k.strip()) and (k.strip() != "WWV" or not r["name"].startswith("WWVH")):
            return v.get(int(r["khz"]), 10), True
    for k, v in SMALL_KW.items():
        if r["name"].startswith(k):
            return v, False
    if "Sound of Hope" in r["name"]:
        return 1.0, False
    if re.search(r"pirate", r["name"] + r["site"], re.I):
        return .3, False
    if r.get("util"):
        return 5.0, False                       # airline, ship and weather stations run a few kW
    if r["home"] == "CHN" and r["code"] != "-TS":
        return 100.0, False                     # China's domestic networks use big transmitters
    return (10.0 if r["target"] in (r["home"], "") or r["code"] == "-TS" else 100.0), False


def storm_db(k, share):
    """Rule of thumb, not part of VOACAP: loss on polar paths once K passes 2, everywhere past 4."""
    return max(0, k - 2) * 5 * min(1, share * 4) + max(0, k - 4) * 2


def suggest(sched, t, s):
    rx = (s["lat"], s["lon"])
    ssn = ssn_from_sfi(s["sfi"]) if s["index"] == "sfi" else s["ssn"] * .7
    rows = []
    for r in sched.active(t):
        if not r["pos"]:
            continue
        r["band"] = band_of(r["khz"])
        r["util"] = r["code"] in UTILITY or bool(UTIL_NAME.search(r["name"])) or (not r["band"] and r["code"] not in ("-TS", "-MX"))
        r["jam"] = "jammer" in r["name"].lower()
        r["drm"] = bool(r.get("drm")) or "DRM" in r["name"]
        rows.append(r)
    paths = set()
    for r in rows:
        r["km"], r["brg"] = E.dist_az(*r["pos"], *rx)
        r["ways"] = [(round(r["pos"][0], 1), round(r["pos"][1], 1), w) for w in ("SL" if r["km"] > 9000 else "S")]
        paths.update(r["ways"])
    P = E.predict(paths, (t.year, t.month), ssn, s["noise"], rx, s["antenna"]) if paths else {}
    hr, need = t.hour + t.minute / 60, NEED[s["quality"]]
    for r in rows:
        kw, kk = power(r)
        best = None
        for w in r["ways"]:
            lng = w[2] == "L"
            g, gk = gain(r, (r["brg"] + 180) % 360 if lng else r["brg"])
            share = E.polar_share(*r["pos"], *rx, long=lng)
            adj = 10 * math.log10(kw / E.REF_KW) + g - E.REF_DBI - storm_db(s["k"], share)
            p = E.at(P[w], hr, r["khz"] / 1000)
            c = E.chance(p, adj, need)
            if best is None or p["snr"] + adj > best["snr"]:
                best = dict(chance=c, snr=p["snr"] + adj, sig=p["sig"] + adj, mode=p["mode"], muf=p["muf"],
                            angle=p["angle"], long=lng, adj=adj, w=w, kw=kw, known=kk and gk, gain=g, polar=share)
        r.update(best)
        r["day24"] = [round(E.chance(E.at(P[r["w"]], h, r["khz"] / 1000), r["adj"], need), 2) for h in range(24)]
    by = {}
    for r in rows:
        by.setdefault(r["khz"], []).append(r)
    out, seen = [], set()
    for r in sorted(rows, key=lambda r: (-r["snr"])):
        key = (r["khz"], r["name"], r["lang"], round(r["pos"][0]), round(r["pos"][1]))
        if r["jam"] or key in seen:
            continue
        seen.add(key)
        rival = max((o for o in by[r["khz"]] if o is not r and o["name"] != r["name"]
                     and o["snr"] > max(r["snr"] - 10, 40)), key=lambda o: o["snr"], default=None)
        away, _ = E.dist_az(*rx, *r["pos"])
        _, face = E.dist_az(*rx, *r["pos"])
        end = t + dt.timedelta(minutes=r["left"])
        out.append(dict(
            khz=r["khz"], band=r["band"] or "", name=r["name"], lang=r["lang"], site=r["site"], ctry=r["ctry"],
            km=round(away), dir=round((face + 180) % 360 if r["long"] else face), long=r["long"], conf=r["conf"],
            chance=round(r["chance"], 3), snr=round(r["snr"]), s=smeter(r["sig"]), kw=r["kw"], known=r["known"],
            gain=round(r["gain"]), hops=r["mode"], muf=round(r["muf"], 1), angle=round(r["angle"]),
            until="24 h" if r["left"] >= 1440 or (r["start"] % 1440 == 0 and r["stop"] == 1440) else end.strftime("%H%M"),
            note=r["note"], drm=r["drm"], util=r["util"], heard=r["heard"], day24=r["day24"], target=r["target"],
            storm=round(storm_db(s["k"], r["polar"])),
            rival=dict(name=rival["name"], db=round(rival["snr"] - r["snr"])) if rival else None))
    shaky = {"irregular", "alternate frequency", "unconfirmed", "test"}
    out.sort(key=lambda r: (-round(r["chance"] * (.6 if r["note"] in shaky else 1), 2), -r["snr"]))
    return dict(ssn=round(ssn), rows=out, paths=len(paths))


def smeter(dbw):
    over = dbw + 103                       # S9 = 50 uV into 50 ohms = -103 dBW
    if over >= 5:
        return "S9+%d" % (round(over / 5) * 5)
    return "S%d" % max(0, min(9, round(9 + over / 6)))
