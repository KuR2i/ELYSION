"""Credential-free direct SIWC fixtures. No actual HTTP, auth or model."""
import copy,dataclasses,hashlib,json,pathlib,time,unittest
from contextlib import contextmanager
from unittest.mock import patch
from elysion_dev import siwc_responses as s
from elysion_dev.providers import _digest,VERIFIED_OUTPUT,HOLD_LOCAL_CONFIG,HOLD_UNKNOWN_SEND
TOKEN="synthetic-test-only-bearer-never-real"
MODEL="gpt-6.2-sol"
PROMPT="Synthetic stock check: 3 + 4"
TEXT="The total is 7."
RID="test-local-claim-01"
BINDING="a"*64

def session(now=None):
 n=int(time.time()) if now is None else now
 return s.SessionView(TOKEN,BINDING,n+600,True,1)

def admission(now=None):
 n=int(time.time()) if now is None else now
 return s.Admission(BINDING,MODEL,_digest(PROMPT.encode()),n,n+240,True,True,True,True,90,10,True)

def catalog():
 return {"models":[{"slug":MODEL,"visibility":"list","display_name":"fixture","input_modalities":["text"],
                    "model_specialty":None,"supported_reasoning_levels":[{"effort":"low"}]}]}

def msg(status="completed",text=TEXT):
 return {"type":"message","id":"fixture-item","role":"assistant","status":status,
         "content":[] if status=="in_progress" else [{"type":"output_text","text":text,"annotations":[],"logprobs":[]}]}

def response(status="in_progress",output=None):
 return {"id":"fixture-response","model":MODEL,"status":status,"output":output or [],"error":None,
         "incomplete_details":None,"store":False,"tools":[],"tool_choice":"none","service_tier":"default",
         "reasoning":{"effort":"low"},"max_output_tokens":2048,"usage":None if status!="completed" else
         {"input_tokens":11,"output_tokens":5,"total_tokens":16}}

def events():
 return [
  {"type":"response.created","response":response()},
  {"type":"response.in_progress","response":response()},
  {"type":"response.output_item.added","output_index":0,"item":msg("in_progress")},
  {"type":"response.content_part.added","output_index":0,"item_id":"fixture-item","content_index":0,"part":{"type":"output_text","text":"","annotations":[]}},
  {"type":"response.output_text.delta","output_index":0,"item_id":"fixture-item","content_index":0,"delta":TEXT[:5]},
  {"type":"response.output_text.delta","output_index":0,"item_id":"fixture-item","content_index":0,"delta":TEXT[5:]},
  {"type":"response.output_text.done","output_index":0,"item_id":"fixture-item","content_index":0,"text":TEXT},
  {"type":"response.content_part.done","output_index":0,"item_id":"fixture-item","content_index":0,"part":{"type":"output_text","text":TEXT,"annotations":[]}},
  {"type":"response.output_item.done","output_index":0,"item":msg()},
  {"type":"response.completed","response":response("completed",[msg()])}
 ]

def sse(e=None,crlf=False,renumber=True):
 if e is None:e=events()
 n="\r\n" if crlf else "\n";out=""
 for i,x in enumerate(e):
  y=dict(x)
  if renumber:y["sequence_number"]=i
  out+="event: "+y["type"]+n+"data: "+json.dumps(y,separators=(",",":"))+n+n
 return out.encode()

def reply(status=200,ctype="application/json",body=None):
 return s.HttpReply(status,ctype,json.dumps(catalog()).encode() if body is None else body,"b"*64)

class MockTransport:
 def __init__(self,c=None,p=None):self.c=c or reply();self.p=p or reply(200,"text/event-stream",sse());self.calls=[]
 def request(self,method,path,token,body,deadline):
  self.calls.append((method,path,token,body,deadline))
  assert time.monotonic()<deadline
  if method=="GET":assert path=="/v1/models" and body is None;v=self.c
  else:assert method=="POST" and path=="/v1/responses";v=self.p
  if isinstance(v,Exception):raise v
  return v

@contextmanager
def permit(ss,a,rid,deadline):
 yield s.SendPermit(ss.account_binding,a.model,a.prompt_sha,rid,ss.generation,a.expires_at)

@contextmanager
def catalog_guard(ss,a,rid,deadline):
 yield

