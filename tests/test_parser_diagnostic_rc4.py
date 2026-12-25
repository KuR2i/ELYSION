import json,unittest
from elysion_dev import core,providers
thread={"type":"thread.started","thread_id":"t"}
turn={"type":"turn.started"}
answer={"type":"item.completed","item":{"id":"a","type":"agent_message","text":"11"}}
end={"type":"turn.completed","usage":{}}
def raw(events):return ("\n".join(json.dumps(e) for e in events)+"\n").encode()
def item(severity=None,message="secret arbitrary string"):
 i={"id":"e","type":"error","message":message}
 if severity is not None:i["severity"]=severity
 return {"type":"item.completed","item":i}
class RC4Tests(unittest.TestCase):
 def reject(self,events,slot,severity,notice,branch="START_ENVELOPE"):
  with self.assertRaises(providers._CodexParseError) as e:providers._parse_codex(raw(events))
  d=e.exception.diagnostic;self.assertEqual(d["branch"],branch);self.assertEqual(d["envelope_slot"],slot);self.assertEqual(d["error_severity"],severity);self.assertEqual(d["notice_class"],notice);self.assertNotIn("secret",str(d))
  return d
 def test_first_warning_held(self):self.reject([item("warning"),thread,turn,answer,end],"FIRST","WARNING","UNCLASSIFIED")
 def test_second_warning_then_complete_turn(self):self.assertEqual(providers._parse_codex(raw([thread,item("warning"),turn,answer,end])),"11")
 def test_preturn_warning_not_completion(self):
  for v in ([thread,item("warning"),turn,end],[thread,item("warning"),answer,end],[thread,item("warning"),turn,{"type":"turn.failed"}],[thread,item("warning"),item("warning"),turn,answer,end]):
   with self.assertRaises(ValueError):providers._parse_codex(raw(v))
 def test_startup_warning_does_not_mask_tool(self):
  with self.assertRaises(ValueError):providers._parse_codex(raw([thread,item("warning"),turn,{"type":"item.completed","item":{"id":"x","type":"tool_call"}},answer,end]))
 def test_error_absent_and_unknown_severity(self):
  self.reject([thread,item(),turn,answer,end],"SECOND","ABSENT","UNCLASSIFIED")
  self.reject([thread,item("secret"),turn,answer,end],"SECOND","UNKNOWN","UNCLASSIFIED")
 def test_event_loss_and_goal_timeout_never_pass(self):
  self.reject([thread,item("warning","in-process app-server event stream lagged; dropped 23 events"),turn,answer,end],"SECOND","WARNING","EVENT_LOSS")
  self.reject([thread,turn,item("warning","Timed out waiting for the next goal turn to start."),answer,end],"NONE","WARNING","GOAL_TIMEOUT","WARNING_UNVERIFIED")
 def test_similar_arbitrary_messages_not_classified(self):
  self.reject([thread,item("warning","in-process app-server event stream lagged; dropped 23 events secret"),turn,answer,end],"SECOND","WARNING","UNCLASSIFIED")
 def test_terminal_error_slot(self):self.reject([thread,turn,answer,item()],"TERMINAL","ABSENT","UNCLASSIFIED","TERMINAL_ENVELOPE")
 def test_normal_clean_pass(self):self.assertEqual(providers._parse_codex(raw([thread,turn,answer,end])),"11")
 def test_legacy_and_new_sanitization(self):
  r={"kind":"ELYSION_PROVIDER_TEXT_RECEIPT_V1","request_id":"r","prompt_sha":"p","provider":"codex","state":"HOLD_UNKNOWN_SEND","reason":"UNVERIFIED_OR_TOOL_EVENT","parse_diagnostic":{"branch":"START_ENVELOPE","event_kind":"item.completed","item_kind":"error"}}
  self.assertIn("parse_diagnostic",core._provider_diagnostic(r,"r","p"))
  r["parse_diagnostic"].update(envelope_slot="SECOND",error_severity="WARNING",notice_class="EVENT_LOSS")
  self.assertEqual(core._provider_diagnostic(r,"r","p")["parse_diagnostic"]["notice_class"],"EVENT_LOSS")
  r["parse_diagnostic"]["notice_class"]="secret-raw-text";self.assertNotIn("parse_diagnostic",core._provider_diagnostic(r,"r","p"))
 def test_tool_and_extra_turn_still_denied(self):
  for middle in ({"type":"item.completed","item":{"id":"x","type":"tool_call"}},{"type":"turn.started"},{"type":"error","message":"secret"}):
   with self.assertRaises(ValueError):providers._parse_codex(raw([thread,turn,middle,answer,end]))
if __name__=="__main__":unittest.main()
