import unittest,tempfile,sqlite3,json,gzip,hashlib
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from google.transit import gtfs_realtime_pb2 as pb
from fleet_peaks_reader import snapshot_labels,counts,analyze
TZ=ZoneInfo('Europe/Rome');day='2026-11-26';epoch=datetime.fromisoformat(day).replace(tzinfo=TZ).timestamp()
def feed(req,items):
 f=pb.FeedMessage();f.header.gtfs_realtime_version='2.0';f.header.timestamp=int(req)
 for i,(label,age) in enumerate(items):
  e=f.entity.add();e.id=str(i);v=e.vehicle;v.vehicle.label=label;v.trip.trip_id='a';v.trip.start_date='20261126';v.timestamp=int(req-age);v.position.latitude=39.2;v.position.longitude=9.1
 return f
class Peaks(unittest.TestCase):
 def test_dedup_and_freshness(self):
  req=epoch+3600;f=feed(req,[('E1',10),(' e1 ',10),('701',10),('901',10),('237',121)])
  schedules={day:{'a':('1',0,100000)}};labels=snapshot_labels(f,req,day,schedules);self.assertEqual(counts(labels),dict(total=3,BEV=1,FILOBUS=1,HYDROGEN=1,DIESEL=0));f.entity[0].vehicle.trip.start_date='20261125';self.assertEqual(len(snapshot_labels(f,req,day,schedules)),3)
 def test_same_snapshot_not_sum_of_separate_maxima_and_night(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);base=root/day;base.mkdir();db=sqlite3.connect(base/'schedule.sqlite');db.executescript('CREATE TABLE trips(trip TEXT,route TEXT);CREATE TABLE stops(trip TEXT,departure INTEGER,arrival INTEGER);');db.execute('INSERT INTO trips VALUES(?,?)',('a','1'));db.executemany('INSERT INTO stops VALUES(?,?,?)',[('a',3600,3600),('a',90000,90000)]);db.commit();db.close();(base/'plan.json').write_text(json.dumps({'collection_end':'2026-11-27T02:00:00+01:00'}));folder=base/'snapshots';folder.mkdir()
   for i,(seconds,items) in enumerate([(3600,[('E1',0),('E2',0)]),(3630,[('701',0),('702',0),('237',0)]),(7200,[]),(86430,[('901',0)])]):
    req=epoch+seconds;raw=feed(req,items).SerializeToString();name=datetime.fromtimestamp(req,ZoneInfo('UTC')).strftime('%Y%m%dT%H%M%SZ')+'-vehicle-positions';(folder/(name+'.pb.gz')).write_bytes(gzip.compress(raw));(folder/(name+'.json')).write_text(json.dumps({'requested_at':datetime.fromtimestamp(req,TZ).isoformat(),'valid_gtfs_rt':True,'http_status':200,'sha256':hashlib.sha256(raw).hexdigest()}))
   result=analyze(root,day,0);self.assertEqual(result['peak']['total'],3);self.assertEqual(result['peak']['BEV'],0);self.assertEqual(result['peak']['FILOBUS'],2);self.assertEqual(result['unique']['total'],6);self.assertIsNone(next(h for h in result['hours'] if h['hour']==2)['peak']);self.assertEqual(next(h for h in result['hours'] if h['hour']==24)['peak']['HYDROGEN'],1);self.assertTrue(result['partial']);self.assertEqual(result['quality']['empty'],1);self.assertEqual(len(list(folder.iterdir())),8)
if __name__=='__main__':unittest.main()
