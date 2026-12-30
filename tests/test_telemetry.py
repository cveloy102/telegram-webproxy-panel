import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'panel'))
from telemetry import Rates,counters,Monitor
from unittest.mock import patch


class RateTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.r=Rates(Path(temp.name)/'sample.json')

    def test_rates_and_stale(self):
        r=self.r
        r.ingest(100,{'a':(300,0)})
        self.assertEqual(r.snapshot(100),{})
        r.ingest(105,{'a':(625300,1250000)})
        r.ingest(105,{'a':(0,0)})
        rec=r.snapshot(106)['a']
        self.assertEqual((rec['down'],rec['up'],rec['peak'],rec['avg']),(1,2,1,1))
        r.ingest(110,{'a':(625300,1250000)})
        self.assertEqual(r.snapshot(110)['a']['avg'],1)
        self.assertEqual(r.snapshot(131),{})
        r.ingest(135,{'a':(725300,2250000)})
        self.assertEqual(r.snapshot(135),{})
        r.ingest(140,{'a':(0,0)})
        self.assertEqual(r.snapshot(140),{})

    def test_day_change_and_expired_profiles(self):
        r=self.r
        for t in range(85800,86406,5):r.ingest(t,{'a':(min(t,86395)*625000,0)})
        rec=r.snapshot(86405)['a']
        self.assertEqual(len(rec['history']),61)
        self.assertEqual(rec['peak'],0)
        r.ingest(86410,{})
        self.assertFalse(r.daily)
        self.assertFalse(r.points)

    def test_stale_cascade_status_is_unknown_not_confirmed(self):
        with tempfile.TemporaryDirectory() as work:
            monitor=Monitor(Path(work))
            with patch('telemetry.RUNTIME',Path(work)), patch('telemetry.time.time',return_value=100):
                self.assertTrue(monitor.snapshot(None)['cascade']['unknown'])
                monitor.sample('cascade',lambda _: {'configured':True,'enabled':True,'name':'Exit'})
                self.assertTrue(monitor.snapshot(None)['cascade']['enabled'])
            with patch('telemetry.RUNTIME',Path(work)), patch('telemetry.time.time',return_value=117):
                self.assertEqual(monitor.snapshot(None)['cascade'],{'unknown':True})

    def test_protocol_fields(self):
        for proto in ('hy2','awg'):
            self.assertEqual(counters(proto,dict(telemetry_ok=True,updated=50,users=[dict(id='a',up=1,down=2)])),(50,{'a':(2,1)}))
        self.assertEqual(counters('qwdtt',dict(online=True,checked_at=5,profiles=[dict(id='a',down_bytes=3,up_bytes=4)])),(5,{'a':(3,4)}))
        self.assertIsNone(counters('qwdtt',dict(online=False)))
