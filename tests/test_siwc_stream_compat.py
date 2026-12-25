"""Official wire compatibility and finite failure diagnostics; synthetic transport only."""
import json,unittest
from test_siwc_responses import Direct,events,sse,reply,MockTransport,TEXT,TOKEN
from elysion_dev.providers import VERIFIED_OUTPUT,HOLD_UNKNOWN_SEND
class WireCompat(unittest.TestCase):
 def run_body(self,body):
  t=MockTransport(p=reply(200,"text/event-stream",body));r=Direct().runit(t);self.assertEqual(len(t.calls),2);return r
 def test_default_padding_and_final_done(self):
  e=events();e[4]["obfuscation"]="padding";e[5]["obfuscation"]="other"
  r=self.run_body(sse(e)+b"data: [DONE]\n\n");self.assertEqual(r.state,VERIFIED_OUTPUT);self.assertEqual(r.text,TEXT);self.assertNotIn("padding",json.dumps(r.receipt))
 def test_done_without_terminal_and_extra_events(self):
  for body in (sse(events()[:-1])+b"data: [DONE]\n\n",sse()+b"data: [DONE]\n\n"+sse([events()[0]]),sse()+b"data: [DONE]\n\ndata: [DONE]\n\n"):
   r=self.run_body(body);self.assertEqual(r.state,HOLD_UNKNOWN_SEND);self.assertEqual(r.receipt["siwc_diagnostic"]["stream_failure"]["phase"],"DONE_SENTINEL")
 def test_optional_known_null_and_authority(self):
  e=events();e[-1]["response"].update(top_logprobs=0,image=None,input_transformations=[],moderation=None,prompt=None,prompt_cache_diagnostics=None,prompt_cache_options=None,tool_usage=None)
  self.assertEqual(self.run_body(sse(e)).state,VERIFIED_OUTPUT)
  # Unknown inert response metadata is now projected rather than treated as authority.
  x=events();x[-1]["response"]["unknown_field"]=None;self.assertEqual(self.run_body(sse(x)).state,VERIFIED_OUTPUT)
  for key,value in (("tool_usage",{"web_search":{"num_requests":1}}),("prompt",{"id":"secret"}),("input_transformations",[{"type":"reasoning"}]),("unknown_tool_field",None)):
   x=events();x[-1]["response"][key]=value;r=self.run_body(sse(x));self.assertEqual(r.state,HOLD_UNKNOWN_SEND);self.assertIn(r.receipt["siwc_diagnostic"]["stream_failure"]["phase"],("RESPONSE_AUTHORITY","RESPONSE_KEYS"))
 def test_padding_only_known_text_events(self):
  for kind,val in (("response.output_text.delta",{}),("response.output_text.delta","x"*4097),("private-user-event",TOKEN),("response.web_search_call.in_progress","text")):
   x=events();x[4]["type"]=kind;x[4]["obfuscation"]=val;r=self.run_body(sse(x));self.assertEqual(r.state,HOLD_UNKNOWN_SEND);self.assertNotIn(TOKEN,json.dumps(r.receipt));self.assertNotIn("private-user-event",json.dumps(r.receipt))
 def test_finite_phase(self):
  r=self.run_body(sse(events()[:-1]));self.assertEqual(r.receipt["siwc_diagnostic"]["stream_failure"]["phase"],"MISSING_COMPLETION")
  r=self.run_body(b"data: not-json\n\n");self.assertEqual(r.receipt["siwc_diagnostic"]["stream_failure"]["phase"],"SSE_JSON")
 def test_core_retains_only_finite_diagnostic_and_legacy(self):
  from elysion_dev import core
  r=self.run_body(sse(events()[:-1]));v=r.receipt
  def parse():return core._provider_diagnostic(v,v["request_id"],v["prompt_sha"])["siwc_diagnostic"]
  self.assertEqual(parse()["stream_failure"]["phase"],"MISSING_COMPLETION")
  v["siwc_diagnostic"]["stream_failure"]["event"]=TOKEN
  self.assertNotIn("stream_failure",parse())
  v["siwc_diagnostic"].pop("stream_failure")
  self.assertIn("post_attempted",parse())
if __name__=="__main__":unittest.main()
