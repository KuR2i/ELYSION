"""Bounded official model/list selection. Synthetic fixtures; no provider/auth."""
import copy,unittest
from elysion_dev import app_server_provider as a
from test_app_server_provider import Fake,init,catalog_fixture,OUT,CWD,PROMPT,RID,note
class CatalogWire(Fake):
 def __init__(self,events,model_catalog=None):super().__init__(events);self.model_catalog=model_catalog
 def send(self,x):
  self.calls.append(x)
  if x["method"]=="model/list":self.q.appendleft(self.model_catalog if self.model_catalog is not None else catalog_fixture())
class Catalog(unittest.TestCase):
 def fixture(self,catalog_change=None,events_change=None,explicit=None):
  x=init();c=catalog_fixture()
  if catalog_change:catalog_change(c)
  if events_change:events_change(x)
  w=CatalogWire(x,c);return w,a.Protocol(w,CWD,PROMPT,RID,explicit)
 def refuse(self,change=None,event=None,explicit=None,field=None):
  w,p=self.fixture(change,event,explicit)
  with self.assertRaises(a.Hold):p.run()
  self.assertFalse(p.sent);self.assertFalse(any(c["method"]=="turn/start" for c in w.calls))
  if field:self.assertEqual(p.failure,field)
 def test_default_is_explicit(self):
  w,p=self.fixture();self.assertEqual(p.run(),OUT)
  r=w.calls[3];self.assertEqual(r,{"id":7,"method":"model/list","params":{"modelProvider":"openai","limit":100,"includeHidden":False}})
  self.assertEqual(w.calls[4]["params"]["model"],"gpt-5.5");self.assertTrue(p.catalog_matched)
 def test_explicit_model_present(self):
  w,p=self.fixture(lambda c:c["result"]["data"].append({"model":"requested","isDefault":False,"hidden":False,"modelSpecialty":None,"inputModalities":["text"]}),lambda e:e[3]["result"].update(model="requested"),"requested")
  self.assertEqual(p.run(),OUT);self.assertEqual(w.calls[4]["params"]["model"],"requested")
 def test_requested_missing(self):self.refuse(explicit="unknown",field="MODEL_CATALOG_SELECTION")
 def test_pinned_default_missing(self):self.refuse(lambda c:c["result"]["data"][0].update(model="different"),field="MODEL_CATALOG_SELECTION")
 def test_different_picker_default_not_substituted(self):
  w,p=self.fixture(lambda c:c["result"]["data"].append({"model":"different","isDefault":True,"hidden":False,"modelSpecialty":None,"inputModalities":["text"]}));self.assertEqual(p.run(),OUT);self.assertEqual(w.calls[4]["params"]["model"],"gpt-5.5")
 def test_duplicate_default(self):self.refuse(lambda c:c["result"]["data"].append(copy.deepcopy(c["result"]["data"][0])),field="MODEL_CATALOG_SELECTION")
 def test_hidden(self):self.refuse(lambda c:c["result"]["data"][0].update(hidden=True),field="MODEL_CATALOG_INELIGIBLE")
 def test_specialty(self):self.refuse(lambda c:c["result"]["data"][0].update(modelSpecialty="cyber"),field="MODEL_CATALOG_INELIGIBLE")
 def test_no_text(self):self.refuse(lambda c:c["result"]["data"][0].update(inputModalities=["image"]),field="MODEL_CATALOG_INELIGIBLE")
 def test_partial_list(self):self.refuse(lambda c:c["result"].update(nextCursor="more"),field="MODEL_CATALOG_SHAPE")
 def test_malformed(self):self.refuse(lambda c:c["result"]["data"][0].update(isDefault="true"),field="MODEL_CATALOG_SHAPE")
 def test_thread_mismatch(self):self.refuse(event=lambda e:e[3]["result"].update(model="other"),field="MODEL_CATALOG_MATCH")
 def test_metadata_warning_refused(self):
  w,p=self.fixture(events_change=lambda e:e.insert(6,note("warning",{"threadId":"thread","message":"Model metadata for fixture not found"})))
  with self.assertRaises(a.Hold):p.run()
  self.assertTrue(p.sent);self.assertFalse(p.started);self.assertEqual(p.failure,"EVENT_BEFORE_STARTED")
if __name__=="__main__":unittest.main()
