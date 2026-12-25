"""Pinned v0.179 start response and event shapes, synthetic no-model fixtures."""
import unittest,copy,tempfile,sys,json
from pathlib import Path
from unittest.mock import patch
from elysion_dev import providers
from elysion_dev import app_server_provider as a,core
from elysion_dev.providers import _digest
from test_app_server_provider import init,catalog_fixture,Fake,turn,note,msg,CWD,PROMPT,RID,OUT
class StartDiag(unittest.TestCase):
 def check(self,change,phase,field):
  x=init();change(x);w=Fake(x);p=a.Protocol(w,CWD,PROMPT,RID)
  with self.assertRaises(a.Hold):p.run()
  self.assertEqual((p.phase,p.failure),(phase,field))
  self.assertEqual(sum(c["method"]=="turn/start" for c in w.calls),1)
 def test_normal_official_order(self):
  w=Fake(init());p=a.Protocol(w,CWD,PROMPT,RID);self.assertEqual(p.run(),OUT)
 def test_notify_before_response(self):
  x=init();x.insert(6,x.pop(7));w=Fake(x);p=a.Protocol(w,CWD,PROMPT,RID);self.assertEqual(p.run(),OUT)
 def test_status_then_notify_before_response(self):
  x=init();x.insert(6,x.pop(7));x.insert(6,note("thread/status/changed",{"threadId":"thread","status":{"type":"active","activeFlags":[]}}));w=Fake(x);p=a.Protocol(w,CWD,PROMPT,RID);self.assertEqual(p.run(),OUT)
 def test_rpc_error(self):self.check(lambda x:x.__setitem__(6,{"id":5,"error":{"code":-32602,"message":"sensitive arbitrary value"}}),"TURN_RESPONSE","RPC_ERROR")
 def test_rpc_missing(self):self.check(lambda x:x.__setitem__(6,{"id":5}),"TURN_RESPONSE","RPC_RESULT_MISSING")
 def test_rpc_id(self):self.check(lambda x:x[6].update(id=99),"TURN_RESPONSE","RPC_ID")
 def test_rpc_result_type(self):self.check(lambda x:x[6].update(result=[]),"TURN_RESPONSE","RPC_RESULT_TYPE")
 def test_shape(self):self.check(lambda x:x[6]["result"].update(turn=[]),"TURN_RESPONSE","RESPONSE_TURN_SHAPE")
 def test_response_status(self):self.check(lambda x:x[6]["result"]["turn"].update(status="completed"),"TURN_RESPONSE","RESPONSE_STATUS")
 def test_response_root(self):self.check(lambda x:x[6]["result"]["turn"].update(rootTurnId="private-different-id"),"TURN_RESPONSE","RESPONSE_ROOT")
 def test_response_id(self):self.check(lambda x:x[6]["result"]["turn"].update(id=None),"TURN_RESPONSE","RESPONSE_TURN_ID")
 def test_response_error(self):self.check(lambda x:x[6]["result"]["turn"].update(error={"message":"private"}),"TURN_RESPONSE","RESPONSE_ERROR")
 def test_response_items(self):self.check(lambda x:x[6]["result"]["turn"].update(items=[msg()]),"TURN_RESPONSE","RESPONSE_ITEMS")
 def test_response_view(self):self.check(lambda x:x[6]["result"]["turn"].pop("itemsView"),"TURN_RESPONSE","RESPONSE_ITEMS_VIEW")
 def test_event_thread(self):self.check(lambda x:x[7]["params"].update(threadId="unverified"),"TURN_STARTED","THREAD_ID")
 def test_event_shape(self):self.check(lambda x:x[7]["params"].update(turn=[]),"TURN_STARTED","EVENT_TURN_SHAPE")
 def test_event_id(self):self.check(lambda x:x[7]["params"]["turn"].update(id="different"),"TURN_STARTED","EVENT_TURN_ID")
 def test_event_status(self):self.check(lambda x:x[7]["params"]["turn"].update(status="failed"),"TURN_STARTED","EVENT_STATUS")
 def test_event_error(self):self.check(lambda x:x[7]["params"]["turn"].update(error={"message":"private"}),"TURN_STARTED","EVENT_ERROR")
 def test_event_root(self):self.check(lambda x:x[7]["params"]["turn"].update(rootTurnId="different"),"TURN_STARTED","EVENT_ROOT")
 def test_event_items(self):self.check(lambda x:x[7]["params"]["turn"].update(items=[msg()]),"TURN_STARTED","EVENT_ITEMS")
 def test_event_view(self):self.check(lambda x:x[7]["params"]["turn"].pop("itemsView"),"TURN_STARTED","EVENT_ITEMS_VIEW")
 def test_item_before_started(self):self.check(lambda x:x.insert(7,x.pop(8)),"TURN_STARTED","ITEM_BEFORE_STARTED")
 def test_server_request(self):self.check(lambda x:x.insert(6,{"id":99,"method":"item/commandExecution/requestApproval","params":{"private":"not retained"}}),"TURN_RESPONSE","SERVER_REQUEST")
 def test_finite_receipt(self):
  r={"kind":"ELYSION_PROVIDER_TEXT_RECEIPT_V1","request_id":RID,"prompt_sha":_digest(PROMPT.encode()),"provider":"codex_app_server","state":"HOLD_UNKNOWN_SEND","reason":"APP_SERVER_TURN_UNVERIFIED","start_diagnostic":{"phase":"TURN_STARTED","field":"EVENT_ROOT"}}
  self.assertEqual(core._provider_diagnostic(r,RID,r["prompt_sha"])["start_diagnostic"],r["start_diagnostic"])
  r["start_diagnostic"]["field"]="arbitrary secret";self.assertNotIn("start_diagnostic",core._provider_diagnostic(r,RID,r["prompt_sha"]))
