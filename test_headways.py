import unittest,tempfile,json,csv,io,sqlite3,zipfile
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from google.transit import gtfs_realtime_pb2 as pb
from headway_reader import Headways,summarize
class HeadwayTests(unittest.TestCase):
 def test_statistics_and_gaps(self):
  self.assertEqual(summarize([100,700,1600],0,3600,[])['meanSeconds'],750)
  self.assertEqual(summarize([100],0,3600,[])['meanSeconds'],None)
  self.assertEqual(summarize([100,100],0,3600,[])['passages'],2)
  self.assertEqual(summarize([100,100],0,3600,[])['meanSeconds'],0)
  q=summarize([100,700,1600],0,3600,[(800,900)]);self.assertEqual(q['meanSeconds'],600);self.assertEqual(q['excludedIntervals'],1)
 def test_gps_unique_trip_stop_and_directions(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);base=root/'2026-11-11';base.mkdir();epoch=datetime(2026,11,11,tzinfo=ZoneInfo('Europe/Rome')).timestamp()
   with sqlite3.connect(base/'schedule.sqlite') as db:
    db.executescript('CREATE TABLE trips(trip,route);CREATE TABLE stops(trip,seq,stop,arrival,departure);')
    for i,start in enumerate([7*3600+600,7*3600+1200,7*3600+2100]):db.execute('INSERT INTO trips VALUES (?,?)',(str(i),'1'));db.executemany('INSERT INTO stops VALUES (?,?,?,?,?)',[(str(i),1,'A',start,start),(str(i),2,'B',start+600,start+600)])
   with zipfile.ZipFile(base/'static.zip','w') as z:z.writestr('stops.txt','stop_id,stop_name,stop_lat,stop_lon\nA,Via Roma,39.2,9.1\nB,Capolinea B,39.21,9.1\n');z.writestr('trips.txt','trip_id,direction_id,trip_headsign\n0,0,Capolinea B\n1,0,Capolinea B\n2,0,Capolinea B\n')
   r=Headways(root);r.load(base.name)
   for i,start in enumerate([7*3600+600,7*3600+1200,7*3600+2100]):
    v=pb.VehiclePosition();v.trip.trip_id=str(i);v.trip.start_date='20261111';v.vehicle.id=str(i);v.position.latitude=39.2;v.position.longitude=9.1;r.record(v,epoch+start);r.record(v,epoch+start+30)
   r.latest_request=epoch+8*3600;r.coverage={epoch+7*3600+i*30:True for i in range(121)};p=r.payload(epoch+8*3600);g=p['results']['1|A'][0];self.assertEqual(g['passages'],3);self.assertEqual(g['meanSeconds'],750);self.assertEqual(p['coverageSeconds'],3600)
   self.assertEqual(len(r.events),3)
   fresh=Headways(root);early=fresh.load(base.name,epoch+7*3600);self.assertEqual(len(early['trips']),3)
   late=fresh.load(base.name,epoch+14*3600);self.assertEqual(len(late['trips']),0);self.assertEqual(late['loadedAt'],epoch+14*3600)
if __name__=='__main__':unittest.main()
