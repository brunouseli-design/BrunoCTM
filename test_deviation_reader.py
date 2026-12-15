import unittest
from types import SimpleNamespace
from deviation_reader import Detector,projection,xy
class FakeCatalog:
 day='2026-11-24';sha='frozen';epoch=0
 trips={'A':{'line':'1','direction':'0','destination':'Nord','shape':'shape'},'B':{'line':'1','direction':'0','destination':'Nord','shape':'shape'}}
 groups={('1','0'):{'shape'}};shapes={'shape':[[39.2,9.1],[39.21,9.1]]}
 def usable(self,t):return True
 def offset(self,t,p):return abs(p[1]-9.1)*86140
 def nearest(self,p):return {'name':'Riferimento','id':'S','distance':50}
class DetectionTests(unittest.TestCase):
 def detector(self):return Detector(FakeCatalog())
 def add(self,d,seconds,longitude,trip='A',label='E1',lat=39.2):d.point(trip,label,seconds,lat,longitude)
 def test_return_and_evidence(self):
  d=self.detector();self.add(d,100,9.1)
  for t,lat in [(130,39.2001),(160,39.201),(190,39.202)]:self.add(d,t,9.102,lat=lat)
  self.add(d,220,9.1,lat=39.2021);e=d.s['events'][0]
  self.assertEqual(e['classification'],'observed_departure_return');self.assertEqual(e['before']['at'],100);self.assertEqual(e['after']['at'],220);self.assertEqual(e['outsidePoints'],3)
 def test_single_gps_jump_not_event(self):
  d=self.detector();self.add(d,100,9.1);self.add(d,130,9.102);self.add(d,160,9.1);self.assertFalse(d.s['events'])
 def test_stationary_offset_not_event(self):
  d=self.detector()
  for t in [100,130,160,190]:self.add(d,t,9.102)
  self.assertFalse(d.s['events'])
 def test_gap_never_connects_return(self):
  d=self.detector();self.add(d,100,9.1)
  for t,lat in [(130,39.2001),(160,39.201),(190,39.202)]:self.add(d,t,9.102,lat=lat)
  self.add(d,400,9.1,lat=39.202)
  self.assertEqual(d.s['events'][0]['classification'],'persistent_offroute');self.assertIsNone(d.s['events'][0]['after'])
 def test_trip_and_vehicle_are_separate(self):
  d=self.detector();self.add(d,100,9.102);self.add(d,130,9.102,trip='B',lat=39.201);self.add(d,160,9.102,label='E2',lat=39.202);self.assertFalse(d.s['events'])
 def test_duplicates_and_normal_route(self):
  d=self.detector()
  for t in [100,100,130,160,190]:self.add(d,t,9.1001,lat=39.2+(t-100)/100000)
  self.assertFalse(d.s['events']);self.assertEqual(d.s['quality']['duplicatePoints'],1)
 def test_resume_keeps_identity(self):
  d=self.detector();self.add(d,100,9.1);self.add(d,130,9.102,lat=39.2001);self.add(d,160,9.102,lat=39.201)
  resumed=Detector(FakeCatalog(),d.s);self.add(resumed,190,9.102,lat=39.202);self.add(resumed,220,9.1,lat=39.2021)
  self.assertEqual(len(resumed.s['events']),1);self.assertEqual(resumed.s['events'][0]['classification'],'observed_departure_return')
 def test_static_changed_refused(self):
  d=self.detector();d.s['staticSha256']='changed'
  with self.assertRaises(ValueError):Detector(FakeCatalog(),d.s)
class ArchiveTests(unittest.TestCase):
 def test_freshness_explicit_day_and_midnight(self):
  import tempfile,json,gzip
  from pathlib import Path
  from datetime import datetime,timezone
  from google.transit import gtfs_realtime_pb2 as pb
  c=FakeCatalog();c.epoch=datetime.fromisoformat('2026-11-24T00:00:00+01:00').timestamp()
  c.trips={'A':{**c.trips['A'],'start':0,'end':90000}}
  for sd,fresh,expected in [('20261124',True,1),('',True,0),('20261123',True,0),('20261124',False,0)]:
   d=Detector(c);at=int(c.epoch+87000);feed=pb.FeedMessage();feed.header.gtfs_realtime_version='2.0';feed.header.timestamp=at if fresh else at-500
   e=feed.entity.add();e.id='a';v=e.vehicle;v.trip.trip_id='A';v.trip.start_date=sd;v.vehicle.label='E1';v.timestamp=at;v.position.latitude=39.2;v.position.longitude=9.1
   with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp)/'sample-vehicle-positions.json';p.write_text(json.dumps({'requested_at':datetime.fromtimestamp(at,timezone.utc).isoformat(),'valid_gtfs_rt':True}));p.with_suffix('.pb.gz').write_bytes(gzip.compress(feed.SerializeToString()));d.file(p,at+10)
   self.assertEqual(d.s['quality']['usablePoints'],expected,(sd,fresh))
if __name__=='__main__':unittest.main()
