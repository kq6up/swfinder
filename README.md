# SW Finder

Tells you which shortwave broadcasters you should be able to hear now, or at any
time in the next 24 hours. The predictions come from VOACAP's own Fortran
(James Watson's voacapl port, in `engine/src`). The schedules are EiBi and HFCC.

## Start it

You need Python 3.9+ and gfortran.

    Mac:        brew install gcc
    Slackware:  the gcc-gfortran package (part of a full install)

    python3 swfinder.py

The first run compiles VOACAP (a few seconds to a minute), checks it against
VOACAP's reference output, and opens the app in your browser. Then:

1. Press **Update schedules**.
2. Type in the solar flux (or sunspot number) and K index, and press **Apply**.

**Listening from** takes a US ZIP code, a grid square, or a latitude and longitude.

`python3 swfinder.py --list` prints the top 25 in the terminal.
Settings, schedules and the compiled engine live in `~/.swfinder`.

## Reception log

Click a station row (or a mark on the dial), then **Log reception**. The station,
frequency and current UTC time are filled in. Adjust them if needed, add an
optional readability (R1–R5), S-meter reading (S1–S9, including S9+ readings),
and notes, and press **Save reception**. Future prediction
times are not used as reception times.

Use **Reception log** at the top to view saved entries or **Export CSV**.
Entries stay on this computer in `~/.swfinder/logbook.sqlite3`, independently of
schedule updates. Back up that file to preserve your log; it is not uploaded to
GitHub.

## Solar numbers

VOACAP was built on smoothed, monthly solar data. A 30 to 90 day average of the
solar flux predicts better than today's value.

- Solar flux is converted with Shallon's MINIPROP formula:
  flux = 63.75 + 0.728 R + 0.00089 R^2.
- A sunspot number is taken to be on today's official scale and multiplied by
  0.7, because VOACAP uses the older scale.
- VOACAP has no K index input. Above K 2, SW Finder takes a few dB off paths that
  cross high geomagnetic latitudes, and above K 4 off every path. That is a rule
  of thumb (`storm_db` in `ranking.py`), not VOACAP.

## How a chance is worked out

- VOACAP runs each transmitter site to you for all 24 hours and 22 frequencies,
  at 100 kW into a 17 dBi antenna. Sites beyond 9,000 km are also run long path.
- The real power and beam are then applied in dB. HFCC gives power, azimuth and
  antenna type. Beam shapes are approximations in `gain()` in `ranking.py`.
- When HFCC lists simultaneous beams with the same site, power and antenna,
  the model uses the best registered beam toward you. This does not confirm
  which beam the broadcaster is actually using.
- If a station is only in EiBi, its power and antenna are guesses, and the detail
  view says "both assumed".
- "Chance" is the share of days in the month the signal-to-noise ratio should
  reach 50, 60 or 73 dB in 1 Hz for "just ID it", "follow it" and "sounds good".

## Files

    swfinder.py    start-up and local web server (this computer only)
    engine.py      compiles, runs and reads VOACAP
    schedules.py   EiBi and HFCC readers, and what is on the air
    ranking.py     power, beams, interference and the ranked list
    web/           the interface
    tests/         python3 tests/test_swfinder.py

## Credits

VOACAP: NTIA/ITS, US Government. voacapl: James Watson, M0DNS/HZ1JW
(terms in `engine/VOACAPL-LICENSE.txt`). EiBi: Eike Bierwirth, free to use in
third-party software. HFCC: hfcc.org public data.
ZIP code centers: US Census Bureau, via the us-zips package by Blake Knight (MIT).
