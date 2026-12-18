from datetime import datetime, date, timezone
from pathlib import Path
import gzip, hashlib, io, json, os, tempfile, time, unittest, zipfile
from unittest.mock import patch
from types import SimpleNamespace
import app, v2_archive as va, collection_runtime as cr
def fixture():
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w') as z:
        for name in ('agency','routes','trips','stops','stop_times','calendar'):z.writestr(name+'.txt',name)
    return b.getvalue()
class Audit(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.day=date(2026,12,18)
        self.base=Path(self.temp.name)/self.day.isoformat()
        self.requests=[]
        self.base.mkdir()
        self.feed_stamp=1797577200
        self.static_edition=fixture()
        def req(url,_):
            self.requests.append(url)
            if url==app.STATIC:data=self.static_edition
            else:
                feed=app.pb.FeedMessage();feed.header.gtfs_realtime_version='2.0'
                if self.feed_stamp is not None:feed.header.timestamp=self.feed_stamp
                kind=url.split('/')[-1][8:-3]
                if kind!='service-alerts':
                    entity=feed.entity.add();entity.id='test';getattr(entity,va.FEEDS[kind]).SetInParent()
                    if kind=='trip-updates_v2':entity.trip_update.trip.trip_id='tripSample'
                data=feed.SerializeToString()
            return data,dict(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data),http_status=200)
        self.m=SimpleNamespace(BASE=self.base, DAY=self.day,STATIC=app.STATIC,request=req,
                 POLL_SECONDS=30,pb=app.pb,atomic=app.atomic,save_json=app.save_json)
    def test_exact_urls_and_paths(self):
        for kind in va.FEEDS:
            row=va.capture(self.m,1797577200,kind)
            self.assertTrue(row['valid_gtfs_rt'])
            self.assertEqual(row['url'],va.BASE_URL+'gtfs-rt-'+kind+'.pb')
            self.assertEqual(row['entities'],0 if kind=='service-alerts' else 1)
            p=self.base/row['payload']
            self.assertEqual(p.parent.name,'v2')
            self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(),row['gzip_sha256'])
            self.assertEqual(hashlib.sha256(gzip.decompress(p.read_bytes())).hexdigest(),row['sha256'])
    def test_existing_capture_not_fetched_or_overwritten(self):
        kind='vehicle-positions_v2'
        first=va.capture(self.m,1797577200,kind)
        self.assertEqual(va.capture(self.m,1797577200,kind),first)
        self.assertEqual(len(self.requests),1)
    def test_orphan_never_overwritten(self):
        stem=self.base/'snapshots/20261218/v2/20261218T070000Z-service-alerts.pb.gz'
        stem.parent.mkdir(parents=True)
        stem.write_bytes(b'old')
        q=va.capture(self.m,1797577200,'service-alerts')
        self.assertFalse(q['valid_gtfs_rt']);self.assertEqual(stem.read_bytes(),b'old')
    def test_empty_alert_is_valid(self):
        self.assertEqual(va.capture(self.m,1797577200,'service-alerts')['entities'],0)
    def test_static_altered_does_not_replace_frozen(self):
        (self.base/'static.zip').write_bytes(b'keep')
        row=va.static(self.m)
        self.assertFalse(row['same_as_frozen']);self.assertTrue(row['payload'].startswith('static-v2-'))
        self.assertEqual((self.base/'static.zip').read_bytes(),b'keep')
        self.assertEqual((self.base/row['payload']).read_bytes(),fixture())
    def test_static_equal_reuses_frozen(self):
        (self.base/'static.zip').write_bytes(fixture())
        row=va.static(self.m)
        self.assertTrue(row['same_as_frozen']);self.assertEqual(row['payload'],'static.zip')
    def test_pool_and_status(self):
        a=va.Archive(self.m)
        with patch.object(va.os,'statvfs',return_value=SimpleNamespace(f_bavail=4000000,f_frsize=1024)), patch.object(va.time,'time',return_value=1797578000):
            a.submit(1797577200,True);a.close()
        self.assertEqual(len(self.requests),4)
        q=va.latest(self.temp.name,self.day)['days'][self.day.isoformat()]
        self.assertEqual(set(q),{'static.json','trip-updates_v2-last.json','service-alerts-last.json','vehicle-positions_v2-last.json'})
        self.assertNotIn('http_status',q['service-alerts-last.json'])
    def test_header_status_distinct_from_payload_validity(self):
        for i,(stamp,state) in enumerate(((1797577200,"fresh"),(1797577000,"stale"),(1797577250,"future"),(None,"missing"))):
            self.feed_stamp=stamp
            with patch.object(va.time,"time",return_value=1797577220):
                r=va.capture(self.m,1797577210+i,'service-alerts')
            self.assertTrue(r['valid_gtfs_rt']);self.assertEqual(r['header_state'],state)
        q=va.latest(self.temp.name,self.day)['days'][self.day.isoformat()]
        self.assertEqual(q['service-alerts-last.json']['header_state'],'missing')
        self.assertEqual(q['service-alerts-last-fresh.json']['header_state'],'fresh')
    def test_continuous_static_versions_are_retained(self):
        with patch.object(va.time,'time',return_value=1797577200):
            old=va.static(self.m)
        zz=io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(fixture())) as src,zipfile.ZipFile(zz,'w') as dst:
            for n in src.namelist():dst.writestr(n,src.read(n)+b'_new')
        self.static_edition=zz.getvalue()
        with patch.object(va.time,'time',return_value=1797577200+120):
            self.assertIsNone(va.static(self.m))
        with patch.object(va.time,'time',return_value=1797577200+va.STATIC_CHECK_SECONDS):
            new=va.static(self.m)
        self.assertNotEqual(old['sha256'],new['sha256'])
        for r in (old,new):
            self.assertTrue((self.base/r['payload']).exists())
            self.assertTrue((self.base/'v2-archive'/('static-'+r['sha256']+'.json')).exists())
    def test_capacity_only_defers_supplement(self):
        a=va.Archive(self.m)
        with patch.object(va.os,'statvfs',return_value=SimpleNamespace(f_bavail=1,f_frsize=1024)):
            a.submit(1797577200,True)
        a.close();self.assertEqual(self.requests,[])
    def test_closure_finishes_v2_before_claim(self):
        clock=lambda:1797577200
        j=cr.ServiceDay(self.temp.name,self.day,clock=clock)
        j.manage_static=lambda _:setattr(j,'plan',{'collection_end':datetime.fromtimestamp(clock(),timezone.utc).isoformat()})
        flag=[]
        def close():
            flag.append(not (Path(self.temp.name)/'ctm-runtime-v2/closed/2026-12-18.json').exists())
        j.v2.close=close
        self.assertIsNone(j.step())
        self.assertEqual(flag,[True])
if __name__=='__main__':unittest.main()
