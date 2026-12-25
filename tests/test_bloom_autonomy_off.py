"""Focused offline BLOOM scenario. Fake provider only; no account/network."""
import json,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from elysion_dev import core,bloom

class FixtureProvider:
    def __init__(self,fail=False):
        self.calls=[];self.fail=fail
    def run(self,prompt,*,cwd,request_id):
        self.calls.append(prompt)
        if self.fail:raise RuntimeError("synthetic unknown")
        response=("PASS: Relevant supplied evidence supports the intended result." if "Title: Independent" in prompt
                  else "Completed fixture FAQ using the quoted audited prerequisite results.")
        return SimpleNamespace(state="VERIFIED_OUTPUT",text=response,receipt=dict(request_id=request_id,prompt_sha=core.digest(prompt),output_sha=core.digest(response)))

class Bloom(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.w=Path(self.tmp.name)/"work"
        core.init(self.w,("ops:operator","research:researcher","writer:writer","reviewer:reviewer"))
        core.goal(self.w,"faq","Beginner FAQ","general","faq.json")
        (self.w/"signals").mkdir();core.mode(self.w,"RUNNING")
    def tearDown(self):self.tmp.cleanup()
    def signal(self,tasks,event="sample"):
        (self.w/"signals"/"faq.json").write_text(json.dumps(dict(event=event,summary="Prepare a public test FAQ",tasks=tasks)),encoding="utf8")
    def jobs(self):
        return {j["key"]:j for j in core.queue(self.w)["jobs"]}
    def test_one_scenario(self):
        self.signal([
          dict(id="inventory",kind="operations",action=dict(type="sum",values=[9,10])),
          dict(id="metrics",kind="research",action=dict(type="text_metrics",text="Local-first guide")),
          dict(id="faq",kind="general",depends=["inventory","metrics"],summary="Use both actual results to write a setup FAQ."),
          dict(id="next",kind="general",depends=["faq"],summary="Use the prior independently reviewed FAQ to prepare the next concise instruction.")])
        self.assertEqual(bloom.settings(self.w)[0]["max_active_workers"],4)
        gate=threading.Barrier(2);original=bloom._local_work
        def overlapped(w,j):
            gate.wait(timeout=3);return original(w,j)
        with patch.object(bloom,"measured_host_slots",return_value=4),patch.object(bloom,"_local_work",overlapped):
            r=bloom.tick(self.w)
        self.assertEqual(len([x for x in r["work"] if x["state"]=="DONE"]),2)
        provider=FixtureProvider()
        for _ in range(5):bloom.tick(self.w,provider=provider,provider_turns=1)
        jobs=self.jobs();keys=[bloom._key("faq","sample",x) for x in ("inventory","metrics","faq","next")]
        self.assertTrue(all(jobs[k]["state"]=="DONE" for k in keys))
        self.assertEqual(len(provider.calls),4)
        self.assertIn("AUDITED PREREQUISITE RESULTS",provider.calls[0]);self.assertIn("LOCAL_SUM",provider.calls[0]);self.assertIn("LOCAL_TEXT_METRICS",provider.calls[0])
        self.assertIn("Independently assess actual goal completion",provider.calls[1])
        self.assertIn("AUDITED PREREQUISITE RESULTS",provider.calls[2])
        self.assertIn(core.approved_receipt(self.w,keys[2])["receipt_sha"],provider.calls[2])
        self.assertEqual(core.approved_receipt(self.w,keys[3])["decision"],"PASS")
        # Existing stable goals, same evidence, no repeat model or new business records.
        bloom.tick(self.w,provider=provider,provider_turns=4);self.assertEqual(len(provider.calls),4)
        self.assertEqual(len([j for j in jobs.values() if not bloom._support(j)]),4)
    def test_unknown_independent_local_and_stop(self):
        self.signal([dict(id="remote",kind="general"),dict(id="local",kind="operations",action=dict(type="sum",values=[1,2]))])
        provider=FixtureProvider(fail=True)
        r=bloom.tick(self.w,provider=provider,provider_turns=1)
        self.assertEqual(len(provider.calls),1)
        self.assertEqual(self.jobs()[bloom._key("faq","sample","local")]["state"],"DONE")
        bloom.tick(self.w,provider=provider,provider_turns=1);self.assertEqual(len(provider.calls),1)
        core.mode(self.w,"STOPPED");r=bloom.tick(self.w,provider=provider,provider_turns=1)
        self.assertEqual(r["state"],"STOPPED");self.assertEqual(len(provider.calls),1)
    def test_config_and_stable_conflict(self):
        bloom.configure(self.w,2,case_workers=1,high_load_workers=1,provider_kind="codex",provider_workers=3)
        cfg,_=bloom.settings(self.w);self.assertEqual(cfg["max_active_workers"],2)
        self.assertEqual(bloom.worker_limit(cfg,ready_roles=8,measured_host_slots=8,provider=True)["effective_max"],1)
        self.signal([dict(id="x",action=dict(type="sum",values=[1,2]))]);bloom.tick(self.w)
        self.signal([dict(id="x",action=dict(type="sum",values=[3,4]))])
        r=bloom.tick(self.w);self.assertEqual(r["discovery"][0]["state"],"WAIT_OR_SOURCE_HOLD")
        self.assertEqual(len(self.jobs()),1)
    def test_no_unrelated_manual_send(self):
        core.plan(self.w,"manual-private","Manual work","general","not a configured goal")
        self.signal([dict(id="x",action=dict(type="sum",values=[1]))]);p=FixtureProvider()
        bloom.tick(self.w,provider=p,provider_turns=1);self.assertEqual(len(p.calls),0)
        self.assertEqual(self.jobs()["manual-private"]["state"],"QUEUED")

if __name__=="__main__":unittest.main()
