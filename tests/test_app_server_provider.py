"""Credential-free deterministic official v0.179 protocol fixtures. No live CLI."""
import copy,time,unittest
from elysion_dev import app_server_provider as a
from elysion_dev import core
from elysion_dev.providers import _digest
from collections import deque
CWD="/fixture";PROMPT="fixture task";RID="0123456789abcdef";OUT="verified fixture output"
def answer(i,x):return {"id":i,"result":x}
def note(m,p):return {"method":m,"params":p}
def limits():
 now=int(time.time())
 return {"ordinaryUsageAllowed":True,"accountId":"synthetic-id","rateLimitsByLimitId":{"codex":{"limitId":"codex","planType":"plus","rateLimitReachedType":None,"credits":{"hasCredits":False,"unlimited":False,"balance":"0"},"primary":{"windowDurationMins":300,"usedPercent":12,"resetsAt":now+60},"secondary":{"windowDurationMins":10080,"usedPercent":20,"resetsAt":now+600}}}}
def thread():return {"id":"thread","ephemeral":True,"cliVersion":"0.179.0","parentThreadId":None,"forkedFromId":None,"status":{"type":"idle"},"turns":[],"cwd":CWD}
def msg():return {"type":"agentMessage","id":"item","text":OUT,"phase":"final_answer"}
def turn(status="inProgress",**kw):return {"id":"turn","status":status,"error":None,"rootTurnId":"turn","items":[],"itemsView":"notLoaded",**kw}
def catalog_fixture():return {"id":7,"result":{"data":[{"model":"gpt-5.5","isDefault":True,"hidden":False,"modelSpecialty":None,"inputModalities":["text"]}],"nextCursor":None}}
def init():
 return [answer(1,{}),answer(2,limits()),note("remoteControl/status/changed",{"status":"disabled","environmentId":None}),answer(3,{"thread":thread(),"isolatedDynamicTools":True,"cwd":CWD,"modelProvider":"openai","model":"gpt-5.5","approvalPolicy":"never","sandbox":{"type":"readOnly","networkAccess":False},"instructionSources":[],"reasoningEffort":"low"}),note("thread/started",{"thread":thread()}),answer(4,limits()),answer(5,{"turn":turn()}),note("turn/started",{"threadId":"thread","turn":turn()}),note("item/started",{"threadId":"thread","turnId":"turn","item":msg()}),note("item/agentMessage/delta",{"threadId":"thread","turnId":"turn","itemId":"item","delta":OUT}),note("item/completed",{"threadId":"thread","turnId":"turn","item":msg()}),note("turn/completed",{"threadId":"thread","turn":turn("completed",itemsView="summary",items=[msg()])}),answer(6,{"status":"unsubscribed"})]
class Fake:
 def __init__(self,x,tail=(),fail_close=False):self.q=deque(x);self.calls=[];self.tail=tail;self.fail_close=fail_close
 def send(self,x):
  self.calls.append(x)
  if x["method"]=="model/list":self.q.appendleft(catalog_fixture())
 def recv(self):
  if not self.q:raise a.Hold("APP_SERVER_PROTOCOL_REFUSED")
  return self.q.popleft()
 def finish(self):
  if self.fail_close:raise a.Hold("APP_SERVER_PROCESS_UNKNOWN")
  return list(self.q)+list(self.tail)
