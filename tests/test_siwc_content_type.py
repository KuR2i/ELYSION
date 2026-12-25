"""Synthetic response MIME and framing compatibility; no actual HTTP/auth."""
import json,unittest
from test_siwc_responses import Direct,events,sse,reply,MockTransport,TEXT,TOKEN
from elysion_dev.providers import VERIFIED_OUTPUT,HOLD_UNKNOWN_SEND
class ContentType(unittest.TestCase):
 def run_body(self,ctype,body):
  t=MockTransport(p=reply(200,ctype,body));r=Direct().runit(t);self.assertEqual(len(t.calls),2);return r
 def test_valid_sse_with_generic_labels(self):
  for c,m in (("Text/Event-Stream; Charset=UTF-8","SSE"),("application/json","JSON"),("","MISSING"),("application/octet-stream","BINARY"),("text/plain","TEXT")):
   r=self.run_body(c,sse());self.assertEqual(r.state,VERIFIED_OUTPUT);self.assertEqual(r.text,TEXT);self.assertEqual(r.receipt["siwc_diagnostic"]["stream_wire"],{"media":m,"framing":"SSE"})
 def test_json_html_binary_empty_never_completed(self):
  for c,b,f in (("application/json",b'{"status":"completed","text":"7"}',"JSON"),("text/html",b"<html>private</html>","HTML"),("text/event-stream",b"<html>private</html>","HTML"),("application/octet-stream",bytes([0,1,2]),"BINARY"),("",b"","EMPTY"),("text/plain",b"private body","OTHER")):
   r=self.run_body(c,b);self.assertEqual(r.state,HOLD_UNKNOWN_SEND);self.assertEqual(r.receipt["siwc_diagnostic"]["stream_wire"]["framing"],f);self.assertNotIn("private",json.dumps(r.receipt))
 def test_sse_mislabeled_still_strict(self):
  e=events();e[4]["type"]="response.web_search_call.in_progress"
  for c,b in (("application/json",sse(e)),("text/plain",sse(events()[:-1])),("text/html",sse()),("weird/private-header",sse())):
   r=self.run_body(c,b);self.assertEqual(r.state,HOLD_UNKNOWN_SEND);self.assertNotIn("private-header",json.dumps(r.receipt))
 def test_core_finite_wire_backward_compatible(self):
  from elysion_dev import core
  r=self.run_body("application/json",sse());v=r.receipt
  def parse():return core._provider_diagnostic(v,v["request_id"],v["prompt_sha"])["siwc_diagnostic"]
  self.assertEqual(parse()["stream_wire"],{"media":"JSON","framing":"SSE"})
  v["siwc_diagnostic"]["stream_wire"]["media"]=TOKEN;self.assertNotIn("stream_wire",parse())
  v["siwc_diagnostic"].pop("stream_wire");self.assertIn("post_attempted",parse())
if __name__=="__main__":unittest.main()
