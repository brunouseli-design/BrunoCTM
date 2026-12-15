import unittest,importlib.util
from datetime import datetime,date
from zoneinfo import ZoneInfo
from pathlib import Path
from line_crossings_daily import target,eligible
T=ZoneInfo('Europe/Rome')
class End(unittest.TestCase):
 def test_final(self):self.assertEqual(target(datetime(2027,1,1,6,tzinfo=T)),date(2026,12,31))
 def test_before_buffer(self):self.assertFalse(eligible(date(2026,12,31),datetime(2027,1,1,6,tzinfo=T),{'collection_end':'2027-01-01T06:30:00+01:00'}))
 def test_after_buffer(self):self.assertTrue(eligible(date(2026,12,31),datetime(2027,1,1,7,tzinfo=T),{'collection_end':'2027-01-01T06:30:00+01:00'}))
 def test_cap(self):self.assertEqual(target(datetime(2027,1,5,6,tzinfo=T)),date(2026,12,31))
 def test_no_early_close(self):self.assertFalse(eligible(date(2026,12,31),datetime(2026,12,31,23,tzinfo=T),{'collection_end':'2027-01-01T02:00:00+01:00'}))
 def test_readers(self):
  for f in ['daily_reader_supervisor.py','stop_history_reader.py','address_history_reader.py','vehicle_usage_reader.py','deviation_reader.py']:
   self.assertIn('datetime(2027,1,1,',Path(f).read_text(),f)
unittest.main()
