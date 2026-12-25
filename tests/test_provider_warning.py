import json,unittest
from elysion_dev import providers as mod
start=[{'type':'thread.started','thread_id':'t'},{'type':'turn.started'}]
warning={'type':'item.completed','item':{'id':'w','type':'error','message':'warning not returned','severity':'warning'}}
answer={'type':'item.completed','item':{'id':'a','type':'agent_message','text':'5'}}
end={'type':'turn.completed','usage':{}}
def raw(v):return ('\n'.join(json.dumps(x) for x in v)+'\n').encode()
class WarningTests(unittest.TestCase):
 def test_explicit_warning_is_not_safe_origin(self):
  with self.assertRaises(ValueError):mod._parse_codex(raw(start+[warning,answer,end]))
 def test_no_warning_still_valid(self):self.assertEqual(mod._parse_codex(raw(start+[answer,end])),'5')
 def test_refuse_missing_severity(self):
  for severity in (None,'error','unknown'):
   item=dict(warning['item']);item.pop('severity')
   if severity is not None:item['severity']=severity
   with self.subTest(severity=severity),self.assertRaises(ValueError):mod._parse_codex(raw(start+[{'type':'item.completed','item':item},answer,end]))
 def test_refuse_top_level_error(self):
  with self.assertRaises(ValueError):mod._parse_codex(raw(start+[{'type':'error','message':'fatal'},answer,end]))
 def test_refuse_tool_or_unknown(self):
  for kind in ('command_execution','mcp_tool_call','tool_call','todo_list','collab_tool_call','sub_agent_activity','unknown'):
   item=dict(warning['item'],type=kind)
   with self.subTest(kind=kind),self.assertRaises(ValueError):mod._parse_codex(raw(start+[{'type':'item.completed','item':item},answer,end]))
 def test_refuse_incomplete_or_warning_only(self):
  for data in (start+[warning,answer],start+[warning,end],start+[warning,answer,{'type':'turn.failed'}]):
   with self.assertRaises(ValueError):mod._parse_codex(raw(data))
 def test_refuse_warning_shape_and_duplicate(self):
  malformed=[dict(warning,item=dict(warning['item'],extra='x')),dict(warning,type='item.started'),dict(warning,item=dict(warning['item'],message=1))]
  for event in malformed:
   with self.assertRaises(ValueError):mod._parse_codex(raw(start+[event,answer,end]))
  with self.assertRaises(ValueError):mod._parse_codex(raw(start+[warning,warning,answer,end]))
if __name__=='__main__':unittest.main()
