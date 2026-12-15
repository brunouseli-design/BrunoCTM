import unittest
from types import SimpleNamespace as N
from stop_history_reader import choose_visit,match_day,distance
class StopHistoryTest(unittest.TestCase):
 def test_repeated_visit(self):
  self.assertIsNone(choose_visit([{'seq':1,'planned':1000},{'seq':4,'planned':1100}],1050))
  self.assertEqual(choose_visit([{'seq':1,'planned':1000},{'seq':4,'planned':1100}],1050,4)['seq'],4)
 def test_identity(self):
  v=N(trip=N(start_date='',start_time=''))
  self.assertFalse(match_day(v,1000,'2026-11-19',(900,1200),[(900,1100)]))
  v.trip.start_date='20261119'
  self.assertTrue(match_day(v,1000,'2026-11-19',(900,1200),[(900,1100)]))
  v.trip.start_date='20261118';self.assertFalse(match_day(v,1000,'2026-11-19',(900,1200),[]))
 def test_distance(self):
  self.assertEqual(distance((39,9),(39,9)),0)
  self.assertGreater(distance((39,9),(39.001,9)),100)
if __name__=='__main__':unittest.main()
