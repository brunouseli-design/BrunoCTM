import tempfile,sqlite3,zipfile,json,gzip,time
from pathlib import Path
from google.transit import gtfs_realtime_pb2 as pb
from stop_history_reader import extract
with tempfile.TemporaryDirectory() as td:
 root=Path(td);day='2026-11-19';base=root/day;base.mkdir();db=sqlite3.connect(base/'schedule.sqlite');db.executescript("CREATE TABLE trips(trip text,route text); CREATE TABLE stops(trip text,seq int,stop text,arrival int,departure int);INSERT INTO trips VALUES('t','10');INSERT INTO stops VALUES('t',1,'A',3600,3600),('t',2,'B',4000,4000);");db.commit();db.close()
 with zipfile.ZipFile(base/'static.zip','w') as z:z.writestr('stops.txt','stop_id,stop_name,stop_lat,stop_lon\nA,Test,39,9\n')
 from datetime import datetime
 from zoneinfo import ZoneInfo
 at=int(datetime.fromisoformat(day+'T01:00:00').replace(tzinfo=ZoneInfo('Europe/Rome')).timestamp())
 folder=base/'snapshots'/'20261119';folder.mkdir(parents=True)
 for i in range(2):
  ts=at+30*i;f=pb.FeedMessage();f.header.gtfs_realtime_version='2.0';f.header.timestamp=ts;e=f.entity.add();e.id='e';v=e.vehicle;v.trip.trip_id='t';v.trip.start_date='20261119';v.vehicle.label='237';v.timestamp=ts;v.position.latitude=39;v.position.longitude=9;v.current_stop_sequence=1
  p=folder/f'20261119T0000{i}0Z-vehicle-positions.json';p.write_text(json.dumps({'requested_at':datetime.fromtimestamp(ts,ZoneInfo('UTC')).isoformat(),'valid_gtfs_rt':True}));p.with_suffix('.pb.gz').write_bytes(gzip.compress(f.SerializeToString()))
 r=extract(root,{'day':day,'stop':'A'},throttle=0);assert len(r['rows'])==1,r;assert r['rows'][0]['label']=='237';print('PASS full archive extraction with SQLite, frozen ZIP, gzipped protobuf, exact service date and repeated GPS deduplication')
