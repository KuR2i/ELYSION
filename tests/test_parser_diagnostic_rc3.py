import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from elysion_dev import core,providers,app_server_provider as a
start=[{"type":"thread.started","thread_id":"thread-synthetic"},{"type":"turn.started"}]
answer={"type":"item.completed","item":{"id":"answer","type":"agent_message","text":"11"}}
end={"type":"turn.completed","usage":{}}
def raw(events):return ("\n".join(json.dumps(e) for e in events)+"\n").encode()
def warning(message):return {"type":"item.completed","item":{"id":"warning","type":"error","severity":"warning","message":message}}
class ParserDiagnosticTests(unittest.TestCase):
 def reject(self,events,branch,event,item):
  with self.assertRaises(providers._CodexParseError) as c:providers._parse_codex(raw(events))
  self.assertEqual({k:c.exception.diagnostic[k] for k in ("branch","event_kind","item_kind")},{"branch":branch,"event_kind":event,"item_kind":item})
 def test_normal(self):self.assertEqual(providers._parse_codex(raw(start+[answer,end])),"11")
 def test_lagged_warning(self):self.reject(start+[warning("Skipped app-server events"),answer,end],"WARNING_UNVERIFIED","item.completed","error")
 def test_config_warning_same_schema(self):self.reject(start+[warning("Config warning"),answer,end],"WARNING_UNVERIFIED","item.completed","error")
 def test_extra_turn(self):self.reject(start+[answer,end,{"type":"turn.started"},answer,end],"EXTRA_TURN_EVENT","turn.completed","NONE")
 def test_fatal_and_reroute(self):
  self.reject(start+[{"type":"error","message":"secret"},answer,end],"TOP_LEVEL_ERROR","error","NONE")
  self.reject(start+[{"type":"item.completed","item":{"id":"r","type":"error","message":"rerouted secret"}},answer,end],"ITEM_REJECTED","item.completed","error")
 def test_tools_todo(self):
  for k in ("command_execution","mcp_tool_call","tool_call","todo_list","sub_agent_activity","web_search"):
   self.reject(start+[{"type":"item.completed","item":{"id":"x","type":k}},answer,end],"ITEM_REJECTED","item.completed",k)
 def test_malicious_unknown_never_retained(self):
  self.reject(start+[{"type":"secret-api-key","item":{"type":"secret-text"}},answer,end],"EVENT_REJECTED","UNKNOWN","UNKNOWN")
  self.reject(start+[{"type":"item.completed","item":{"id":"x","type":["secret"]}},answer,end],"ITEM_REJECTED","item.completed","UNKNOWN")
 def test_diagnostic_persisted_no_replay(self):
  with tempfile.TemporaryDirectory() as d:
   w=Path(d);core.init(w);core.mode(w,"RUNNING");j=core.plan(w,"test","Synthetic general","general","Nothing external")
   p=providers.OfficialCLIProvider(providers.ProviderConfig(kind="codex",executable="fake",executable_sha256="0"*64,workspace_root=str(w),isolation_policy="owner-attested-isolated-text",enabled=True))
   data=raw(start+[warning("skipped secret text"),answer,end])
   with patch.object(a,"read_only_allowance",return_value=True),patch.object(providers.ProviderConfig,"validated",return_value=(w/"fake",w)),patch.object(providers,"_run_bounded",return_value=providers._Capture(True,"COMPLETED",data,0,1)) as run:
    x=core.provider_work(w,"test",j["producer"],expected_revision=0,provider=p);self.assertEqual(x["state"],"HOLD_UNKNOWN")
    self.assertTrue(core.provider_work(w,"test",j["producer"],expected_revision=0,provider=p)["duplicate"]);self.assertEqual(run.call_count,1)
   with core._db(w) as c:r=json.loads(c.execute("SELECT receipt FROM provider_claims").fetchone()[0])
   self.assertEqual({k:r["adapter_diagnostic"]["parse_diagnostic"][k] for k in ("branch","event_kind","item_kind")},{"branch":"WARNING_UNVERIFIED","event_kind":"item.completed","item_kind":"error"});self.assertNotIn("secret",str(r))
 def test_invalid_diagnostic_dropped(self):
  from elysion_dev.core import _provider_diagnostic
  d={"kind":"ELYSION_PROVIDER_TEXT_RECEIPT_V1","request_id":"r","prompt_sha":"p","provider":"codex","state":"HOLD_UNKNOWN_SEND","reason":"UNVERIFIED_OR_TOOL_EVENT","parse_diagnostic":{"branch":"ITEM_REJECTED","event_kind":"item.completed","item_kind":"secret"}}
  self.assertNotIn("parse_diagnostic",_provider_diagnostic(d,"r","p"))
if __name__=="__main__":unittest.main()
