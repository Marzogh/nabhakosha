import copy
import json
import shutil
import sys
import tempfile
import threading
import unittest
import wave
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from functools import partial
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import nabhakosha as n

PACKAGE = Path(__file__).resolve().parents[1]
STAMP = '2026-12-15T00:00:00Z'
VB = {'name': 'Vividh Bharati', 'stream_url': 'https://radio.wavespb.com/live/146ed6ec6dea5a24/146ed6ec6dea5a24.m3u8', 'state': 'NATIONAL', 'language': 'Hindi', 'epg_url': 'https://cuesheets.prasarbharati.org/viewsheet/133', 'epg_id': '1'}
NEWS = {'name': 'Live News 24x7', 'stream_url': 'https://d3r9rhourdc02u.cloudfront.net/assets/radio/airdelhi01/air001_Auto.m3u8', 'state': 'NATIONAL', 'language': 'Hindi, English', 'epg_url': 'https://cuesheets.prasarbharati.org/viewsheet/128', 'epg_id': '5'}
EXPECTED_VB = {'id': 'akashvani-vividh-bharati', 'name': 'Vividh Bharati', 'description': 'Akashvani | India | Hindi', 'country': 'India', 'language': 'Hindi', 'frequency': '1188 kHz AM', 'streams': [{'label': 'HLS', 'url': 'https://air.pc.cdn.bitgravity.com/air/live/pbaudio001/playlist.m3u8'}, {'label': 'Waves HLS candidate', 'url': VB['stream_url']}]}


def fixture_au():
    # Synthetic record for tests only; never part of a published catalogue.
    return {'id': 'test-au-existing-id', 'name': 'Synthetic Australian station', 'description': 'Test fixture', 'country': 'Australia', 'language': 'English', 'frequency': '', 'streams': [{'label': 'Test', 'url': 'https://example.invalid/live.m3u8'}]}


class CatalogueTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        shutil.copytree(PACKAGE / 'catalogue', self.root / 'catalogue', ignore=shutil.ignore_patterns('akashvani.json', 'akashvani-provenance.json'))
        # Freeze the regression fixtures rather than depend on future production edits.
        ids = [1, 2, 3, 4, 5, 6, 8, 9, 12, 38] + list(range(40, 307))
        registry = {f'akashvani:{i}': f'akashvani-epg-{i}' for i in ids}
        registry['akashvani:1'] = EXPECTED_VB['id']
        n.write(self.root / 'catalogue/registry/station_ids.json', registry)
        n.write(self.root / 'catalogue/enrichment/overrides.json', {EXPECTED_VB['id']: {
            'fields': {k: v for k, v in EXPECTED_VB.items() if k not in ('id', 'streams')},
            'preferredStreams': EXPECTED_VB['streams']}})
        # Do not use real manual imports in tests.
        for p in (self.root / 'catalogue' / 'stations').glob('*/*.json'):
            p.unlink()
        self.rows = [copy.deepcopy(VB), copy.deepcopy(NEWS)]
        self.save_rows()

    def save_rows(self):
        n.write(self.root / 'stations.json', self.rows)

    def build(self, name='release', previous=None):
        out = self.root / name
        result = n.build(self.root, out, previous, STAMP)
        return out, result

    def test_exact_supplied_record_and_envelope(self):
        out, made = self.build()
        self.assertTrue(made)
        data = n.read(out / 'catalogue-v1.json')
        self.assertEqual(set(data), {'schemaVersion', 'stations'})
        self.assertEqual(next(s for s in data['stations'] if s['id'] == EXPECTED_VB['id']), EXPECTED_VB)
        metadata = n.read(out / 'metadata-v1.json')['stations']
        self.assertEqual(metadata[EXPECTED_VB['id']]['programmeGuide']['url'], VB['epg_url'])
        self.assertEqual(n.validate_release(out)['stationCount'], 2)

    def test_registry_count_and_full_scale(self):
        registry = n.read(self.root / 'catalogue/registry/station_ids.json')
        self.assertGreaterEqual(len(registry), 277)
        for key in sorted(registry):
            if not key.startswith('akashvani:') or key.split(':')[1] in ('1', '5'):
                continue
            eid = key.split(':')[1]
            self.rows.append({**NEWS, 'name': 'Synthetic station ' + eid, 'epg_id': eid, 'epg_url': ''})
        self.save_rows()
        out, _ = self.build()
        self.assertEqual(n.validate_release(out)['stationCount'], len(self.rows))
        self.assertEqual(len({s['id'] for s in n.read(out / 'catalogue-v1.json')['stations']}), len(self.rows))

    def test_repeat_no_release(self):
        out, _ = self.build()
        second, made = self.build('next', out)
        self.assertFalse(made)
        self.assertFalse(second.exists())

    def test_rename_url_change_new_station_and_withdrawal(self):
        out, _ = self.build()
        self.rows[1]['name'] = 'Renamed news'
        self.rows[1]['stream_url'] = 'https://example.invalid/changed.m3u8'
        self.rows.append({**NEWS, 'epg_id': '999', 'name': 'New station'})
        self.save_rows()
        second, _ = self.build('next', out)
        self.assertEqual(n.read(second / 'changes.json')['changed'], ['akashvani-epg-5'])
        self.assertEqual(n.read(second / 'changes.json')['added'], ['akashvani-epg-999'])
        self.assertEqual(n.read(second / 'manifest-v1.json')['catalogueVersion'], '2026.12.15.2')
        self.rows.pop()
        self.save_rows()
        third, _ = self.build('third', second)
        self.assertEqual(n.read(third / 'changes.json')['withdrawn'], ['akashvani-epg-999'])
        self.assertEqual(n.read(self.root / 'catalogue/registry/station_ids.json')['akashvani:999'], 'akashvani-epg-999')

    def test_duplicate_stream_not_duplicate_station(self):
        self.rows[1]['stream_url'] = VB['stream_url']
        self.save_rows()
        out, _ = self.build()
        self.assertEqual(n.validate_release(out)['stationCount'], 2)

    def test_duplicate_upstream_id_fails(self):
        self.rows[1]['epg_id'] = '1'
        self.save_rows()
        with self.assertRaisesRegex(ValueError, 'Duplicate upstream'):
            self.build()

    def test_new_upstream_stream_retains_preferred(self):
        self.rows[0]['stream_url'] = 'https://example.invalid/new.m3u8'
        self.save_rows()
        out, _ = self.build()
        vb = next(s for s in n.read(out / 'catalogue-v1.json')['stations'] if s['id'] == EXPECTED_VB['id'])
        self.assertEqual(vb['streams'][:2], EXPECTED_VB['streams'])
        self.assertEqual(vb['streams'][2]['url'], self.rows[0]['stream_url'])

    def test_missing_epg_not_fabricated(self):
        for value in ('', 'https://cuesheets.prasarbharati.org/viewsheet/#'):
            self.rows[1]['epg_url'] = value
            self.save_rows()
            _, meta, _, _ = n.collect(self.root)
            self.assertNotIn('programmeGuide', meta['akashvani-epg-5'])

    def test_manual_import_exact(self):
        s = fixture_au()
        inputfile = self.root / 'input.json'
        n.write(inputfile, {'schemaVersion': 1, 'stations': [s, EXPECTED_VB]})
        n.import_manual(self.root, inputfile, 'AU', 'Australia', 'existing.json')
        out, _ = self.build()
        self.assertEqual(n.read(out / 'australia-v1.json')['stations'], [s])
        self.assertEqual(n.read(out / 'manifest-v1.json')['stationCount'], 3)
        self.assertEqual(n.read(self.root / 'catalogue/registry/station_ids.json')['manual:' + s['id']], s['id'])
        with self.assertRaisesRegex(ValueError, 'Refusing to overwrite'):
            n.import_manual(self.root, inputfile, 'AU', 'Australia', 'existing.json')

    def test_manual_reserved_id_collision(self):
        s = fixture_au()
        s['id'] = 'akashvani-epg-40'
        n.write(self.root / 'catalogue/stations/AU/collision.json', {'schemaVersion': 1, 'stations': [s]})
        with self.assertRaisesRegex(ValueError, 'reserved ID'):
            self.build()

    def test_sync_pins_commit_and_preserves_original(self):
        original = (self.root / 'stations.json').read_bytes()
        newrows = copy.deepcopy(self.rows)
        newrows[1]['name'] = 'Changed upstream name'
        with patch.object(n, 'fetch', side_effect=[{'sha': 'a' * 40}, newrows]) as fetch:
            self.assertTrue(n.sync(self.root))
            self.assertEqual(fetch.call_args_list[1].args[0], n.RAW.format('a' * 40))
        self.assertEqual((self.root / 'stations.json').read_bytes(), original)
        self.assertEqual(n.load_snapshot(self.root)[0], newrows)
        self.assertEqual(n.load_snapshot(self.root)[1]['upstreamCommit'], 'a' * 40)

    def test_sync_network_failure_and_bad_data(self):
        with patch.object(n, 'fetch', side_effect=OSError('offline')):
            self.assertFalse(n.sync(self.root))
        saved = n.load_snapshot(self.root)
        with patch.object(n, 'fetch', side_effect=[{'sha': 'a' * 40}, []]):
            self.assertFalse(n.sync(self.root))
        self.assertEqual(n.load_snapshot(self.root), saved)

    def test_large_withdrawal_requires_approval(self):
        for i in range(1000, 1025):
            self.rows.append({**NEWS, 'epg_id': str(i)})
        self.save_rows()
        with patch.object(n, 'fetch', side_effect=[{'sha': 'a' * 40}, [VB]]):
            self.assertFalse(n.sync(self.root))
        self.assertEqual(len(n.load_snapshot(self.root)[0]), 27)
        with patch.object(n, 'fetch', side_effect=[{'sha': 'b' * 40}, [VB]]):
            self.assertTrue(n.sync(self.root, True))
        self.assertEqual(len(n.load_snapshot(self.root)[0]), 1)

    def test_corrupt_snapshot_and_asset_rejected(self):
        with patch.object(n, 'fetch', side_effect=OSError('offline')):
            n.sync(self.root)
        out, _ = self.build()
        (out / 'catalogue-v1.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'Checksum'):
            n.validate_release(out)
        n.write(self.root / 'catalogue/upstream/akashvani.json', [VB])
        with self.assertRaisesRegex(ValueError, 'provenance mismatch'):
            n.load_snapshot(self.root)

    def test_invalid_core_record(self):
        s = fixture_au()
        s['streams'][0]['url'] = 'file:///etc/passwd'
        with self.assertRaises(ValueError):
            n.validate_station(s)
        s = fixture_au()
        s['extra'] = 'unapproved'
        with self.assertRaises(ValueError):
            n.validate_station(s)

    @unittest.skipUnless(shutil.which('ffmpeg'), 'ffmpeg not installed')
    def test_actual_audio_decode_and_pls(self):
        with wave.open(str(self.root / 'audio.wav'), 'wb') as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
            w.writeframes(b'\x01\x00' * 24000)
        (self.root / 'audio.pls').write_text('[playlist]\nFile1=audio.wav\nNumberOfEntries=1\nVersion=2\n')
        class QuietHandler(SimpleHTTPRequestHandler):
            def log_message(self, *args): pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), partial(QuietHandler, directory=str(self.root)))
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        s = fixture_au(); base = f'http://127.0.0.1:{server.server_port}'
        s['streams'] = [{'label': 'PLS', 'url': base + '/audio.pls'}, {'label': 'Broken', 'url': base + '/missing.wav'}]
        file = self.root / 'probe.json'; output = self.root / 'result.json'
        n.write(file, {'schemaVersion': 1, 'stations': [s]})
        n.probe(file, output, 'Local fixture', timeout=5)
        self.assertEqual([v['status'] for v in n.read(output)['results']], ['decoded', 'decode_failed'])


if __name__ == '__main__':
    unittest.main()
