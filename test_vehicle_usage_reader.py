import unittest
from vehicle_usage_reader import Usage,match_service
class UsageTests(unittest.TestCase):
 def test_changes_and_gaps_do_not_add_distance_or_time(self):
  u=Usage('2026-11-24');a={'line':'1','destination':'Nord'};b={'line':'M','destination':'Sud'}
  u.point('E1','A',a,100,39.2,9.1);u.point('E1','A',a,130,39.2001,9.1)
  u.point('E1','B',a,160,39.2002,9.1) # same line, new trip: no bridge
  u.point('E1','B',a,190,39.2003,9.1)
  u.point('E1','B',a,400,39.2004,9.1) # same stay, long gap: no bridge
  u.point('E1','C',b,430,39.2005,9.1);u.point('E1','C',b,460,39.2006,9.1)
  v=u.s['vehicles']['E1'];self.assertEqual(len(v['stays']),2);self.assertEqual(v['stays'][0]['seconds'],60);self.assertEqual(v['stays'][1]['seconds'],30);self.assertEqual(v['longGaps'],1);self.assertEqual(v['tripChanges'],2)
  self.assertAlmostEqual(sum(s['km'] for s in v['stays']),.03336,places=4)
 def test_out_of_order_and_duplicate_do_not_change_line(self):
  u=Usage('2026-11-24');u.point('1','A',{'line':'1'},100,39.2,9.1);u.point('1','B',{'line':'M'},100,39.3,9.2);u.point('1','B',{'line':'M'},90,39.3,9.2)
  v=u.s['vehicles']['1'];self.assertEqual(v['duplicates'],2);self.assertEqual(len(v['stays']),1)
 def test_speed_and_stationary_time(self):
  u=Usage('2026-11-24');t={'line':'1'};u.point('1','A',t,100,39.2,9.1);u.point('1','A',t,130,40.2,9.1);u.point('1','A',t,160,40.2,9.1)
  v=u.s['vehicles']['1'];self.assertEqual(v['unrealisticSegments'],1);self.assertEqual(v['stays'][0]['seconds'],30);self.assertEqual(v['stays'][0]['km'],0)
 def test_resume_and_return_to_line(self):
  u=Usage('2026-11-24');u.point('1','A',{'line':'1'},100,39.2,9.1);v=Usage('2026-11-24',u.s);v.point('1','B',{'line':'M'},130,39.2,9.1);v.point('1','C',{'line':'1'},160,39.2,9.1)
  self.assertEqual([s['line'] for s in v.s['vehicles']['1']['stays']],['1','M','1'])
 def test_service_date_and_after_midnight(self):
  c={'day':'2026-11-24','epoch':100000,'trips':{'A':{'start':86000,'end':90000,'line':'1'}}}
  other={'day':'2026-11-25','epoch':186400,'trips':{'A':{'start':0,'end':3600,'line':'1'}}}
  previous={'day':'2026-11-23','epoch':13600,'trips':{}}
  self.assertIsNotNone(match_service('A','20261124',187000,[c,other,previous],c['day']))
  self.assertIsNone(match_service('A','',187000,[c,other,previous],c['day']))
  self.assertIsNone(match_service('A','20261125',187000,[c,other,previous],c['day']))
class TrackTests(unittest.TestCase):
 def test_trace_keeps_original_points_and_associations(self):
  from vehicle_usage_reader import Track
  t=Track('2026-11-21','538');meta={'line':'PF','destination':'Poetto','direction':'0'}
  t.point('999','A',meta,100,39.2,9.1);t.point('538','A',meta,100,39.2,9.1);t.point('538','A',meta,100,39.2,9.1)
  resumed=Track('2026-11-21','538',t.s);resumed.point('538','B',{'line':'30'},250,39.21,9.11)
  self.assertEqual(len(resumed.s['points']),2);self.assertEqual(resumed.s['points'][0]['lat'],39.2);self.assertEqual(resumed.s['points'][1]['trip'],'B');self.assertEqual(resumed.s['quality']['duplicates'],1)
if __name__=='__main__':unittest.main()
