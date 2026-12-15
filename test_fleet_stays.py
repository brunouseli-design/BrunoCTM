import unittest
from pathlib import Path
s=Path(__file__).with_name('fleet_stays_analysis.py').read_text();block=s[s.index("    stays=d.setdefault"):s.index('    if prev:\n     pt,')];block='\n'.join(l[4:] for l in block.splitlines());block=block.replace("d['duplicates']+=1;continue","raise ValueError('duplicate')")
def run(obs):
 days={};prevs={}
 for day,route,ts,trip in obs:
  d=days.setdefault(day,{});prev=prevs.get(day);ns=dict(d=d,prev=prev,ts=ts,route=route);exec(block,{},ns);prevs[day]=(ts,0,0,trip)
 return days
class Tests(unittest.TestCase):
 def test_route_changes(self):
  d=run([('7','8',0,'a'),('7','8',30,'b'),('7','1Q',60,'c'),('7','8',90,'d')]);self.assertEqual([t['line'] for t in d['7']['stays']],['8','1Q','8'])
 def test_gap(self):
  d=run([('7','8',0,'a'),('7','8',1000,'b')]);self.assertEqual(len(d['7']['stays']),1);self.assertEqual(d['7']['stays'][0]['gaps'],1)
 def test_service_day(self):
  d=run([('7','8',90000,'a'),('8','1Q',91000,'b')]);self.assertEqual(sum(max(0,len(x['stays'])-1) for x in d.values()),0)
unittest.main()
