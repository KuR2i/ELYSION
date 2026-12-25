"""Integrated synthetic foreground workflow; no actual login or HTTP."""
import hashlib,json,os,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from elysion_dev import core,siwc_responses as direct
from elysion_dev.siwc_auth import AuthHold,Attempt,session_from_response
from elysion_dev.siwc_store import Store
from elysion_dev.siwc_cli import run_foreground
from test_siwc_auth_store import Base,AVAILABLE,CLIENT
from test_siwc_responses import MockTransport,MODEL,TEXT

@unittest.skipUnless(AVAILABLE and os.name=="posix","optional local SIWC test dependencies")
class Integrated(unittest.TestCase):
    @classmethod
    def setUpClass(cls):Base.setUpClass()
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);root=Path(self.temp.name)
        self.workspace=root/"work";self.workspace.mkdir();core.init(self.workspace);core.mode(self.workspace,"RUNNING")
        self.job=core.plan(self.workspace,"fixture","Synthetic stock check","general","No external action")
        sp=root/"credential";sp.mkdir(mode=0o700);self.store=Store(sp,self.workspace,local_owner_controlled=True);self.host=self.store.host_id()
        self.fixture=Base();self.a=Attempt(self.host,1455);self.keys=Base.keys
        self.proof=session_from_response(self.fixture.token(self.a.nonce),self.keys,CLIENT,self.host,nonce=self.a.nonce)
        self.account=self.store.commit_login(self.proof);self.t=MockTransport();self.confirmed=[]
        outer=self
        class H:
            def keys(self):return outer.keys
            def revoke(self,*_):pass
        self.http=H()
    def confirm(self,*args):self.confirmed.append(args[1])
    def run_task(self,*,factory=None,confirm=None,cap=90,reserve=10):
        return run_foreground(self.store,self.workspace,"fixture",self.job["producer"],0,self.account,MODEL,cap,reserve,"c"*64,
                              owner_confirm=confirm or self.confirm,transport_factory=factory or (lambda _:self.t),auth_http=self.http)
    def receipt(self):
        with core._db(self.workspace) as c:
            row=c.execute("SELECT state,receipt FROM provider_claims WHERE key='fixture'").fetchone()
        return (row[0],json.loads(row[1])) if row else None
    def test_exact_one_artifact_and_finite_receipt(self):
        r=self.run_task();self.assertEqual(r["state"],"VERIFIED")
        self.assertEqual([x[0] for x in self.t.calls],["GET","POST"])
        state,audit=self.receipt();self.assertTrue(audit["siwc_send_admitted"]);d=audit["adapter_diagnostic"]["siwc_diagnostic"]
        self.assertTrue(d["catalog_checked"] and d["post_attempted"] and d["completed"]);self.assertEqual(d["usage"]["total_tokens"],16)
        self.assertNotIn("fixture-refresh",json.dumps(audit));self.assertNotIn(self.account,json.dumps(audit))
        self.assertEqual(audit["output_sha"],hashlib.sha256(TEXT.encode()).hexdigest())
        with self.assertRaises(AuthHold):self.run_task()
        self.assertEqual(len(self.t.calls),2)
    def test_cap_or_declined_no_effect(self):
        with self.assertRaises(AuthHold):self.run_task(cap=100)
        with self.assertRaises(AuthHold):self.run_task(reserve=0)
        def refuse(*_):raise AuthHold("OWNER_DECLINED")
        with self.assertRaises(AuthHold):self.run_task(confirm=refuse)
        self.assertFalse(self.t.calls);self.assertIsNone(self.receipt())
    def test_signout_before_catalog(self):
        def factory(_):
            self.store.revoke(self.account,self.http);return self.t
        r=self.run_task(factory=factory);self.assertEqual(r["state"],"HOLD_UNKNOWN")
        self.assertFalse(self.t.calls);self.assertNotIn("siwc_send_admitted",self.receipt()[1])
    def test_stop_after_catalog(self):
        old=direct._catalog
        def stop(*args):
            result=old(*args);core.mode(self.workspace,"STOPPED");return result
        with patch.object(direct,"_catalog",stop):r=self.run_task()
        self.assertEqual(r["state"],"HOLD_UNKNOWN");self.assertEqual([x[0] for x in self.t.calls],["GET"])
        self.assertNotIn("siwc_send_admitted",self.receipt()[1])
    def test_signout_after_catalog(self):
        old=direct._catalog
        def revoke(*args):
            result=old(*args);self.store.revoke(self.account,self.http);return result
        with patch.object(direct,"_catalog",revoke):r=self.run_task()
        self.assertEqual(r["state"],"HOLD_UNKNOWN");self.assertEqual([x[0] for x in self.t.calls],["GET"])
        self.assertNotIn("siwc_send_admitted",self.receipt()[1])
    def test_generation_change_after_catalog(self):
        old=direct._catalog
        def reauth(*args):
            result=old(*args);a=Attempt(self.host,1455,CLIENT,"fixture-subject")
            proof=session_from_response(self.fixture.token(a.nonce,refresh="fixture-refresh-2"),self.keys,CLIENT,self.host,nonce=a.nonce)
            self.store.commit_login(proof,expected_account=self.account);return result
        with patch.object(direct,"_catalog",reauth):r=self.run_task()
        self.assertEqual(r["state"],"HOLD_UNKNOWN");self.assertEqual([x[0] for x in self.t.calls],["GET"])
        self.assertNotIn("siwc_send_admitted",self.receipt()[1])
    def test_stop_after_admission_preserves_verified(self):
        old=self.t.request
        def stop_on_post(method,*args):
            if method=="POST":core.mode(self.workspace,"STOPPED")
            return old(method,*args)
        self.t.request=stop_on_post
        r=self.run_task();self.assertEqual(r["state"],"VERIFIED_STOPPED");self.assertTrue(self.receipt()[1]["siwc_send_admitted"])
        core.mode(self.workspace,"RUNNING")
        q=core.provider_reconcile(self.workspace,"fixture",self.job["producer"],1)
        self.assertEqual(q["state"],"REVIEW");self.assertEqual(q["adapter_calls"],0);self.assertEqual(len(self.t.calls),2)
if __name__=="__main__":unittest.main()
