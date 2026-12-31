"""Local reception log. Separate from downloaded schedules and predictions."""
import csv
import datetime as dt
import io
import math
import os
import sqlite3
from engine import HOME

DB = os.path.join(HOME, 'logbook.sqlite3')
FIELDS = ('utc', 'station', 'khz', 'language', 'site', 'country', 'location', 'signal', 'notes')


def connect():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    db = sqlite3.connect(DB, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute('''CREATE TABLE IF NOT EXISTS receptions (
        id INTEGER PRIMARY KEY, utc TEXT NOT NULL, station TEXT NOT NULL,
        khz REAL NOT NULL, language TEXT, site TEXT, country TEXT,
        location TEXT, signal TEXT, notes TEXT)''')
    return db


def add(entry):
    if not isinstance(entry, dict):
        raise ValueError('A log entry must be an object.')
    row = {}
    for field in FIELDS:
        if field == 'khz':
            continue
        value = entry.get(field, '')
        if not isinstance(value, str) or len(value) > (4000 if field == 'notes' else 300):
            raise ValueError('Invalid or too long: ' + field)
        row[field] = value.strip()
    if not row['station']:
        raise ValueError('Enter a station name.')
    try:
        frequency = float(entry['khz'])
        if not math.isfinite(frequency) or not 0 < frequency <= 100000:
            raise ValueError()
        stamp = dt.datetime.fromisoformat(row['utc'].replace('Z', '+00:00'))
        if stamp.tzinfo is None:
            raise ValueError()
    except (KeyError, TypeError, ValueError):
        raise ValueError('Enter a valid frequency and UTC date/time.') from None
    if 'readability' in entry or 'strength' in entry:
        readability, strength = entry.get('readability', ''), entry.get('strength', '')
        if readability not in ('', '1', '2', '3', '4', '5') or strength not in ('', '1', '2', '3', '4', '5', '6', '7', '8', '9', '9+10', '9+20', '9+30', '9+40', '9+50', '9+60'):
            raise ValueError('Choose readability R1–R5 and an S-meter reading.')
        row['signal'] = ' '.join(x for x in ('R' + readability if readability else '', 'S' + strength + (' dB' if '+' in strength else '') if strength else '') if x)
    row['khz'] = frequency
    row['utc'] = stamp.astimezone(dt.timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')
    db = connect()
    try:
        with db:
            cur = db.execute('INSERT INTO receptions (' + ','.join(FIELDS) + ') VALUES (' + ','.join('?' for _ in FIELDS) + ')', [row[f] for f in FIELDS])
            row['id'] = cur.lastrowid
    finally:
        db.close()
    return row


def entries():
    db = connect()
    try:
        return [dict(r) for r in db.execute('SELECT * FROM receptions ORDER BY utc DESC, id DESC')]
    finally:
        db.close()


def export_csv():
    out = io.StringIO(newline='')
    writer = csv.writer(out)
    writer.writerow(FIELDS)
    for row in entries():
        # Keep spreadsheet programs from interpreting user text as formulas.
        writer.writerow("'" + str(row[f]) if isinstance(row[f], str) and row[f].lstrip().startswith(('=', '+', '-', '@')) else row[f] for f in FIELDS)
    return out.getvalue().encode('utf-8-sig')
