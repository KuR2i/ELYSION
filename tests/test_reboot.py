import unittest, tempfile, pathlib,sys,json,sqlite3,contextlib,io
from elysion_dev import cli,core,reboot,learning
ROOT=pathlib.Path(__file__).resolve().parent
class TestReboot(unittest.TestCase):
 def call(self,*args):
  out=io.StringIO()
  with contextlib.redirect_stdout(out):
   with unittest.mock.patch.object(sys,"argv",["elysion-dev","--workspace",str(self.ws),*args]):
    assert cli.main()==0,out.getvalue()
  return json.loads(out.getvalue())
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(dir=ROOT);self.ws=pathlib.Path(self.temp.name)
  self.call("init","--roles","planner,reviewer");self.call("start")
 def tearDown(self):self.temp.cleanup()
 def submit(self,key,decision,ctx="same scope"):
  j=core.plan(self.ws,key,key,"general",ctx)
  w=core.work(self.ws,key,j["producer"],expected_revision=0,artifact="Reviewed work evidence")
  r=self.call("review",key,"--actor",j["reviewer"],"--revision","1","--sha",w["artifact_sha"],"--decision",decision,"--reason","Evidence gap" if decision=="REVISE" else "Evidence accepted")
  self.assertEqual(r["experience"]["state"],"RECORDED_CANDIDATE")
  return j,w,r
 def test_actual_cli_review_default_and_reuse(self):
  j,w,r=self.submit("first","PASS")
  dup=self.call("review","first","--actor",j["reviewer"],"--revision","1","--sha",w["artifact_sha"],"--decision","PASS","--reason","Evidence accepted","--learn")
  self.assertEqual(dup["experience"]["state"],"DUPLICATE")
  self.submit("fail1","REVISE");self.submit("fail2","REVISE")
  self.submit("other","PASS","other scope")
  next=core.plan(self.ws,"next","Next","general","same scope")
  a=core.work(self.ws,"next",next["producer"],expected_revision=0)
  raw=core.artifact(self.ws,"next")["artifact"]
  info=json.loads(raw.split(reboot.ATTACHMENT)[1])
  self.assertEqual({x["work_key"] for x in info["rows"]},{"first","fail1","fail2"})
  self.assertEqual(info["repeat_signal"],"REASSESS_REPEATED_REVIEW_REASON_BEFORE_RETRY")
  self.assertFalse(info["execution_authority"]);self.assertFalse(info["promotion"])
  for x in info["rows"]:
   self.assertIsNone(x["metrics"]["whole_job_seconds"])
   self.assertIsNone(x["metrics"]["official_tokens"])
  self.submit("later","PASS")
  duplicate=core.work(self.ws,"next",next["producer"],expected_revision=0)
  self.assertTrue(duplicate["duplicate"]);self.assertEqual(a["artifact_sha"],duplicate["artifact_sha"])
 def test_revision_and_provider_default_unchanged(self):
  j,w,r=self.submit("retry","REVISE")
  n=core.work(self.ws,"retry",j["producer"],expected_revision=1)
  info=json.loads(core.artifact(self.ws,"retry")["artifact"].split(reboot.ATTACHMENT)[1])
  self.assertEqual(info["rows"][0]["work_key"],"retry")
  self.assertEqual(info["rows"][0]["outcome"],"AUDIT_REVISE")
  job=core.plan(self.ws,"distinct","Task","general","same scope")
  self.assertNotIn("REBOOT",core._provider_task_prompt(job))
  with self.assertRaises(ValueError):core.review(self.ws,"distinct",job["producer"],1,"a"*64,"PASS","Self approval")
  self.assertEqual(len(learning.retrieve(self.ws)["rows"]),1)
if __name__=="__main__":
 import unittest.mock
 unittest.main()
