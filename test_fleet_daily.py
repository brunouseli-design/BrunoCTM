import unittest
from datetime import datetime,date
from zoneinfo import ZoneInfo
from fleet_daily_runner import target,eligible
T=ZoneInfo('Europe/Rome')
class Daily(unittest.TestCase):
 def test_tomorrow(self):self.assertEqual(target(datetime(2026,11,15,6,tzinfo=T)),date(2026,11,14))
 def test_buffer(self):
  p={'collection_end':'2026-11-15T06:20:00+01:00'}
  self.assertFalse(eligible(date(2026,11,14),datetime(2026,11,15,6,tzinfo=T),p));self.assertTrue(eligible(date(2026,11,14),datetime(2026,11,15,6,25,tzinfo=T),p))
 def test_stop(self):self.assertEqual(target(datetime(2026,12,6,6,tzinfo=T)),date(2026,12,5))
 def test_final_day(self):self.assertEqual(target(datetime(2027,1,1,6,tzinfo=T)),date(2026,12,31))
 def test_after_period(self):self.assertEqual(target(datetime(2027,1,5,6,tzinfo=T)),date(2026,12,31))
 def test_current_day_excluded(self):self.assertFalse(eligible(date(2026,11,15),datetime(2026,11,15,15,tzinfo=T),{'collection_end':'2026-11-15T10:00:00+01:00'}))
unittest.main()
