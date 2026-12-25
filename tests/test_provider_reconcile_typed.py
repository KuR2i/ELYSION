"""Credential-free, no real adapter process: STOP typed receipt reconciliation regression."""
import json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from elysion_dev import core

class VerifiedStoppedTyped(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.w=Path(self.temp.name)
        core.init(self.w);core.mode(self.w,'RUNNING');self.j=core.plan(self.w,'reconcile','Synthetic STOP receipt only');self.calls=0
    def completed(self,provider,*,tamper=False):
        outer=self
        class Fixture:
            def run(self,prompt,*,cwd,request_id):
                outer.calls+=1;core.mode(outer.w,'STOPPED');text='Synthetic local fixture output'
                receipt=dict(kind='ELYSION_PROVIDER_TEXT_RECEIPT_V1',provider=provider,state='VERIFIED_OUTPUT',
                    reason='STRUCTURED_TEXT_TURN_COMPLETED' if provider=='codex' else 'APP_SERVER_TEXT_TURN_COMPLETED',
                    launched=True,elapsed_ms=30,exit_code=0,stream_sha='1'*64,request_id=request_id,
                    prompt_sha=core.digest(prompt),output_sha=core.digest(text))
                if provider=='codex_app_server':receipt['protocol_diagnostic']={k:True for k in ('turn_sent','isolation_confirmed','same_account','included_plus','thread_started','turn_started','turn_completed','process_closed','remote_control_disabled','model_catalog_matched')}
                return SimpleNamespace(state='VERIFIED_OUTPUT',text=text,receipt=receipt)
        self.assertEqual(core.provider_work(self.w,'reconcile',self.j['producer'],expected_revision=0,provider=Fixture())['state'],'VERIFIED_STOPPED')
        if tamper:
            # Corruption in the disposable fixture only; never mutate an actual receipt.
            with core._db(self.w,writing=True) as c:
                raw=c.execute('SELECT receipt FROM provider_claims').fetchone()[0];r=json.loads(raw);r['adapter_diagnostic']['unapproved_extra']='invalid';c.execute('UPDATE provider_claims SET receipt=?',(core.wire(r),))
        core.mode(self.w,'RUNNING')
        if tamper:
            with self.assertRaises(core.WorkError):core.provider_reconcile(self.w,'reconcile',self.j['producer'],1)
        else:
            result=core.provider_reconcile(self.w,'reconcile',self.j['producer'],1);self.assertEqual((result['state'],result['adapter_calls']),('REVIEW',0))
            self.assertEqual(core.queue(self.w)['jobs'][0]['state'],'REVIEW')
        self.assertEqual(self.calls,1)
    def test_codex_typed_success_readback(self):self.completed('codex')
    def test_app_server_typed_success_readback(self):self.completed('codex_app_server')
    def test_invalid_diagnostic_remains_held(self):self.completed('codex',tamper=True)

if __name__=='__main__':unittest.main()
