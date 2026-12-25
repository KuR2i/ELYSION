"""Response object projection: official optional/default fields and bounded inert extras."""
import copy,json,unittest
from test_siwc_responses import Direct,events,sse,reply,MockTransport,TEXT,TOKEN,MODEL
from elysion_dev import core,siwc_responses as s
from elysion_dev.providers import VERIFIED_OUTPUT,HOLD_UNKNOWN_SEND

class Projection(unittest.TestCase):
 def run_events(self,e):
  t=MockTransport(p=reply(200,"",sse(e)));r=Direct().runit(t)
  self.assertEqual([x[0] for x in t.calls],["GET","POST"])
  return r
 def accept(self,e):
  r=self.run_events(e);self.assertEqual(r.state,VERIFIED_OUTPUT);self.assertEqual(r.text,TEXT);return r.receipt
 def reject(self,e,detail,phase=None):
  r=self.run_events(e);self.assertEqual(r.state,HOLD_UNKNOWN_SEND);self.assertEqual(r.text,None)
  d=r.receipt["siwc_diagnostic"]["stream_failure"];self.assertEqual(d["detail"],detail)
  if phase is not None:self.assertEqual(d["phase"],phase)
  p=core._provider_diagnostic(r.receipt,r.receipt["request_id"],r.receipt["prompt_sha"])["siwc_diagnostic"]
  self.assertEqual(p["stream_failure"],d)
  self.assertNotIn("private_fixture_value",json.dumps(p));self.assertNotIn(TOKEN,json.dumps(p))
 def mutate(self,**updates):
  e=events();e[0]["response"].update(updates);return e
 def test_nested_inert_future_metadata_and_aliases(self):
  e=events()
  for x in e:
   if "response" in x:x["response"].update(system_fingerprint="fixture",server_epoch=7,trace_info={"latency_ms":2,"region":["fixture",None,True],"nested":{"version":"private_fixture_value"}},response_id=x["response"]["id"],model_id=MODEL,request_id="private_fixture_value")
  receipt=self.accept(e);self.assertNotIn("private_fixture_value",json.dumps(receipt));self.assertNotIn("trace_info",json.dumps(receipt))
 def test_official_default_metadata_compatibility(self):
  e=events()
  for x in e:
   if "response" not in x:continue
   r=x["response"];r.update(object="response",created_at=1234.5,completed_at=None,metadata=None,tools=None,tool_choice=None,parallel_tool_calls=True,store=None,access_programs={"cyber":"standard"},image={"context_compression":"enabled"},prompt_cache_options={"mode":"implicit","ttl":"12h","comparison_response_id":None},prompt_cache_diagnostics={"type":"cache_miss","reason":"model_changed","cache_missed_tokens":0,"comparison_reusable_tokens":None},prompt_cache_key="fixture-key",prompt_cache_retention="24h",tool_usage={"image_gen":{"input_tokens":0,"input_tokens_details":{"image_tokens":0,"text_tokens":0},"output_tokens":0,"total_tokens":0},"web_search":{"num_requests":0}},max_tool_calls=0,include=[],truncation="disabled",reasoning={"effort":"low","context":"current_turn","mode":"standard","experimental":{"persistent":None}},text={"format":None,"verbosity":"medium"})
  receipt=self.accept(e);self.assertEqual(receipt["siwc_diagnostic"]["usage"],{"input_tokens":11,"output_tokens":5,"total_tokens":16})
 def test_unknown_unsafe_keys_including_nested(self):
  for change in ({"unexpected_tool":None},{"paid_cost":0},{"trace_info":{"action":"private_fixture_value"}},{"trace_info":{"credential":None}},{"trace_info":{"usage":0}},{"trace_info":{"return_status":"ok"}}):
   with self.subTest(change=change):self.reject(self.mutate(**change),"RESPONSE_EXTRA_UNSAFE","RESPONSE_KEYS")
 def test_unknown_bounded_metadata(self):
  for change in ({"trace_info":[0]*17},{"trace_info":{"a":{"b":{"c":{"d":0}}}}},{"trace_info":{str("a"+str(i)):[0]*16 for i in range(16)}},{**{"marker_"+str(i):0 for i in range(33)}}):
   self.reject(self.mutate(**change),"RESPONSE_META_BOUND","RESPONSE_KEYS")
 def test_unknown_non_inert_metadata_type(self):
  self.reject(self.mutate(trace_info="x"*4097),"RESPONSE_META_TYPE","RESPONSE_KEYS")
  self.reject(self.mutate(trace_info="x\nprivate_fixture_value"),"RESPONSE_META_TYPE","RESPONSE_KEYS")
 def test_identity_alias_drift(self):
  for k in ("response_id","model_id"):self.reject(self.mutate(**{k:"private_fixture_value"}),"RESPONSE_ID_ALIAS","RESPONSE_KEYS")
 def test_required_response_fields(self):
  for k in ("model","status","output"):
   e=events();e[0]["response"].pop(k);self.reject(e,"RESPONSE_REQUIRED","RESPONSE_KEYS")
 def test_authority_protected(self):
  cases=[({"model":"other"},"RESPONSE_MODEL"),({"object":"other"},"RESPONSE_MODEL"),({"error":{"message":"private_fixture_value"}},"RESPONSE_FATAL"),({"incomplete_details":{"reason":"max_output_tokens"}},"RESPONSE_FATAL"),({"status":"failed"},"RESPONSE_STATUS_VALUE"),
         ({"tools":[{"type":"web_search"}]},"RESPONSE_TOOL"),({"tool_choice":"required"},"RESPONSE_TOOL"),({"max_tool_calls":1},"RESPONSE_TOOL"),({"tool_usage":{"web_search":{"num_requests":1}}},"RESPONSE_TOOL"),({"tool_usage":{"image_gen":{"total_tokens":3}}},"RESPONSE_TOOL"),({"tool_usage":{"web_search":{"num_requests":False}}},"RESPONSE_TOOL"),({"include":["tool_usage"]},"RESPONSE_TOOL"),
         ({"store":True},"RESPONSE_STORAGE"),({"service_tier":"priority"},"RESPONSE_TIER"),({"service_tier":"ultrafast"},"RESPONSE_TIER"),({"access_programs":{"cyber":"daybreak_blue"}},"RESPONSE_PROGRAM"),
         ({"background":True},"RESPONSE_CONTEXT"),({"previous_response_id":"fixture"},"RESPONSE_CONTEXT"),({"conversation":{"id":"fixture"}},"RESPONSE_CONTEXT"),({"instructions":"private_fixture_value"},"RESPONSE_CONTEXT"),({"metadata":{"x":"private_fixture_value"}},"RESPONSE_CONTEXT"),({"input_transformations":[{"action":"removed"}]},"RESPONSE_CONTEXT"),({"prompt":{"id":"fixture"}},"RESPONSE_CONTEXT"),({"moderation":{"output":{"flagged":True}}},"RESPONSE_CONTEXT"),
         ({"prompt_cache_options":{"comparison_response_id":"fixture"}},"RESPONSE_CACHE"),({"prompt_cache_diagnostics":{"type":"cache_miss","reason":"bad","cache_missed_tokens":1}},"RESPONSE_CACHE"),({"top_logprobs":3},"RESPONSE_DEFAULT_VALUE"),
         ({"input":[{"role":"user","content":"private_fixture_value"}]},"RESPONSE_INPUT_VALUE"),({"reasoning":{"mode":"pro","effort":"low"}},"RESPONSE_REASONING_VALUE"),({"reasoning":{"experimental":{"persistent":{"deadline":"24h"}}}},"RESPONSE_REASONING_VALUE"),({"reasoning":{"effort":"max"}},"RESPONSE_REASONING_VALUE"),({"text":{"format":{"type":"json_schema"}}},"RESPONSE_TEXT_VALUE")]
  for updates,detail in cases:
   with self.subTest(detail=detail,fields=tuple(updates)):self.reject(self.mutate(**updates),detail)
 def test_optional_usage_exact_not_inferred(self):
  e=events();e[-1]["response"]["usage"]={"input_tokens":11,"output_tokens":5,"total_tokens":16,"input_tokens_details":{"cached_tokens":0},"output_tokens_details":{"reasoning_tokens":1}}
  self.assertEqual(self.accept(e)["siwc_diagnostic"]["usage"],{"input_tokens":11,"output_tokens":5,"total_tokens":16})
  e=events();e[-1]["response"]["usage"]={"input_tokens":11,"output_tokens":5,"total_tokens":99}
  self.assertIsNone(self.accept(e)["siwc_diagnostic"]["usage"])
 def test_optional_null_logprobs_no_annotation_actions(self):
  e=events()
  for x in e:
   if x["type"] in ("response.output_text.delta","response.output_text.done"):x["logprobs"]=None
   if x["type"] in ("response.content_part.added","response.content_part.done"):x["part"]["logprobs"]=None
   if x["type"]=="response.completed":x["response"]["output"][0]["content"][0]["logprobs"]=None
  self.accept(e)
 def test_unknown_output_action_still_holds(self):
  e=events();e[-1]["response"]["output"].append({"type":"function_call","id":"fixture"});r=self.run_events(e);self.assertEqual(r.state,HOLD_UNKNOWN_SEND)
if __name__=="__main__":unittest.main()