class ActualPipeOrder(unittest.TestCase):
 def run_pipe(self,mutate):
  with tempfile.TemporaryDirectory() as d:
   work=Path(d).resolve();events=init()
   for entry in events:
    data=entry.get("result",entry.get("params",{}))
    if "cwd" in data:data["cwd"]=str(work)
    if "thread" in data:data["thread"]["cwd"]=str(work)
   mutate(events)
   packets=[events[:1],[],events[1:2],[catalog_fixture()],events[2:5],events[5:6],events[6:12],events[12:]]
   code="import json,sys\npackets="+repr(packets)+"\nfor packet in packets:\n line=sys.stdin.readline()\n if not line:sys.exit(2)\n json.loads(line)\n for item in packet:print(json.dumps(item),flush=True)\nif sys.stdin.read():sys.exit(3)\n"
   cfg=type("Fixture",(),{"timeout_seconds":5,"max_output_bytes":524288,"model":None})()
   with patch.object(a,"command",return_value=[sys.executable,"-I","-B","-c",code]):
    return a.run_provider(cfg,Path(sys.executable),work,PROMPT,RID)
 def test_pipe_started_before_response(self):
  r=self.run_pipe(lambda e:e.insert(6,e.pop(7)))
  self.assertEqual(r.state,providers.VERIFIED_OUTPUT);self.assertEqual(r.text,OUT)
 def test_pipe_response_before_started(self):
  r=self.run_pipe(lambda e:None)
  self.assertEqual(r.state,providers.VERIFIED_OUTPUT);self.assertEqual(r.text,OUT)
 def test_pipe_rpc_failure_no_raw(self):
  r=self.run_pipe(lambda e:e.__setitem__(6,{"id":5,"error":{"message":"sensitivefixture","code":-32602}}))
  self.assertEqual(r.state,providers.HOLD_UNKNOWN_SEND);self.assertIsNone(r.text)
  self.assertEqual(r.receipt["start_diagnostic"],{"phase":"TURN_RESPONSE","field":"RPC_ERROR"})
  self.assertNotIn("sensitivefixture",json.dumps(r.receipt))
if __name__=="__main__":unittest.main()
