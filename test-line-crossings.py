import importlib.util,tempfile,sqlite3,json,zipfile,gzip
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from google.transit import gtfs_realtime_pb2 as pb
spec=importlib.util.spec_from_file_location('lc','line_crossings.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
with tempfile.TemporaryDirectory() as t:
 m.ROOT=Path(t);m.OUT=Path(t)/'derived';m.OUT.mkdir();d='2026-11-07';b=Path(t)/d;b.mkdir();p=b/'snapshots'/d.replace('-','');p.mkdir(parents=True);base=datetime.fromisoformat(d).replace(tzinfo=ZoneInfo('Europe/Rome')).timestamp();(b/'plan.json').write_text(json.dumps({'collection_end':d+'T12:00:00+01:00'}))
 c=sqlite3.connect(b/'schedule.sqlite');c.executescript('create table trips(trip,route);create table stops(trip,seq,stop,arrival,departure);insert into trips values("T","30");insert into stops values("T",1,"A",3600,3600),("T",2,"B",3720,3720),("T",3,"C",3900,3900);');c.close()
 with zipfile.ZipFile(b/'static.zip','w') as z:z.writestr('stops.txt','stop_id,stop_name,stop_lat,stop_lon\nA,Prima,39.2,9.1\nB,Seconda,39.201,9.1\nC,Terza,39.202,9.1\n');z.writestr('routes.txt','route_id,route_short_name\n30,30\n')
 for i,(sec,lat) in enumerate([(3580,39.1998),(3600,39.2),(3620,39.2002),(3700,39.2008),(3720,39.201),(3740,39.2012),(3890,39.2018),(3910,39.2022)]):
  f=pb.FeedMessage();f.header.gtfs_realtime_version='2.0';f.header.timestamp=int(base+sec+3);e=f.entity.add();e.id=str(i);v=e.vehicle;v.vehicle.label='538';v.trip.trip_id='T';v.trip.start_date='20261107';v.timestamp=int(base+sec);v.position.latitude=lat;v.position.longitude=9.1
  x=p/(str(i).zfill(3)+'-vehicle-positions.pb.gz');x.write_bytes(gzip.compress(f.SerializeToString()));x.with_name(x.name.replace('.pb.gz','.json')).write_text(json.dumps({'valid_gtfs_rt':True,'http_status':200,'requested_at':datetime.fromtimestamp(base+sec+3,ZoneInfo('UTC')).isoformat()}))
 out=[];m.exchange=lambda v:out.append(v) or {'status':'stored'};m.process(d);r=out[0]['items'][0]['rows'];assert len(r)==3;assert all(x['at'] is not None for x in r);assert r[1]['elapsed'] is not None;assert r[2]['gap'] and r[2]['elapsed'] is None;assert all(not x['explicitStoppedAt'] for x in r);print('PASS: sequenza GTFS, nomi, intervalli, lacuna non colmata, enum assente non interpretato come sosta')
