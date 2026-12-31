"""Reception storage and HTTP API tests, using a temporary database."""
import csv, io, json, os, sys, tempfile, threading, unittest, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import logbook as L
import swfinder as W

class LogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = patch.object(L, 'DB', os.path.join(self.tmp.name, 'log.sqlite3'))
        self.patch.start()
        self.row = dict(station='Radio test', khz=9500, utc='2026-12-30T12:00:00-08:00', notes='Music, news\nand ID', signal='45444', location='DM14ia')

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_persistence_and_csv(self):
        result = L.add(self.row)
        self.assertEqual(L.entries()[0], result)
        self.assertEqual(result['utc'], '2026-12-30T20:00:00Z')
        exported = list(csv.DictReader(io.StringIO(L.export_csv().decode('utf-8-sig'))))
        self.assertEqual(exported[0]['notes'], self.row['notes'])
        L.add(dict(self.row, station='=1+1'))
        self.assertIn("'=1+1", L.export_csv().decode('utf-8-sig'))

    def test_invalid_entries_preserve_log(self):
        L.add(self.row)
        for change in (dict(khz=float('nan')), dict(khz=-1), dict(utc='2026-12-30T12:00'), dict(utc='bad'), dict(station=' '), dict(notes='x'*4001)):
            with self.assertRaises(ValueError): L.add(dict(self.row, **change))
        self.assertEqual(len(L.entries()), 1)

    def test_concurrent_saves(self):
        L.entries()
        with ThreadPoolExecutor(max_workers=4) as ex:
            rows = list(ex.map(L.add, [self.row]*12))
        self.assertEqual(len({r['id'] for r in rows}), 12)
        self.assertEqual(len(L.entries()), 12)

    def test_rs_report(self):
        row = L.add(dict(self.row, readability='5', strength='9+20'))
        self.assertEqual(row['signal'], 'R5 S9+20 dB')
        self.assertEqual(L.entries()[0]['signal'], row['signal'])
        self.assertIn(b'R5 S9+20 dB', L.export_csv())
        with self.assertRaises(ValueError): L.add(dict(self.row, readability='6'))

    def test_api(self):
        srv = W.ThreadingHTTPServer(('127.0.0.1', 0), W.H)
        thread = threading.Thread(target=srv.serve_forever, daemon=True); thread.start()
        base = 'http://127.0.0.1:%d' % srv.server_port
        try:
            req = urllib.request.Request(base+'/api/log', data=json.dumps(self.row).encode(), headers={'X-SWFinder':'1'})
            with urllib.request.urlopen(req) as r: self.assertEqual(r.status, 201)
            with urllib.request.urlopen(base+'/api/log') as r: self.assertEqual(len(json.load(r)['entries']), 1)
            with urllib.request.urlopen(base+'/api/log.csv') as r: self.assertIn(b'Radio test', r.read())
            req = urllib.request.Request(base+'/api/log', data=b'{}', headers={'X-SWFinder':'1'})
            with self.assertRaises(urllib.error.HTTPError) as e: urllib.request.urlopen(req)
            self.assertEqual(e.exception.code, 400)
            e.exception.close()
            req = urllib.request.Request(base+'/api/log', data=json.dumps(self.row).encode())
            with self.assertRaises(urllib.error.HTTPError) as e: urllib.request.urlopen(req)
            self.assertEqual(e.exception.code, 403)
            e.exception.close()
        finally:
            srv.shutdown(); srv.server_close(); thread.join()

if __name__ == '__main__': unittest.main()
