"""Run with:  python3 tests/test_swfinder.py   (uses a throwaway home folder)"""
import datetime as dt, io, os, sys, tempfile, unittest, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import schedules as S, ranking as R, engine as E

README = """   I)   Language codes.
   II)  Country codes.
   III) Target-area codes.
   IV)  Transmitter-site codes.

   I) Language codes.
   -TS   Time Signal Station
   A     Arabic (300m)                                                       [arb]
   E     English (400m)                                                      [eng]
   F     French (80m)                                                        [fra]
   II) Country codes.
   III) Target-area codes.
   IV) Transmitter site codes.
   One-letter or two-letter codes for different transmitter sites within one country.

   AFS: Meyerton 26S35-28E08 except:
        ct-Cape Town 33S41-18E42
        j-Johannesburg 26S07'40"-28E12'20"
   CHN: a-Baoji-Xinjie (Shaanxi; CRI 150 kW; CNR2 9820) "722" 34N30-107E10
        B-Beijing-Chaoyang/Gaobeidian/Shuangqiao "491" (CNR2-8) 39N53-116E34
        b0-Basuo, Hainan 19N05'46"-108E38'04"
   KOR: m-Muan HFDL 35N1'56"-126E14'19"
   STP: Pinheira 00N18-06E42
   USA: fb-Fort Collins, CO 40N40'42"-105W02'25"
        LL-Lakeland, FL (WCY) 27N58'53"-082W03'05"
        o-Okeechobee, FL (WYFR) 27N27'30"-80W56'00"
        sf-San Francisco Radio; one of: dx; HWA-m; ALS-ba; THA-hy
        xx-Unknown site
"""
HEAD = "kHz:75;Time(UTC):93;Days:59;ITU:49;Station:201;Lng:49;Target:62;Remarks:135;P:35;Start:60;Stop:60;\r\n"


def eibi(*l):
    return (HEAD + "\r\n".join(l)).encode("cp1252")


def hline(f, a, b, zones, loc, kw, az, slw, ant, days, d0, d1, mod, brc):
    s = [" "] * 160
    for col, v in ((0, "%5d" % f), (6, a), (11, b), (16, zones), (47, loc), (51, "%4s" % kw), (56, az), (64, "%3s" % slw),
                   (68, ant), (72, days), (80, d0), (87, d1), (94, mod), (117, brc)):
        s[col:col + len(v)] = v
    return "".join(s)


def hfcc(lines):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("B26all00.TXT", "; header\r\n" + "\r\n".join(lines))
        z.writestr("site.txt", "NAU Nauen                          D   52N39 012E55\r\nRMI Okeechobee, FL USA             USA 27N28 080W56\r\nAPA Aparecida                      B   23S00 045W00\r\n")
        z.writestr("antenna.txt", "; note\r\n218 AHR(S)4/4/0.5\r\n925 HQ1/0.3\r\n")
        z.writestr("broadcas.txt", "AWR Adventist World Radio\r\n")
    return b.getvalue()


U = lambda *a: dt.datetime(*a, tzinfo=dt.timezone.utc)
DAY = dt.date(2026, 12, 30)      # a Wednesday


