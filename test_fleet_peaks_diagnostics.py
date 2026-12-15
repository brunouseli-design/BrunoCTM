"""Isolated regressions R32 01/02. No main(), network or production archives."""
import unittest,tempfile,sqlite3,json,gzip,hashlib
from pathlib import Path
from datetime import datetime
from test_fleet_peaks import feed,day,epoch,TZ
from fleet_peaks_reader import analyze
class Diagnostics(unittest.TestCase):
 def run_case(self,missing=(),broken=None):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);base=root/day;base.mkdir();db=sqlite3.connect(base/'schedule.sqlite');db.executescript('CREATE TABLE trips(trip TEXT,route TEXT);CREATE TABLE stops(trip TEXT,departure INTEGER,arrival INTEGER);');db.execute('INSERT INTO trips VALUES(?,?)',('a','1'));db.executemany('INSERT INTO stops VALUES(?,?,?)',[('a',32400,32400),('a',39600,39600)]);db.commit();db.close();(base/'plan.json').write_text(json.dumps({'collection_end':'2026-11-27T02:00:00+01:00'}));folder=base/'snapshots';folder.mkdir()
   for sec in range(32400,39600,30):
    if sec in missing:continue
    req=epoch+sec;raw=feed(req,[('E1',0)]).SerializeToString();name=datetime.fromtimestamp(req,TZ).strftime('%Y%m%dT%H%M%S')+'-vehicle-positions';(folder/(name+'.pb.gz')).write_bytes(gzip.compress(raw));(folder/(name+'.json')).write_text('{' if sec==broken else json.dumps({'requested_at':datetime.fromtimestamp(req,TZ).isoformat(),'valid_gtfs_rt':True,'http_status':200,'sha256':hashlib.sha256(raw).hexdigest()}))
   before={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in base.rglob('*') if p.is_file()};v=analyze(root,day,0);self.assertEqual(before,{str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in base.rglob('*') if p.is_file()});return v
 def test_continuous_is_not_partial(self):
  v=self.run_case();self.assertFalse(v['partial']);self.assertEqual(v['quality']['requestGaps'],0)
 def test_boundary_gap_marks_both_hours(self):
  v=self.run_case(missing=(35970,36000,36030));self.assertEqual(v['quality']['maxRequestGapSeconds'],120);self.assertEqual(v['quality']['requestGaps'],1);self.assertTrue(v['partial']);self.assertEqual([h['requestGaps'] for h in v['hours']],[1,1]);self.assertTrue(all(h['partial'] for h in v['hours']));self.assertEqual(v['peak']['total'],1)
 def test_unreadable_metadata_is_not_assigned_to_previous_hour(self):
  v=self.run_case(broken=36000);self.assertEqual(v['quality']['invalid'],1);self.assertEqual(v['quality']['invalidUnassigned'],1);self.assertEqual([h['invalid'] for h in v['hours']],[0,0]);self.assertTrue(v['partial'])
 def test_internal_gap_only_marks_its_hour(self):
  v=self.run_case(missing=(33000,33030,33060));self.assertEqual([h['requestGaps'] for h in v['hours']],[1,0]);self.assertFalse(v['hours'][1]['partial'])
if __name__=='__main__':unittest.main()
