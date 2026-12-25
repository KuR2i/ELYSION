"""Subprocess tests through the actual Developer CLI; no calls outside a temporary local workspace."""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

class DeveloperCliTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.workspace=Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
    def cli(self,*args,ok=True):
        r=subprocess.run([sys.executable,"-B","-m","elysion_dev","--workspace",str(self.workspace),*map(str,args)],
                         cwd=ROOT,capture_output=True,text=True,timeout=20)
        self.assertEqual(r.returncode,0 if ok else 2,r.stdout+r.stderr)
        return json.loads(r.stdout)
    def test_checkpoint_and_independent_revision_across_processes(self):
        self.assertEqual(self.cli("init")["mode"],"STOPPED")
        self.cli("plan","one","Offline analysis",ok=False)
        self.cli("start")
        job=self.cli("plan","one","Offline analysis","--kind","research")
        self.assertEqual((job["producer"],job["reviewer"]),("researcher","reviewer"))
        self.cli("plan","one","Different",ok=False)
        plan=self.cli("work","one","--actor","researcher","--expected-revision",0,"--offline-draft")
        sha=plan["artifact_sha"]
        self.cli("review","one","--actor","researcher","--revision",1,"--sha",sha,"--decision","PASS","--reason","Self review",ok=False)
        self.cli("review","one","--actor","reviewer","--revision",1,"--sha","0"*64,"--decision","PASS","--reason","Wrong bytes",ok=False)
        self.cli("review","one","--actor","reviewer","--revision",1,"--sha",sha,"--decision","REVISE","--reason","Need completed work")
        self.cli("stop")
        a=self.workspace/"report.md";a.write_bytes(b"# Local analysis\nThe input and its limitation are noted.\n")
        work=["work","one","--actor","researcher","--expected-revision",1,"--artifact-file",a]
        self.cli(*work,ok=False)
        self.assertEqual(self.cli("queue")["jobs"][0]["state"],"REVISION")
        self.cli("resume")
        result=self.cli(*work)
        self.assertEqual(result["artifact_sha"],hashlib.sha256(a.read_bytes()).hexdigest())
        a2=self.workspace/"other.md";a2.write_bytes(b"other")
        self.cli(*work[:-1],a2,ok=False)
        review=["review","one","--actor","reviewer","--revision",2,"--sha",result["artifact_sha"],"--decision","PASS","--reason","Reviewed exact local bytes"]
        approved=self.cli(*review)
        self.cli("stop")
        self.assertTrue(self.cli(*work)["duplicate"])
        self.assertTrue(self.cli(*review)["duplicate"])
        self.assertEqual(self.cli("receipt","one")["receipt_sha"],approved["receipt_sha"])
        self.assertEqual(self.cli("status")["counts"],{"DONE":1})
        self.assertEqual(self.cli("artifact","one")["artifact"],a.read_text())
    def test_one_role_holds_review_until_roster_expanded(self):
        self.cli("init","--roles","worker:operator")
        self.cli("start")
        j=self.cli("plan","one","Local task","--kind","operations")
        self.assertIsNone(j["reviewer"])
        self.cli("role-add","checker:reviewer",ok=False)
        self.cli("stop")
        self.cli("role-add","checker:reviewer")
        self.assertEqual(self.cli("queue")["jobs"][0]["reviewer"],"checker")
    def test_same_key_concurrent_work_has_one_revision(self):
        self.cli("init")
        self.cli("start")
        j=self.cli("plan","once","Local work")
        args=[sys.executable,"-B","-m","elysion_dev","--workspace",str(self.workspace),"work","once","--actor",j["producer"],"--expected-revision","0","--offline-draft"]
        p=[subprocess.Popen(args,cwd=ROOT,stdout=subprocess.PIPE,text=True) for _ in range(2)]
        result=[json.loads(x.communicate(timeout=20)[0]) for x in p]
        self.assertEqual([x.returncode for x in p],[0,0])
        self.assertEqual(sorted(x["duplicate"] for x in result),[False,True])
        self.assertEqual({x["revision"] for x in result},{1})

    def test_goal_signal_discovery_dedup_and_drift(self):
        self.cli("init")
        self.cli("goal","verify","Check local signal","--kind","research","--signal-file","check.json")
        sig=self.workspace/"signals";sig.mkdir()
        source=sig/"check.json"
        source.write_text('{"event":"new","summary":"Private scope only"}',encoding="utf-8")
        self.assertEqual(self.cli("tick","--draft")["state"],"STOPPED")
        self.cli("start")
        batch=self.cli("run","--ticks",2,"--interval",0.1,"--draft")
        self.assertEqual(batch["ticks"][0]["work"]["state"],"REVIEW")
        self.assertIsNone(batch["ticks"][1]["work"])
        self.assertEqual(len(self.cli("queue")["jobs"]),1)
        source.write_text('{"event":"new","summary":"Do not silently rewrite"}',encoding="utf-8")
        self.assertEqual(self.cli("tick","--draft")["state"],"HOLD_LOCAL_SIGNAL")
        self.assertEqual(len(self.cli("queue")["jobs"]),1)

    def test_explicit_knowledge_audit_and_learning(self):
        self.cli("init")
        self.cli("knowledge","init")
        from elysion_dev.knowledge import KnowledgeVault
        v=KnowledgeVault(self.workspace)
        common=dict(version=1,previous_pin=None,layer="semantic",state="active",certainty="explicit",
                    valid_from=0,valid_to=4102444800,review_due=4102444800)
        v.put(dict(common,id="scoped",title="Local sample",body="Calibration with a known local reference.",
                   source_ref="local:allowed",roles=["researcher"]))
        v.put(dict(common,id="other",title="Local sample",body="Calibration hidden by role.",
                   source_ref="local:private",roles=["reviewer"]))
        self.cli("goal","evidence","Scoped review","--kind","research","--signal-file","evidence.json")
        sig=self.workspace/"signals";sig.mkdir()
        source=sig/"evidence.json"
        source.write_text('{"event":"first","summary":"same bounded scope"}',encoding="utf-8")
        self.cli("start")
        prior=self.cli("tick")["signals"][0]["key"]
        event=self.cli("work",prior,"--actor","researcher","--expected-revision",0,"--offline-draft","--knowledge-query","Calibration")
        art=self.cli("artifact",prior)["artifact"]
        self.assertIn("local:allowed",art)
        self.assertNotIn("local:private",art)
        result=self.cli("review",prior,"--actor","reviewer","--revision",1,"--sha",event["artifact_sha"],
                        "--decision","PASS","--reason","Read back the exact internal draft","--learn")
        self.assertNotIn("HOLD",json.dumps(result["experience"]))
        self.assertEqual(self.cli("receipt",prior)["receipt_sha"],result["receipt_sha"])
        self.cli("stop")
        self.cli("resume")
        source.write_text('{"event":"second","summary":"same bounded scope"}',encoding="utf-8")
        later=self.cli("tick")["signals"][0]["key"]
        self.assertNotEqual(later,prior)
        self.cli("work",later,"--actor","researcher","--expected-revision",0,"--offline-draft","--experience-key",prior)
        self.assertEqual(self.cli("tick")["signals"][0]["key"],later)
        self.assertEqual(len(self.cli("queue")["jobs"]),2)
        follow=self.cli("artifact",later)["artifact"]
        self.assertIn(result["receipt_sha"],follow)
        self.assertIn("reference only",follow)

    def test_provider_hook_unknown_is_not_replayed(self):
        from elysion_dev import core
        from types import SimpleNamespace
        class Fixture:
            count=0
            def run(self,prompt,*,cwd,request_id):
                self.count+=1
                return SimpleNamespace(state="HOLD_UNKNOWN_SEND",text=None,receipt={})
        self.cli("init")
        self.cli("start")
        j=self.cli("plan","provider","Provider fixture")
        f=Fixture()
        self.assertEqual(core.provider_work(self.workspace,"provider",j["producer"],expected_revision=0,provider=f)["state"],"HOLD_UNKNOWN")
        self.assertEqual(core.provider_work(self.workspace,"provider",j["producer"],expected_revision=0,provider=f)["state"],"HOLD_UNKNOWN")
        self.assertEqual(f.count,1)
        self.cli("work","provider","--actor",j["producer"],"--expected-revision",0,"--offline-draft",ok=False)

    def test_provider_stop_before_call_or_hold_verified_completion(self):
        from elysion_dev import core
        from types import SimpleNamespace
        from unittest.mock import patch
        workspace=self.workspace
        core.init(workspace)
        core.mode(workspace,"RUNNING")
        j=core.plan(workspace,"before","Stop before send")
        class Adapter:
            calls=0
            def run(self,prompt,*,cwd,request_id):
                self.calls+=1
                core.mode(workspace,"STOPPED")
                text="isolated synthetic output"
                return SimpleNamespace(state="VERIFIED_OUTPUT",text=text,
                    receipt=dict(request_id=request_id,prompt_sha=core.digest(prompt),output_sha=core.digest(text)))
        f=Adapter()
        real=core._provider_ready
        def halt(*a):
            core.mode(workspace,"STOPPED")
            return real(*a)
        with patch.object(core,"_provider_ready",halt):
            self.assertEqual(core.provider_work(workspace,"before",j["producer"],expected_revision=0,provider=f)["state"],"NOT_SENT_STOPPED")
        self.assertEqual(f.calls,0)
        core.mode(workspace,"RUNNING")
        j=core.plan(workspace,"during","Stop during send")
        result=core.provider_work(workspace,"during",j["producer"],expected_revision=0,provider=f)
        self.assertEqual(result["state"],"VERIFIED_STOPPED")
        self.assertEqual(core.queue(workspace)["jobs"][1]["state"],"QUEUED")
        with self.assertRaises(core.WorkError):
            core.provider_reconcile(workspace,"during",j["producer"],1)
        core.mode(workspace,"RUNNING")
        self.assertEqual(core.provider_reconcile(workspace,"during",j["producer"],1)["state"],"REVIEW")
        self.assertEqual(f.calls,1)

    def test_verified_phone_plan_only_and_same_message_readback(self):
        from elysion_dev import core
        self.cli("init")
        envelope=dict(scope_pin="a"*64,channel_id="123456789012345670",message_id="123456789012345671",
                      source_sha="b"*64,role="RESEARCHER",text="PLAN research Check the selected local source",draft=True)
        with self.assertRaises(core.WorkError):
            core.connector_admit(self.workspace,**envelope)
        self.cli("start")
        first=core.connector_admit(self.workspace,**envelope)
        self.assertEqual(first["state"],"REVIEW")
        self.assertEqual(core.connector_admit(self.workspace,**envelope),first)
        with self.assertRaises(core.WorkError):
            core.connector_admit(self.workspace,**{**envelope,"scope_pin":"c"*64})
        with self.assertRaises(core.WorkError):
            core.connector_admit(self.workspace,**{**envelope,"text":"PUBLISH private artifact"})
        self.cli("review",first["key"],"--actor","reviewer","--revision",1,"--decision","PASS",
                 "--sha",first["artifact_sha"],"--reason","Verified exact internal draft")
        proof=core.connector_admit(self.workspace,**envelope)
        self.assertEqual(proof["state"],"DONE")
        self.assertEqual(proof["receipt_sha"],self.cli("receipt",first["key"])["receipt_sha"])
        self.assertNotIn("artifact",proof)
        self.assertEqual(len(self.cli("queue")["jobs"]),1)

if __name__=="__main__":
    unittest.main()
