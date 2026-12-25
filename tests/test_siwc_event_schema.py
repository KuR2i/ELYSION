"""Full known text/reasoning SSE envelope compatibility; mock only."""
import json,unittest,copy
from test_siwc_responses import Direct,events,sse,reply,MockTransport,TEXT,TOKEN,MODEL,msg
from elysion_dev.providers import VERIFIED_OUTPUT,HOLD_UNKNOWN_SEND
class EventSchema(unittest.TestCase):
 def run_events(self,e):
  r=Direct().runit(MockTransport(p=reply(200,"",sse(e))));return r
 def test_full_known_events_with_inert_metadata(self):
  e=events()
  for x in e:
   x.update(obfuscation="padding",epoch=123,trace="synthetic",event_id="fixture-event",model=MODEL)
   if "response" in x:x["response_id"]=x["response"]["id"]
  r=self.run_events(e);self.assertEqual(r.state,VERIFIED_OUTPUT);self.assertEqual(r.text,TEXT)
  self.assertNotIn("fixture-event",json.dumps(r.receipt));self.assertNotIn("padding",json.dumps(r.receipt))
 def test_reasoning_all_known_delta_events(self):
  e=events()
  for x in e:
   if "output_index" in x:x["output_index"]+=1
  rid="reason";item={"type":"reasoning","id":rid,"summary":[]}
  e[2:2]=[{"type":"response.output_item.added","output_index":0,"item":item},
   {"type":"response.reasoning_summary_part.added","output_index":0,"item_id":rid,"summary_index":0,"part":{"type":"summary_text","text":""}},
   {"type":"response.reasoning_summary_text.delta","output_index":0,"item_id":rid,"summary_index":0,"delta":"x"},
   {"type":"response.reasoning_summary_text.done","output_index":0,"item_id":rid,"summary_index":0,"text":"x"},
   {"type":"response.reasoning_summary_part.done","output_index":0,"item_id":rid,"summary_index":0,"part":{"type":"summary_text","text":"x"}},
   {"type":"response.reasoning_text.delta","output_index":0,"item_id":rid,"content_index":0,"delta":"x"},
   {"type":"response.reasoning_text.done","output_index":0,"item_id":rid,"content_index":0,"text":"x"},
   {"type":"response.output_item.done","output_index":0,"item":item}]
  e[-1]["response"]["output"].insert(0,item)
  for x in e:x["obfuscation"]="padding"
  self.assertEqual(self.run_events(e).state,VERIFIED_OUTPUT)
 def test_unsafe_extras_and_identity_drift(self):
  for k,v in (("tool_calls",None),("command","x"),("output",[]),("metadata",{"action":"x"}),("trace",{"unsafe":"x"}),("model","other"),("response_id","other"),("id","other"),("obfuscation",{}),("event_id",{})):
   e=events();e[0][k]=v;r=self.run_events(e);self.assertEqual(r.state,HOLD_UNKNOWN_SEND);self.assertIn(r.receipt["siwc_diagnostic"]["stream_failure"]["detail"],("ENVELOPE_UNSAFE_EXTRA","ENVELOPE_META_TYPE","ENVELOPE_ID_MISMATCH"))
 def test_missing_response_and_wrong_id_finite(self):
  for change,detail in ((lambda e:e[0].pop("response"),"ENVELOPE_MISSING"),(lambda e:e[0].update(response=None),"RESPONSE_OBJECT"),(lambda e:e[0]["response"].update(id=None),"RESPONSE_ID"),(lambda e:e[0].update(type="private-action"),"UNKNOWN_EVENT")):
   e=events();change(e);r=self.run_events(e);self.assertEqual(r.state,HOLD_UNKNOWN_SEND);self.assertEqual(r.receipt["siwc_diagnostic"]["stream_failure"]["detail"],detail);self.assertNotIn("private-action",json.dumps(r.receipt))
 def test_core_detail_finite_and_legacy(self):
  from elysion_dev import core
  e=events();e[0].pop("response");r=self.run_events(e);v=r.receipt
  def parse():return core._provider_diagnostic(v,v["request_id"],v["prompt_sha"])["siwc_diagnostic"]
  self.assertEqual(parse()["stream_failure"]["detail"],"ENVELOPE_MISSING")
  v["siwc_diagnostic"]["stream_failure"]["detail"]=TOKEN;self.assertNotIn("detail",parse()["stream_failure"])
  v["siwc_diagnostic"]["stream_failure"].pop("detail");self.assertIn("event",parse()["stream_failure"])
if __name__=="__main__":unittest.main()
