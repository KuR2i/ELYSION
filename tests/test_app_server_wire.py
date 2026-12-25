'''Actual local child pipe testing; only Python synthetic fixture, no auth/net/model.'''
import json,os,sys,time,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from elysion_dev import app_server_provider as a
from elysion_dev import providers
from test_app_server_provider import init,catalog_fixture,PROMPT,RID,OUT
class WireTests(unittest.TestCase):
 def test_bound_transport_complete(self):
  with tempfile.TemporaryDirectory() as d:
   work=Path(d).resolve();events=init()
   for entry in events:
    data=entry.get('result',entry.get('params',{}))
    if 'cwd' in data:data['cwd']=str(work)
    if 'thread' in data:data['thread']['cwd']=str(work)
   seq=[events[:1],[],events[1:2],[catalog_fixture()],events[2:5],events[5:6],events[6:12],events[12:]]
   code='import json,sys\npackets='+repr(seq)+'\nfor packet in packets:\n line=sys.stdin.readline()\n if not line:sys.exit(2)\n json.loads(line)\n for item in packet:print(json.dumps(item),flush=True)\nif sys.stdin.read():sys.exit(3)\n'
   config=type('FixtureConfig',(),{'timeout_seconds':10,'max_output_bytes':524288,'model':None})()
   with patch.object(a,'command',return_value=[sys.executable,'-I','-B','-c',code]):
    result=a.run_provider(config,Path(sys.executable),work,PROMPT,RID)
   self.assertEqual(result.state,providers.VERIFIED_OUTPUT)
   self.assertEqual(result.text,OUT)
   self.assertTrue(result.receipt['protocol_diagnostic']['process_closed'])
   self.assertEqual(result.receipt['exit_code'],0)
   self.assertNotIn('synthetic-id',json.dumps(result.receipt))
 def test_actual_pipe_malformed_before_turn(self):
  with tempfile.TemporaryDirectory() as d:
   work=Path(d).resolve()
   code='import sys\nsys.stdin.readline()\nprint("{bad",flush=True)\n'
   config=type('FixtureConfig',(),{'timeout_seconds':3,'max_output_bytes':4096,'model':None})()
   with patch.object(a,'command',return_value=[sys.executable,'-I','-B','-c',code]):
    result=a.run_provider(config,Path(sys.executable),work,PROMPT,RID)
   self.assertEqual(result.state,providers.HOLD_LOCAL_CONFIG)
   self.assertFalse(result.receipt['protocol_diagnostic']['turn_sent'])
   self.assertIsNone(result.text)
if __name__=='__main__':unittest.main()
