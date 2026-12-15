import ast,json,gzip,sqlite3,tempfile,unittest,zipfile
from pathlib import Path
from types import SimpleNamespace as N
# The matching/extraction logic is exercised with deterministic feed entities;
# actual Protobuf decoding is also verified on the server with the archived feed.
source=ast.parse(Path('address_history_reader.py').read_text())
source.body=[n for n in source.body if not(isinstance(n,ast.ImportFrom) and n.module and n.module.startswith('google'))]
class FakeFeed:
 def ParseFromString(self,b):
  v=json.loads(b);self.header=N(timestamp=v['timestamp']);self.entity=[]
  for p in v['points']:
   vehicle=N(timestamp=p['at'],trip=N(trip_id=p.get('trip','T'),start_date=p.get('date','20261119')),position=N(latitude=p['lat'],longitude=p['lon']),vehicle=N(label=p.get('label','237')),HasField=lambda k:True)
   self.entity.append(N(vehicle=vehicle,is_deleted=False,HasField=lambda k:True))
ns={'pb':N(FeedMessage=FakeFeed),'DecodeError':ValueError,'__name__':'test_reader'};exec(compile(source,'address_history_reader.py','exec'),ns)
class Tests(unittest.TestCase):
 def fixture(self,root):
  day='2026-11-19';base=root/day;base.mkdir();db=sqlite3.connect(base/'schedule.sqlite');db.executescript("create table trips(trip text, route text);create table stops(trip text,arrival int, departure int);insert into trips values('T','10');insert into stops values('T',30000,32000);");db.commit();db.close()
  with zipfile.ZipFile(base/'static.zip','w')as z:z.writestr('trips.txt','trip_id,trip_headsign,direction_id\nT,Sant Ignazio,1\n')
  return base
 def test_match_dates(self):
  c={'date':'2026-11-19','epoch':0,'trips':{'T':{'a':0,'b':1000}}};v=N(trip=N(trip_id='T',start_date='20261119'));self.assertIsNotNone(ns['ah_match'](v,500,[c]));v.trip.start_date='20261118';self.assertIsNone(ns['ah_match'](v,500,[c]));v.trip.start_date='';self.assertIsNone(ns['ah_match'](v,500,[c,{**c,'date':'2026-11-18'}]))
 def test_extraction(self):
  with tempfile.TemporaryDirectory()as td:
   root=Path(td);base=self.fixture(root);epoch=ns['datetime'].fromisoformat('2026-11-19').replace(tzinfo=ns['TZ']).timestamp();center=epoch+30600;folder=base/'snapshots'/'20261119';folder.mkdir(parents=True)
   points=[(center-30,39.2162,9.12442),(center,39.21674,9.12442),(center+30,39.2173,9.12442)]
   for at,lat,lon in points:
    name=ns['datetime'].fromtimestamp(at+5,ns['timezone'].utc).strftime('%Y%m%dT%H%M%SZ')+'-vehicle-positions';p=folder/(name+'.json');p.write_text(json.dumps({'requested_at':ns['datetime'].fromtimestamp(at+5,ns['timezone'].utc).isoformat(),'valid_gtfs_rt':True}));p.with_suffix('.pb.gz').write_bytes(gzip.compress(json.dumps({'timestamp':at,'points':[{'at':at,'lat':lat,'lon':lon}]}).encode()))
   job={'id':'a'*32,'day':'2026-11-19','lat':39.21674,'lon':9.12442,'start':center-900,'end':center+900,'cutoff':center+900};r=ns['ah_extract'](root,job,throttle=0);self.assertEqual(r['status'],'ready');self.assertEqual(len(r['rows']),1);self.assertEqual(r['rows'][0]['label'],'237');self.assertEqual(r['rows'][0]['line'],'10');self.assertLess(r['rows'][0]['distance'],1);self.assertEqual(r['quality']['filesRead'],3)
 def test_absent(self):
  with tempfile.TemporaryDirectory()as td:
   job={'id':'b'*32,'day':'2026-11-19','lat':39.2,'lon':9.1,'start':100,'end':200,'cutoff':200};r=ns['ah_extract'](Path(td),job,throttle=0);self.assertEqual(r['rows'],[]);self.assertIsNone(r['quality']['firstAcquisition'])
if __name__=='__main__':unittest.main()
