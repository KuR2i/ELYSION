"""Focused no-model regression for the stock Codex allowance-only send boundary."""
import hashlib,json,os,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from elysion_dev import providers as p, app_server_provider as a, core

def limits(used=88, weekly=10):
    now=int(time.time())
    return {"ordinaryUsageAllowed":True,"accountId":"fixture-account",
            "rateLimitsByLimitId":{"codex":{"limitId":"codex","planType":"plus","rateLimitReachedType":None,
                "credits":{"hasCredits":False,"unlimited":False,"balance":"0"},
                "primary":{"windowDurationMins":300,"usedPercent":used,"resetsAt":now+60},
                "secondary":{"windowDurationMins":10080,"usedPercent":weekly,"resetsAt":now+300}}}}
class FakeWire:
    def __init__(self,result=None,clean=True):
        self.responses=[{"id":1,"result":{}},{"id":2,"result":result if result is not None else limits()}]
        self.calls=[];self.clean=clean;self.closed=False
    def send(self,x):self.calls.append(x)
    def recv(self):return self.responses.pop(0)
    def kill(self):self.closed=True;return self.clean
class AllowanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve();self.work=self.root/"work";self.work.mkdir()
        self.home=self.root/"isolated-codex";self.home.mkdir()
        self.exe=self.root/("codex.exe" if os.name=="nt" else "codex")
        self.exe.write_bytes(b"fixture executable never launched")
        if os.name!="nt":self.exe.chmod(0o700)
        self.config=p.ProviderConfig(kind="codex",executable=str(self.exe),
            executable_sha256=hashlib.sha256(self.exe.read_bytes()).hexdigest(),workspace_root=str(self.work),
            isolation_policy=p.ISOLATION_POLICY,enabled=True,reserve_percent=10)
    def test_readonly_rpc_no_prompt_or_thread(self):
        wire=FakeWire();env={"CODEX_HOME":str(self.home)}
        with patch.object(a,"Wire",return_value=wire) as ctor:
            self.assertTrue(a.read_only_allowance(self.config,self.exe,self.work,env))
        self.assertTrue(wire.closed)
        self.assertEqual([c["method"] for c in wire.calls],["initialize","initialized","account/rateLimits/read"])
        self.assertIs(ctor.call_args.args[2],env)
        self.assertNotIn("fixture-account",json.dumps(wire.calls))
    def test_no_extra_margin_and_owner_selected_reserve(self):
        self.assertEqual(a.allowance(limits(88),10),"fixture-account")
        self.assertEqual(a.allowance(limits(96),3),"fixture-account")
        self.assertEqual(a.allowance(limits(99),0),"fixture-account")
        for used,reserve in [(90,10),(97,3),(100,0),(88,20)]:
            with self.subTest(used=used,reserve=reserve),self.assertRaises(a.Hold):
                a.allowance(limits(used),reserve)
    def test_credits_wrong_plan_and_unclean_refused(self):
        cases=[]
        x=limits();x["rateLimitsByLimitId"]["codex"]["credits"]["hasCredits"]=True;cases.append(x)
        x=limits();x["rateLimitsByLimitId"]["codex"]["planType"]="pro";cases.append(x)
        x=limits();x["ordinaryUsageAllowed"]=False;cases.append(x)
        for x in cases:
            with self.subTest(),patch.object(a,"Wire",return_value=FakeWire(x)):
                self.assertFalse(a.read_only_allowance(self.config,self.exe,self.work,{}))
        with patch.object(a,"Wire",return_value=FakeWire(clean=False)):
            self.assertFalse(a.read_only_allowance(self.config,self.exe,self.work,{}))
    def test_one_before_send_same_environment_no_post_rpc(self):
        stream=("\n".join(json.dumps(x) for x in [
            {"type":"thread.started","thread_id":"fixture-thread"},
            {"type":"turn.started"},
            {"type":"item.completed","item":{"id":"answer","type":"agent_message","text":"fixture output"}},
            {"type":"turn.completed","usage":{"input_tokens":1,"output_tokens":1}}
        ])+"\n").encode()
        with patch.dict(os.environ,{"CODEX_HOME":str(self.home),"OPENAI_API_KEY":"fixture-no-forward"}), \
             patch.object(a,"read_only_allowance",return_value=True) as pre, \
             patch.object(p,"_run_bounded",return_value=p._Capture(True,"COMPLETED",stream,0,1)) as send:
            result=p.OfficialCLIProvider(self.config).run("owner-approved sample",cwd=self.work,request_id="job")
        pre.assert_called_once();send.assert_called_once()
        env=send.call_args.kwargs["env"];self.assertIs(pre.call_args.args[3],env)
        self.assertEqual(env["CODEX_HOME"],str(self.home));self.assertNotIn("OPENAI_API_KEY",env)
        self.assertEqual(pre.call_args.args[1],self.exe)
        argv,raw=send.call_args.args
        self.assertEqual(argv[0],str(self.exe));self.assertIn('forced_login_method="chatgpt"',argv)
        self.assertIn('model_provider="openai"',argv);self.assertIn("--no-subagents",argv);self.assertIn("project_doc_max_bytes=0",argv)
        self.assertEqual(raw,b"owner-approved sample");self.assertEqual(result.state,p.VERIFIED_OUTPUT)
        self.assertNotIn("fixture-account",str(result.receipt))
    def test_refused_never_dispatch_and_finite_core_readback(self):
        core.init(self.work);core.mode(self.work,"RUNNING")
        job=core.plan(self.work,"task","Local task","general","Synthetic only")
        provider=p.OfficialCLIProvider(self.config)
        with patch.dict(os.environ,{"CODEX_HOME":str(self.home)}), \
             patch.object(a,"read_only_allowance",return_value=False) as pre, \
             patch.object(p,"_run_bounded") as send:
            x=core.provider_work(self.work,"task",job["producer"],expected_revision=0,provider=provider)
            y=core.provider_work(self.work,"task",job["producer"],expected_revision=0,provider=provider)
        self.assertEqual(x["state"],"HOLD_UNKNOWN");self.assertEqual(y["state"],"HOLD_UNKNOWN")
        self.assertNotIn("provider_effect",x);self.assertNotIn("provider_effect",y)
        self.assertTrue(y["duplicate"]);pre.assert_called_once();send.assert_not_called()
        with core._db(self.work) as c:
            receipt=json.loads(c.execute("SELECT receipt FROM provider_claims").fetchone()[0])
        self.assertIs(receipt["adapter_diagnostic"]["launched"],False)
        self.assertEqual(receipt["adapter_diagnostic"]["reason"],"APP_SERVER_ALLOWANCE_REFUSED")
    def test_proven_reserve_refusal_is_distinct_but_never_replayed(self):
        core.init(self.work);core.mode(self.work,"RUNNING")
        job=core.plan(self.work,"proof","Local task","general","Synthetic only")
        provider=p.OfficialCLIProvider(self.config)
        wire=FakeWire(limits(90))
        with patch.dict(os.environ,{"CODEX_HOME":str(self.home)}), patch.object(a,"Wire",return_value=wire) as pre, patch.object(p,"_run_bounded") as send:
            first=core.provider_work(self.work,"proof",job["producer"],expected_revision=0,provider=provider)
            duplicate=core.provider_work(self.work,"proof",job["producer"],expected_revision=0,provider=provider)
        self.assertEqual(first["state"],"NOT_SENT_ALLOWANCE");self.assertEqual(duplicate["state"],"NOT_SENT_ALLOWANCE")
        self.assertTrue(duplicate["duplicate"]);pre.assert_called_once();send.assert_not_called()
        self.assertEqual(core.status(self.work)["provider_claims"],{"NOT_SENT_ALLOWANCE":1})
        with core._db(self.work) as c:
            state,raw=c.execute("SELECT state,receipt FROM provider_claims").fetchone()
        self.assertEqual(state,"HOLD_UNKNOWN")
        self.assertEqual(json.loads(raw)["adapter_diagnostic"]["allowance_refusal_proof"],"OFFICIAL_RESERVE_REFUSED")
        self.assertNotIn("fixture-account",raw)

if __name__=="__main__":unittest.main()