class T(unittest.TestCase):
    def test_season(self):
        self.assertEqual(S.season(DAY), ("B26", dt.date(2026, 10, 25), dt.date(2027, 3, 28)))
        self.assertEqual(S.season(dt.date(2027, 1, 5))[0], "B26")
        self.assertEqual(S.season(dt.date(2027, 3, 28))[0], "A27")

    def test_readme(self):
        r = S.read_readme(README.encode("cp1252"))
        t = r["sites"]
        self.assertAlmostEqual(t["AFS"][""][0][0], -26.583, 2)
        self.assertAlmostEqual(t["AFS"]["j"][0][1], 28.2056, 3)
        self.assertEqual(set(t["CHN"]), {"a", "B", "b0"})
        self.assertAlmostEqual(t["USA"]["LL"][0][1], -82.051, 2)
        self.assertAlmostEqual(t["KOR"]["m"][0][0], 35.032, 2)
        self.assertNotIn("sf", t["USA"])
        self.assertEqual(r["langs"]["E"], "English")

    def test_days(self):
        on = lambda s, d: S._days(s, 2026)[0](d)
        for spec, day, want in (("Mo-Fr", DAY, 1), ("SaSu", DAY, 0), ("We-Mo", DAY, 1), ("Th-Tu", DAY, 0), ("Tu,Th", DAY, 0),
                                ("156", DAY, 0), ("135", DAY, 1), ("30Dec", DAY, 1), ("31Dec", DAY, 0), ("altWe", DAY, 1),
                                ("1.Sa", dt.date(2027, 1, 2), 1), ("1.Sa", dt.date(2027, 1, 9), 0), ("2.Su", dt.date(2027, 1, 10), 1),
                                ("Last7", dt.date(2027, 1, 31), 1), ("Last7", dt.date(2027, 1, 24), 0), ("1WeFr", dt.date(2027, 1, 8), 1),
                                ("MF-15", DAY, 0), ("irr", DAY, 1)):
            self.assertEqual(bool(on(spec, day)), bool(want), (spec, day))
        for spec in ("Ram", "Haj", "harm", "imod"):
            self.assertIsNone(S._days(spec, 2026)[0])

    def test_on_air(self):
        info = S.read_readme(README.encode("cp1252"))
        rows = S.read_eibi(eibi("9000;2300-0100;We;USA;Overnight;E;NAm;o;1;;", "9001;0000-2400;;USA;WWV Colorado;-TS;USA;fb;1;;[0526]",
                                "9002;0100-0200;;J;Shiokaze;J;KRE;/STP;6;2510;2411", "9003;0100-0200;;USA;Off;E;NAm;o;8;;",
                                "9004;0100-0200;;USA;January;E;NAm;o;6;0401;3101"), info, DAY)
        self.assertEqual([r["khz"] for r in rows], [9000, 9001, 9002, 9004])
        a, w, sh, jan = rows
        self.assertEqual(S.on_air(a, U(2026, 12, 30, 23, 30)), 90)
        self.assertEqual(S.on_air(a, U(2026, 12, 31, 0, 30)), 30)     # still Wednesday's broadcast
        self.assertEqual(S.on_air(a, U(2026, 12, 30, 0, 30)), 0)
        self.assertTrue(S.on_air(w, U(2026, 12, 30, 23, 59)))
        self.assertEqual(w["heard"], "2026-05")
        self.assertEqual((sh["d0"], sh["d1"], sh["site"]), (dt.date(2026, 10, 25), dt.date(2026, 11, 24), "Pinheira"))
        self.assertEqual((jan["d0"], jan["d1"]), (dt.date(2027, 1, 4), dt.date(2027, 1, 31)))

    def test_hfcc(self):
        L = [hline(15460, "1730", "1800", "48", "NAU", 250, "142", 0, "218", "1234567", "251026", "270327", "D", "AWR")] * 20
        L += [hline(9395, "0000", "2400", "4,9", "RMI", 100, "315", 0, "218", "2 4 6", "251026", "270327", "D", "WRM")]
        r = S.read_hfcc(hfcc(L))
        self.assertEqual((r[0]["name"], r[0]["kw"], r[0]["az"], r[0]["ant"], r[0]["site"], r[0]["ctry"]),
                         ("Adventist World Radio", 250, [142], "AHR(S)4/4/0.5", "Nauen", "D"))
        self.assertTrue(S.on_air(r[-1], U(2026, 12, 30, 12, 0)))      # 4 = Wednesday
        self.assertFalse(S.on_air(r[-1], U(2026, 12, 31, 12, 0)))
        with self.assertRaises(RuntimeError):
            S.read_hfcc(hfcc([x[3:] for x in L]))

    def test_simultaneous_hfcc_beams(self):
        base = dict(khz=15720, start=0, stop=1440, d0=None, d1=None,
                    test=lambda day: True, pos=(-38.83, 176.42), site="Rangitaiki",
                    ctry="NZL", exact=True, name="RNZ Pacific", kw=50,
                    az=[325.0], nd=False, ant="AHR(S)2/4/0.5", drm=False, brc="RNZ")
        q = S.Schedules()
        q.e = [dict(base)]
        first, second = dict(base), dict(base, az=[35.0])
        unrelated = dict(base, brc="OTHER", az=[90.0])
        inactive = dict(base, az=[180.0], test=lambda day: False)
        q.h = [first, second, unrelated, inactive]
        row = q.active(U(2026, 12, 30, 1, 0))[0]
        self.assertEqual(row["az"], [35.0, 325.0])
        self.assertGreater(R.gain(row, 44.3)[0], 18)
        q.h = [second, first, unrelated, inactive]
        self.assertEqual(q.active(U(2026, 12, 30, 1, 0))[0]["az"], row["az"])
        self.assertEqual(first["az"], [325.0])  # source schedules stay unchanged

    def test_gain(self):
        r = dict(ant="AHR(S)4/4/0.5", kw=250, az=[142.0], nd=False)
        self.assertAlmostEqual(R.gain(r, 142)[0], 22)
        self.assertLess(R.gain(r, 320)[0], 7)
        self.assertAlmostEqual(R.gain(dict(r, ant="CH2/1/0.3"), 322)[0], R.gain(dict(r, ant="CH2/1/0.3"), 142)[0])
        self.assertAlmostEqual(R.ssn_from_sfi(63.75 + .728 * 78 + .00089 * 78 ** 2), 78)

    def test_utility(self):
        for khz in (15034, 17904, 17946, 21925):          # aeronautical, just outside the broadcast bands
            self.assertIsNone(S.band_of(khz))
        for khz in (15140, 15770, 17790, 17825, 9395):
            self.assertIsNotNone(S.band_of(khz))
        self.assertTrue(R.UTIL_NAME.search("Bangkok Meteo Fax"))
        self.assertEqual(R.power(dict(name="San Francisco Radio NP", util=True, khz=17904, site="", target="Pac", home="USA", code="E"))[0], 5)
        self.assertEqual(R.power(dict(name="CFRX Toronto, CFRB 1010", khz=6070, site="", target="ENA", home="CAN", code="E"))[0], 1)

    def test_zip(self):
        import swfinder as W
        z = W.find_zip("92313")
        self.assertTrue(abs(z["lat"] - 34.03) < .03 and abs(z["lon"] + 117.31) < .03, z)
        self.assertGreater(len(W.zips()), 30000)
        self.assertEqual(W.find_zip("92502")["used"][:3], "925")      # Riverside PO boxes
        self.assertRaises(ValueError, W.find_zip, "00000")

    def test_geometry(self):
        d, a = E.dist_az(52.65, 12.92, 34.02, -117.29)
        self.assertTrue(9200 < d < 9350 and 318 < a < 323, (d, a))
        self.assertGreater(E.polar_share(52.65, 12.92, 34.02, -117.29), .3)
        self.assertEqual(E.polar_share(27.5, -80.9, 34.02, -117.29), 0)


if __name__ == "__main__":
    unittest.main()