class Typed(unittest.TestCase):
 def fixture(self,mutation=None,tail=(),failure=False):
  x=init()
  if mutation:mutation(x)
  w=Fake(x,tail,failure);return w,a.Protocol(w,CWD,PROMPT,RID)
 def reject(self,mutation,sent,tail=(),failure=False):
  w,p=self.fixture(mutation,tail,failure)
  with self.assertRaises(a.Hold):p.run()
  self.assertEqual(p.sent,sent);self.assertEqual(sum(c["method"]=="turn/start" for c in w.calls),int(sent))
 def test_success(self):
  w,p=self.fixture()
  self.assertEqual(p.run(),OUT);self.assertTrue(p.isolated and p.same_account and p.closed)
  self.assertEqual([x["method"] for x in w.calls],["initialize","initialized","account/rateLimits/read","model/list","thread/start","account/rateLimits/read","turn/start","thread/unsubscribe"])
  t=w.calls[4]["params"];self.assertEqual(t["dynamicTools"],[]);self.assertEqual(t["environments"],[]);self.assertTrue(t["isolatedDynamicTools"]);self.assertFalse(t["allowProviderModelFallback"])
  self.assertEqual(w.calls[6]["params"]["serviceTierForTurn"],"default");self.assertEqual(w.calls[6]["params"]["effort"],"low")
  self.assertEqual(w.calls[6]["params"]["input"],[{"type":"text","text":PROMPT,"textElements":[]}])
 def test_response_before_notify_order(self):
  w,p=self.fixture(lambda x:x.insert(6,x.pop(7)))
  self.assertEqual(p.run(),OUT)
 def test_explicit_low_startup_config(self):
  c=a.command("/fixture/codex");self.assertEqual(c.count('model_reasoning_effort="low"'),1);self.assertEqual(c[c.index('model_reasoning_effort="low"')-1],"-c")
 def test_nonlow_effort_refused_before_turn(self):
  for bad in (None,"ultra","medium","high","max","unknown",1):
   with self.subTest(effort=bad):
    w,p=self.fixture(lambda x:x[3]["result"].update(reasoningEffort=bad))
    with self.assertRaises(a.Hold):p.run()
    self.assertFalse(p.sent);self.assertEqual(p.failure,"MODEL_REASONING_EFFORT");self.assertFalse(any(x["method"]=="turn/start" for x in w.calls))
 def test_missing_effort_refused_before_turn(self):self.reject(lambda x:x[3]["result"].pop("reasoningEffort"),False)
 def test_missing_isolation(self):self.reject(lambda x:x[3]["result"].update(isolatedDynamicTools=False),False)
 def test_private_instruction_sources(self):self.reject(lambda x:x[3]["result"].update(instructionSources=["fixture"]),False)
 def test_wrong_version(self):self.reject(lambda x:x[3]["result"]["thread"].update(cliVersion="0.0.1"),False)
 def test_wrong_sandbox(self):self.reject(lambda x:x[3]["result"].update(sandbox={"type":"readOnly","networkAccess":True}),False)
 def test_unknown_start(self):self.reject(lambda x:x.insert(2,note("unexpected",{})),False)
 def test_missing_remote_control(self):self.reject(lambda x:x.pop(2),False)
 def test_remote_control(self):self.reject(lambda x:x[2]["params"].update(status="connected"),False)
 def test_low_limit(self):self.reject(lambda x:x[5]["result"]["rateLimitsByLimitId"]["codex"]["primary"].update(usedPercent=90),False)
 def test_paid(self):self.reject(lambda x:x[1]["result"]["rateLimitsByLimitId"]["codex"]["credits"].update(hasCredits=True),False)
 def test_identity_change(self):self.reject(lambda x:x[5]["result"].update(accountId="different"),False)
 def test_server_request(self):self.reject(lambda x:x.insert(8,{"method":"item/commandExecution/requestApproval","id":42,"params":{}}),True)
 def test_tool_item(self):self.reject(lambda x:x[8]["params"]["item"].update(type="commandExecution"),True)
 def test_error(self):self.reject(lambda x:x.insert(8,note("error",{"fatal":True})),True)
 def test_drop_warning(self):self.reject(lambda x:x.insert(8,note("warning",{})),True)
 def test_wrong_turn(self):self.reject(lambda x:x[9]["params"].update(turnId="other"),True)
 def test_wrong_thread(self):self.reject(lambda x:x[10]["params"].update(threadId="other"),True)
 def test_delta_mismatch(self):self.reject(lambda x:x[9]["params"].update(delta="different"),True)
 def test_missing_final(self):self.reject(lambda x:x.pop(10),True)
 def test_cancelled(self):self.reject(lambda x:x[11]["params"]["turn"].update(status="interrupted"),True)
 def test_summary_changed(self):self.reject(lambda x:x[11]["params"]["turn"]["items"][0].update(text="different"),True)
 def test_summary_extra(self):self.reject(lambda x:x[11]["params"]["turn"]["items"].append(msg()),True)
 def test_async_delivery(self):self.reject(lambda x:x[10]["params"]["item"].update(delivery={"type":"async"}),True)
 def test_embedded_tool_response(self):self.reject(lambda x:x[6]["result"]["turn"].update(items=[{"type":"commandExecution"}]),True)
 def test_embedded_unknown_started(self):self.reject(lambda x:x[7]["params"]["turn"].update(items=[{"type":"unknown"}]),True)
 def test_wrong_start_items_view(self):self.reject(lambda x:x[6]["result"]["turn"].update(itemsView="full"),True)
 def test_duplicate_turn(self):self.reject(lambda x:x.insert(8,copy.deepcopy(x[7])),True)
 def test_postterminal_event(self):self.reject(None,True,[note("turn/started",{"threadId":"thread","turn":turn()})])
 def test_shutdown_unknown(self):self.reject(None,True,failure=True)
 def test_duplicate_rpc(self):self.reject(lambda x:x.insert(3,answer(2,limits())),False)
 def test_fixed_receipt_only(self):
  diag={k:True for k in ("turn_sent","isolation_confirmed","same_account","included_plus","thread_started","turn_started","turn_completed","process_closed","remote_control_disabled","model_catalog_matched")}
  r={"kind":"ELYSION_PROVIDER_TEXT_RECEIPT_V1","request_id":RID,"prompt_sha":_digest(PROMPT.encode()),"provider":"codex_app_server","state":"VERIFIED_OUTPUT","reason":"APP_SERVER_TEXT_TURN_COMPLETED","protocol_diagnostic":diag}
  self.assertEqual(core._provider_diagnostic(r,RID,r["prompt_sha"])["protocol_diagnostic"],diag)
  r["protocol_diagnostic"]["unsafe"]="arbitrary"
  self.assertNotIn("protocol_diagnostic",core._provider_diagnostic(r,RID,r["prompt_sha"]))
if __name__=="__main__":unittest.main()