class Direct(unittest.TestCase):
 def runit(self,t=None,ss=None,a=None,model=MODEL,prompt=PROMPT,rid=RID,guard=permit,read_guard=catalog_guard):
  return s.run_text(ss or session(),a or admission(),model,prompt,rid,transport=t,pre_catalog=read_guard,pre_send=guard,timeout_seconds=10)
 def assert_hold(self,r,state):
  self.assertEqual(r.state,state);self.assertIsNone(r.text)
  self.assertNotIn(TOKEN,json.dumps(r.receipt))
 def test_success_and_exact_wire(self):
  t=MockTransport();r=self.runit(t)
  self.assertEqual(r.state,VERIFIED_OUTPUT);self.assertEqual(r.text,TEXT)
  self.assertEqual([x[:2] for x in t.calls],[("GET","/v1/models"),("POST","/v1/responses")])
  self.assertEqual([x[2] for x in t.calls],[TOKEN,TOKEN]);self.assertEqual(t.calls[0][-1],t.calls[1][-1])
  self.assertEqual(json.loads(t.calls[1][3]),{"model":MODEL,"input":[{"role":"user","content":PROMPT}],"store":False,"stream":True,"tools":[],"tool_choice":"none","reasoning":{"effort":"low"}})
  self.assertEqual(r.receipt["siwc_diagnostic"]["usage"],{"input_tokens":11,"output_tokens":5,"total_tokens":16})
  self.assertNotIn(TOKEN,json.dumps(r.receipt));self.assertNotIn("fixture-response",json.dumps(r.receipt));self.assertNotIn("fixture-item",json.dumps(r.receipt))
  self.assertEqual(r.receipt["prompt_sha"],_digest(PROMPT.encode()))
  self.assertEqual(r.receipt["output_sha"],_digest(TEXT.encode()))
 def test_off_default(self):self.assert_hold(self.runit(),HOLD_LOCAL_CONFIG)
 def test_session_repr_no_token(self):self.assertNotIn(TOKEN,repr(session()))
 def test_admission_failures_before_network(self):
  for k,v in (("account_binding","b"*64),("model","another"),("prompt_sha","b"*64),
              ("owner_attested",False),("included_only",False),("credit_use_off",False),
              ("auto_purchase_off",False),("app_weekly_cap_percent",100),("reserve_percent",9),
              ("reserve_verified",False),("expires_at",0),("issued_at",0)):
   with self.subTest(k=k):
    t=MockTransport();r=self.runit(t,a=dataclasses.replace(admission(),**{k:v}));self.assert_hold(r,HOLD_LOCAL_CONFIG);self.assertEqual(t.calls,[])
 def test_session_failures(self):
  for k,v in (("access_token","bad\nheader"),("expires_at",0),("direct_scope_granted",False),("generation",0),("account_binding","not-a-hash")):
   with self.subTest(k=k):
    t=MockTransport();r=self.runit(t,ss=dataclasses.replace(session(),**{k:v}));self.assert_hold(r,HOLD_LOCAL_CONFIG);self.assertEqual(t.calls,[])
 def test_invalid_request_id_no_raw(self):
  t=MockTransport();r=self.runit(t,rid="raw secret!");self.assert_hold(r,HOLD_LOCAL_CONFIG);self.assertNotIn("raw secret!",json.dumps(r.receipt));self.assertEqual(t.calls,[])
 def test_exact_prompt_no_replacement(self):
  t=MockTransport();r=self.runit(t,prompt="different");self.assert_hold(r,HOLD_LOCAL_CONFIG);self.assertEqual(t.calls,[])
 def test_catalog_missing_hidden_duplicate_specialty_nontext_low(self):
  cases=[]
  for change in (lambda x:x["models"].clear(),lambda x:x["models"][0].update(visibility="hidden"),
                 lambda x:x["models"].append(copy.deepcopy(x["models"][0])),
                 lambda x:x["models"][0].update(model_specialty="cyber"),
                 lambda x:x["models"][0].update(input_modalities=["image"]),
                 lambda x:x["models"][0].update(supported_reasoning_levels=[{"effort":"high"}]),
                 lambda x:x["models"][0].update(slug="different"),lambda x:x.update(has_more=True),lambda x:x.update(next_cursor="hidden-page")):
   x=catalog();change(x);cases.append(x)
  for x in cases:
   t=MockTransport(c=reply(body=json.dumps(x).encode()));self.assert_hold(self.runit(t),HOLD_LOCAL_CONFIG);self.assertEqual(len(t.calls),1)
 def test_catalog_bad_json(self):
  t=MockTransport(c=reply(body=b'{"models":[],"models":[1]}'));self.assert_hold(self.runit(t),HOLD_LOCAL_CONFIG);self.assertEqual(len(t.calls),1)
 def test_catalog_error_finite(self):
  b=b'{"detail":"private text"}';t=MockTransport(c=reply(403,body=b));r=self.runit(t)
  self.assert_hold(r,HOLD_LOCAL_CONFIG);self.assertEqual(r.receipt["siwc_diagnostic"]["error_shape"],"DETAIL");self.assertEqual(len(t.calls),1);self.assertNotIn("private text",json.dumps(r.receipt))
 def test_post_429_no_retry(self):
  b=b'{"error":{"code":"subscription_sharing_usage_limit_exceeded","message":"private"}}';t=MockTransport(p=reply(429,body=b));r=self.runit(t)
  self.assert_hold(r,HOLD_UNKNOWN_SEND);self.assertEqual(r.receipt["siwc_diagnostic"]["error_code"],"subscription_sharing_usage_limit_exceeded");self.assertEqual(len(t.calls),2);self.assertNotIn("private",json.dumps(r.receipt))
 def test_other_http_and_redirect_no_retry(self):
  for status in (301,302,401,403,500,503):
   t=MockTransport(p=reply(status,body=b'{"error":{"code":"arbitrary private identifier"}}'));r=self.runit(t)
   self.assert_hold(r,HOLD_UNKNOWN_SEND);self.assertEqual(len(t.calls),2);self.assertEqual(r.receipt["siwc_diagnostic"]["error_code"],"OTHER")
 def test_transport_exception_after_send_no_retry(self):
  t=MockTransport(p=RuntimeError("secret arbitrary transport"));r=self.runit(t);self.assert_hold(r,HOLD_UNKNOWN_SEND);self.assertEqual(len(t.calls),2);self.assertNotIn("secret arbitrary transport",json.dumps(r.receipt))
 def test_bad_content_type(self):
  t=MockTransport(p=reply(200,"text/html",sse()));self.assert_hold(self.runit(t),HOLD_UNKNOWN_SEND)
 def test_crlf_stream(self):
  t=MockTransport(p=reply(200,"text/event-stream; charset=utf-8",sse(crlf=True)));self.assertEqual(self.runit(t).state,VERIFIED_OUTPUT)
 def test_unknown_tool_and_wrong_model(self):
  for change in (
   lambda e:e.insert(5,{"type":"response.output_item.added","output_index":1,"item":{"type":"function_call","id":"new"}}),
   lambda e:e.insert(5,{"type":"response.web_search_call.in_progress"}),
   lambda e:e.insert(5,{"type":"unknown.private.value"}),
   lambda e:e[0]["response"].update(model="other"),
   lambda e:e[1]["response"].update(output=[{"type":"function_call"}]),
   lambda e:e[-1]["response"].update(model="other"),
   lambda e:e[-1]["response"].update(tools=[{"type":"web_search"}]),
   lambda e:e[-1]["response"].update(tool_choice="required"),
   lambda e:e[-1]["response"].update(service_tier="priority"),
   lambda e:e[-1]["response"].update(reasoning={"effort":"ultra"}),
   lambda e:e[-1]["response"]["output"].append({"type":"function_call","id":"x"})):
   x=events();change(x);t=MockTransport(p=reply(200,"text/event-stream",sse(x)));r=self.runit(t);self.assert_hold(r,HOLD_UNKNOWN_SEND);self.assertEqual(len(t.calls),2)
 def test_incomplete_stream_and_error(self):
  for kind in ("response.failed","response.incomplete","error"):
   x=events()[:-1]+[{"type":kind,"error":{"code":"subscription_sharing_usage_unavailable","message":"secret error"}}]
   t=MockTransport(p=reply(200,"text/event-stream",sse(x)));r=self.runit(t);self.assert_hold(r,HOLD_UNKNOWN_SEND);self.assertEqual(r.receipt["siwc_diagnostic"]["error_code"],"subscription_sharing_usage_unavailable");self.assertNotIn("secret error",json.dumps(r.receipt))
 def test_missing_duplicate_extra_mismatch(self):
  changes=(lambda e:e.pop(),lambda e:e.pop(4),lambda e:e.append(copy.deepcopy(e[-1])),
           lambda e:e.insert(5,copy.deepcopy(e[5])),
           lambda e:e[6].update(text="different"),lambda e:e[-1]["response"].update(output=[msg(text="wrong")]),
           lambda e:e[4].update(item_id="wrong"))
  for change in changes:
   x=events();change(x);r=self.runit(MockTransport(p=reply(200,"text/event-stream",sse(x))));self.assert_hold(r,HOLD_UNKNOWN_SEND)
 def test_sequence_gap(self):
  x=events()
  for i,y in enumerate(x):y["sequence_number"]=i+int(i>4)
  self.assert_hold(self.runit(MockTransport(p=reply(200,"text/event-stream",sse(x,renumber=False)))),HOLD_UNKNOWN_SEND)
 def test_duplicate_json_keys_and_malformed(self):
  good=sse()
  for bad in (good.replace(b'"type":"response.created"',b'"type":"response.created","type":"response.created"',1),
              good[:-1],good+b'event: other\ndata: {}\n\n',b'\xff',good.replace(b'event: response.created',b'event: incorrect',1)):
   self.assert_hold(self.runit(MockTransport(p=reply(200,"text/event-stream",bad))),HOLD_UNKNOWN_SEND)
 def test_token_echo_never_output(self):
  x=events();x[4]["delta"]=TOKEN;x[5]["delta"]="";x[6]["text"]=TOKEN;x[7]["part"]["text"]=TOKEN;x[8]["item"]=msg(text=TOKEN);x[-1]["response"]=response("completed",[msg(text=TOKEN)])
  self.assert_hold(self.runit(MockTransport(p=reply(200,"text/event-stream",sse(x)))),HOLD_UNKNOWN_SEND)
 def test_reasoning_not_retained(self):
  x=events()
  for e in x:
   if "output_index" in e:e["output_index"]+=1
  rid="reasoning-fixture";r={"type":"reasoning","id":rid,"summary":[{"type":"summary_text","text":"private reasoning"}]}
  x[2:2]=[{"type":"response.output_item.added","output_index":0,"item":{"type":"reasoning","id":rid,"summary":[]}},
          {"type":"response.reasoning_summary_text.delta","output_index":0,"item_id":rid,"summary_index":0,"delta":"private reasoning"},
          {"type":"response.output_item.done","output_index":0,"item":r}]
  x[-1]["response"]["output"].insert(0,r)
  y=self.runit(MockTransport(p=reply(200,"text/event-stream",sse(x))))
  self.assertEqual(y.state,VERIFIED_OUTPUT);self.assertNotIn("private reasoning",json.dumps(y.receipt));self.assertEqual(y.text,TEXT)
 def test_missing_send_gate_no_network(self):
  t=MockTransport();r=self.runit(t,guard=None);self.assert_hold(r,HOLD_LOCAL_CONFIG);self.assertEqual(t.calls,[])
 def test_stop_or_generation_changed_after_catalog(self):
  for why in ("STOP","SIGNOUT","REFRESH"):
   @contextmanager
   def guard(ss,a,rid,deadline):
    raise s.Hold("SIWC_ADMISSION_REFUSED")
    yield
   t=MockTransport();r=self.runit(t,guard=guard);self.assert_hold(r,HOLD_LOCAL_CONFIG);self.assertEqual(len(t.calls),1)
   self.assertFalse(r.receipt["siwc_diagnostic"]["send_admitted"]);self.assertFalse(r.receipt["siwc_diagnostic"]["post_attempted"])
 def test_wrong_or_duplicate_permit_no_post(self):
  ss=session();a=admission()
  for v in (True,s.SendPermit(BINDING,MODEL,a.prompt_sha,RID,2,a.expires_at),s.SendPermit(BINDING,MODEL,a.prompt_sha,"wrong-id",1,a.expires_at)):
   @contextmanager
   def guard(*_):yield v
   t=MockTransport();r=self.runit(t,ss=ss,a=a,guard=guard);self.assert_hold(r,HOLD_UNKNOWN_SEND);self.assertEqual(len(t.calls),1)
  p=s.SendPermit(BINDING,MODEL,a.prompt_sha,RID,1,a.expires_at);p.consume(ss,a,RID)
  @contextmanager
  def duplicate(*_):yield p
  t=MockTransport();r=self.runit(t,ss=ss,a=a,guard=duplicate);self.assert_hold(r,HOLD_UNKNOWN_SEND);self.assertEqual(len(t.calls),1)
 def test_guard_held_through_post_and_settlement(self):
  active=False
  @contextmanager
  def guard(ss,a,rid,deadline):
   nonlocal active
   active=True
   try:yield s.SendPermit(ss.account_binding,a.model,a.prompt_sha,rid,ss.generation,a.expires_at)
   finally:active=False
  class T(MockTransport):
   def request(self,method,*args):
    if method=="POST":assert active
    return super().request(method,*args)
  t=T();r=self.runit(t,guard=guard);self.assertEqual(r.state,VERIFIED_OUTPUT);self.assertFalse(active)
 def test_optional_metadata_and_authority_fields(self):
  e=events()
  for x in (e[0]["response"],e[1]["response"],e[-1]["response"]):
   for key in ("tools","tool_choice","store","reasoning","service_tier","max_output_tokens","usage"):x.pop(key,None)
  r=self.runit(MockTransport(p=reply(200,"text/event-stream",sse(e))))
  self.assertEqual(r.state,VERIFIED_OUTPUT);self.assertIsNone(r.receipt["siwc_diagnostic"]["usage"])
  for change in (lambda e:e[-1]["response"].update(unexpected_tool={"name":"x"}),
                 lambda e:e[2]["item"].update(tool_calls=[]),
                 lambda e:e[3]["part"].update(tool_calls=[]),
                 lambda e:e[4].update(tool_calls=[]),
                 lambda e:e[-1]["response"]["output"][0].update(tool_calls=[]),
                 lambda e:e[-1]["response"].update(store=True)):
   e=events();change(e);self.assert_hold(self.runit(MockTransport(p=reply(200,"text/event-stream",sse(e)))),HOLD_UNKNOWN_SEND)
 def test_completed_only_and_optional_delta_metadata(self):
  for e in ([events()[-1]],[events()[0],events()[4],events()[-1]]):
   r=self.runit(MockTransport(p=reply(200,"text/event-stream",sse(e))))
   self.assertEqual(r.state,VERIFIED_OUTPUT);self.assertEqual(r.text,TEXT)
 def test_optional_invalid_usage_not_invented(self):
  e=events();e[-1]["response"]["usage"]={"input_tokens":1,"output_tokens":1,"total_tokens":9}
  r=self.runit(MockTransport(p=reply(200,"text/event-stream",sse(e))))
  self.assertEqual(r.state,VERIFIED_OUTPUT);self.assertIsNone(r.receipt["siwc_diagnostic"]["usage"])
 def test_pre_catalog_refusal_no_get(self):
  @contextmanager
  def denied(*_):
   raise s.Hold("SIWC_ADMISSION_REFUSED")
   yield
  for guard in (None,denied):
   t=MockTransport();r=self.runit(t,read_guard=guard);self.assert_hold(r,HOLD_LOCAL_CONFIG);self.assertEqual(t.calls,[])
 def test_flat_low_reasoning_and_first_sequence_one(self):
  e=events();e[-1]["response"].pop("reasoning");e[-1]["response"]["reasoning_effort"]="low"
  for i,x in enumerate(e):x["sequence_number"]=i+1
  self.assertEqual(self.runit(MockTransport(p=reply(200,"text/event-stream",sse(e,renumber=False)))).state,VERIFIED_OUTPUT)
 def test_worker_missing_pin_and_termination_unknown(self):
  with patch.object(s.subprocess,"Popen") as launch:
   with self.assertRaises(s.Hold):s.FixedHTTPS().request("GET","/v1/models",TOKEN,None,time.monotonic()+5)
   launch.assert_not_called()
  class P:
   def communicate(self,*args,**kwargs):raise TimeoutError("private")
   def poll(self):return None
   def kill(self):raise OSError("private")
  with pathlib.Path(s.sys.executable).resolve().open("rb") as f:pin=hashlib.file_digest(f,"sha256").hexdigest()
  f=s.FixedHTTPS(python_sha=pin)
  with patch.object(s.subprocess,"Popen",return_value=P()):
   with self.assertRaises(s.Hold) as e:f.request("GET","/v1/models",TOKEN,None,time.monotonic()+5)
  self.assertEqual(str(e.exception),"SIWC_PROCESS_UNKNOWN");self.assertIs(f.last_closed,False)
 def test_worker_never_uses_proxy_or_api_key_env(self):
  class P:
   returncode=0
   def communicate(self,raw,timeout):
    q=json.loads(raw);assert q["token"]==TOKEN
    return json.dumps({"status":200,"content_type":"application/json","body":"e30=","request_id_sha":None}).encode(),None
   def poll(self):return 0
  with pathlib.Path(s.sys.executable).resolve().open("rb") as f:pin=hashlib.file_digest(f,"sha256").hexdigest()
  with patch.object(s.subprocess,"Popen",return_value=P()) as launch:
   with patch.dict(s.os.environ,{"HTTPS_PROXY":"http://untrusted","OPENAI_API_KEY":"secret","SSL_CERT_FILE":"bad","ACCESS_TOKEN":"secret"}):
    out=s.FixedHTTPS(python_sha=pin).request("GET","/v1/models",TOKEN,None,time.monotonic()+5)
  args,kw=launch.call_args;self.assertNotIn(TOKEN," ".join(args[0]));self.assertIn("-S",args[0]);self.assertTrue(all(k not in kw["env"] for k in ("HTTPS_PROXY","OPENAI_API_KEY","SSL_CERT_FILE","ACCESS_TOKEN")));self.assertEqual(out.body,b"{}")

if __name__=="__main__":unittest.main()
