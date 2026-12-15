import csv,gzip,json,sqlite3,tempfile,unittest,zipfile
from unittest.mock import patch
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from google.transit import gtfs_realtime_pb2 as pb
from history_reader import Reader
class Tests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.base=Path(self.tmp.name)/'2026-11-22';self.base.mkdir();self.epoch=datetime(2026,11,22,tzinfo=ZoneInfo('Europe/Rome')).timestamp()
  (self.base/'plan.json').write_text(json.dumps({'service_date':'2026-11-22','collection_end':'2026-11-23T02:00:00+01:00'}))
  with sqlite3.connect(self.base/'schedule.sqlite') as db:
   db.executescript('CREATE TABLE trips(trip,route);CREATE TABLE stops(trip,seq,stop,arrival,departure);');db.execute('INSERT INTO trips VALUES (?,?)',('X','1N'));db.executemany('INSERT INTO stops VALUES (?,?,?,?,?)',[('X',1,'A',3600,3600),('X',2,'B',4000,4000),('X',3,'C',4500,4500),('X',4,'A',5000,5000)])
  with zipfile.ZipFile(self.base/'static.zip','w') as z:z.writestr('stops.txt','stop_id,stop_name,stop_lat,stop_lon\nA,A,39.2,9.1\nB,B,39.21,9.1\nC,C,39.205,9.1\n')
  self.r=Reader(self.base)
 def tearDown(self):self.tmp.cleanup()
 def vehicle(self,seq,lat,status=2,stop=''):
  v=pb.VehiclePosition();v.trip.trip_id='X';v.trip.start_date='20261122';v.position.latitude=lat;v.position.longitude=9.1;v.current_stop_sequence=seq;v.current_status=status;v.stop_id=stop;return v
 def test_circle(self):
  self.r.observe(self.vehicle(1,39.2,1,'A'),self.epoch+3600);self.assertIsNone(self.r.states['X']['confirmedAt'])
  self.r.observe(self.vehicle(2,39.21),self.epoch+4000);self.r.observe(self.vehicle(3,39.2),self.epoch+4500);self.assertIsNone(self.r.states['X']['confirmedAt']);self.assertIsNotNone(self.r.states['X']['approachAt'])
  self.r.observe(self.vehicle(8,39.2,1,'A'),self.epoch+4900);self.assertIsNone(self.r.states['X']['confirmedAt'])
  self.r.observe(self.vehicle(4,39.2,1,'B'),self.epoch+4950);self.assertIsNone(self.r.states['X']['confirmedAt'])
  self.r.observe(self.vehicle(4,39.2,1,'A'),self.epoch+5000);self.assertEqual(self.r.states['X']['confirmedAt'],self.epoch+5000)
 def test_missing_date(self):
  v=self.vehicle(1,39.2);v.trip.start_date='';self.assertEqual(self.r.match(v.trip,self.epoch+3700),('2026-11-22','inferred'));self.assertIsNone(self.r.match(v.trip,self.epoch+50000)[0])
 def test_empty_feed(self):
  snap=self.base/'snapshots';snap.mkdir();f=pb.FeedMessage();f.header.gtfs_realtime_version='2.0';f.header.timestamp=int(self.epoch+6000)
  p=snap/'20261122T000000Z-vehicle-positions.json';p.write_text(json.dumps({'requested_at':datetime.fromtimestamp(self.epoch+6000,ZoneInfo('UTC')).isoformat(),'valid_gtfs_rt':True,'target_interval_seconds':30}));p.with_suffix('.pb.gz').write_bytes(gzip.compress(f.SerializeToString()));self.r.scan();payload=self.r.payload();self.assertIsNone(payload['lastUsablePositionAt']);self.assertEqual(payload['asOf'],self.epoch+6000);self.assertEqual(payload['feeds']['vehicle-positions']['emptySnapshots'],1);self.assertTrue(any(g.get('boundary')=='initial' for g in payload['quality']['gaps']));
  with patch('history_reader.time.time',return_value=self.epoch+110000):self.assertTrue(any(g.get('boundary')=='final' for g in self.r.payload()['quality']['gaps']))
 def test_bounded_scan(self):
  self.r.scan(max_seconds=0);self.assertEqual(len(self.r.processed),0)
if __name__=='__main__':unittest.main()
