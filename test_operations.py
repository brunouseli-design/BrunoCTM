import tempfile,unittest,time,fcntl
from pathlib import Path
from operations_guardian import locked,should_restart_collector
class OperationsTests(unittest.TestCase):
 def test_lock_detects_live_and_dead_without_signal(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'runner.lock'
   self.assertFalse(locked(p))
   with p.open('a') as owner:
    fcntl.flock(owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
    self.assertTrue(locked(p))
    self.assertFalse(should_restart_collector(True,1,10,1_000_000_000,True))
   self.assertFalse(locked(p));self.assertTrue(should_restart_collector(False,1,10,1_000_000_000,True))
 def test_no_restart_after_deadline_or_without_capacity_or_changed_code(self):
  for args in [(False,10,10,1_000_000_000,True),(False,1,10,399_999_999,True),(False,1,10,1_000_000_000,False)]:self.assertFalse(should_restart_collector(*args))
if __name__=='__main__':unittest.main()
