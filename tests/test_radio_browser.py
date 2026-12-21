import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import nabhakosha as n
import radio_browser as rb
from test_catalogue import VB, NEWS, STAMP

ROOT = Path(__file__).resolve().parents[1]
UUID = '12345678-1234-4234-8234-123456789abc'
SID = 'radiobrowser-' + UUID
ROW = {'stationuuid': UUID, 'name': 'Test public radio', 'countrycode': 'AU', 'country': 'Australia', 'state': 'Queensland', 'language': 'english', 'url': 'https://streams.example.org/test.m3u8', 'url_resolved': 'https://cdn.example.org/audio', 'lastcheckok': 1, 'lastchecktime_iso8601': STAMP, 'codec': 'AAC', 'bitrate': 128}

class AdapterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        shutil.copytree(ROOT/'catalogue', self.root/'catalogue')
        n.write(self.root/'stations.json', [VB, NEWS])

    def store(self, rows=None):
        data, meta, rejected = rb.normalize(rows if rows is not None else [ROW], 'AU', 'test', STAMP)
        n.write(self.root/'catalogue/candidates/radio-browser/AU.json', {'catalogue':data,'provenance':meta,'rejected':rejected})
        return data,meta,rejected

    def test_normalize(self):
        d,m,r=self.store()
        self.assertEqual(d['stations'][0]['id'], SID)
        self.assertEqual(d['stations'][0]['language'],'English')
        self.assertEqual(d['stations'][0]['streams'][0]['url'],ROW['url'])
        self.assertEqual(m[SID]['playbackStatus'],'untested')
        self.assertFalse(r)
        n.validate_catalogue(d)

    def test_filter_invalid(self):
        bad=[{**ROW,'countrycode':'NZ'}, {**ROW,'lastcheckok':0}, {**ROW,'url':'http://127.0.0.1/a','url_resolved':'file:///a'}, {**ROW,'stationuuid':'invalid'}]
        d,m,r=self.store(bad)
        self.assertEqual(len(r),4)
        self.assertFalse(d['stations'])

    def test_uuid_stable_and_duplicate(self):
        d,m,r=self.store([ROW, ROW])
        self.assertEqual(len(d['stations']),1)
        d2,m2,r2=self.store([{**ROW,'name':'Renamed','url':'https://streams.example.org/new'}])
        self.assertEqual(d2['stations'][0]['id'],d['stations'][0]['id'])

    def test_failover(self):
        with patch.object(n,'fetch',side_effect=[OSError('offline'),[ROW]]) as f:
            b=rb.retrieve('AU',10,['first.api.radio-browser.info','second.api.radio-browser.info'])
        self.assertEqual(f.call_count,2)
        self.assertIn('hidebroken=true', b['sourceEndpoint'])
        self.assertEqual(b['catalogue']['stations'][0]['id'],SID)

    def test_cached_snapshot_retained(self):
        self.store(); p=self.root/'catalogue/candidates/radio-browser/AU.json'; old=p.read_bytes()
        with patch.object(rb,'servers',return_value=['test']),patch.object(rb,'retrieve',side_effect=ValueError('offline')):
            self.assertEqual(rb.refresh(self.root,['AU'],10),['AU'])
        self.assertEqual(p.read_bytes(),old)

    def test_candidates_excluded_until_approved(self):
        self.store(); d,_,_,_=n.collect(self.root)
        self.assertNotIn(SID,[s['id'] for s in d['stations']])
        with self.assertRaisesRegex(ValueError,'No matching successful audio probe'):
            rb.promote(self.root,[SID],None)
        probe=self.root/'probe.json'; n.write(probe,{'testLocation':'test fixture','results':[{'stationId':SID,'url':ROW['url'],'status':'decoded','decodedBytes':48000,'testedAt':STAMP}]})
        rb.promote(self.root,[SID],probe)
        d,m,reg,_=n.collect(self.root)
        station=next(s for s in d['stations'] if s['id']==SID)
        self.assertEqual(len(station['streams']),1)
        self.assertEqual(m[SID]['discovery']['audioProbe']['location'],'test fixture')
        with self.assertRaisesRegex(ValueError,'Existing or reserved'):
            rb.promote(self.root,[SID],probe)
        self.store([{**ROW,'name':'Changed','url':'https://streams.example.org/new'}])
        d,_,_,_=n.collect(self.root)
        self.assertEqual(next(s for s in d['stations'] if s['id']==SID),station)

    def test_duplicates_flagged(self):
        self.store([{**ROW,'url':VB['stream_url']}]); _, report=rb.review(self.root)
        self.assertIn('akashvani-vividh-bharati',report[SID]['sharedURLWith'])
        with self.assertRaisesRegex(ValueError,'Duplicate review'):
            rb.promote(self.root,[SID],None,allow_untested=True)

    def test_curated_candidates(self):
        d,r=rb.review(self.root)
        curated = n.read(self.root / 'catalogue/candidates/curated.json')
        expected_ids = {station['id'] for station in curated['stations']}
        self.assertTrue(expected_ids)
        self.assertEqual({station['id'] for station in d['stations']}, expected_ids)
        self.assertEqual(set(r), expected_ids)
        self.assertTrue(all(x['source']['playbackStatus']=='untested' for x in r.values()))
        published,_,_,_=n.collect(self.root)
        self.assertFalse(set(r)&{s['id'] for s in published['stations']})

if __name__=='__main__': unittest.main()
