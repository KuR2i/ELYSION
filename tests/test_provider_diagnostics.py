import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from elysion_dev import core,providers,app_server_provider as a


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.w=Path(self.tmp.name);core.init(self.w);core.mode(self.w,'RUNNING')
        self.job=core.plan(self.w,'trial','Synthetic diagnostic only','general','No external effect')
        self.provider=providers.OfficialCLIProvider(providers.ProviderConfig(kind='codex',executable='fake',executable_sha256='0'*64,workspace_root=str(self.w),isolation_policy='owner-attested-isolated-text',enabled=True))
    def turn(self):return core.provider_work(self.w,'trial',self.job['producer'],expected_revision=0,provider=self.provider)
    def receipt(self):
        with core._db(self.w) as c:
            row=c.execute('SELECT state,receipt FROM provider_claims').fetchone()
            return (row[0],json.loads(row[1])) if row else None
    def test_preflight_reason(self):
        with patch.object(providers.ProviderConfig,'validated',side_effect=ValueError('do-not-store-secret')), patch.object(providers,'_run_bounded') as b:
            self.assertEqual(self.turn()['state'],'HOLD_UNKNOWN'); b.assert_not_called()
            self.assertTrue(self.turn()['duplicate']);b.assert_not_called()
        d=self.receipt()[1]['adapter_diagnostic'];self.assertEqual(d['reason'],'OWNER_CONFIG_OR_PATH_REFUSED');self.assertIs(d['launched'],False);self.assertNotIn('do-not-store-secret',str(d))
    def fake_capture(self, capture):
        with patch.object(a,"read_only_allowance",return_value=True),patch.object(providers.ProviderConfig,'validated',return_value=(self.w/'fake',self.w)),patch.object(providers,'_run_bounded',return_value=capture) as b:
            self.assertEqual(self.turn()['state'],'HOLD_UNKNOWN');self.assertTrue(self.turn()['duplicate']);self.assertEqual(b.call_count,1)
        return self.receipt()[1]['adapter_diagnostic']
    def test_start_failure(self):
        d=self.fake_capture(providers._Capture(False,'EXECUTABLE_START_FAILED',b'',None,2));self.assertEqual(d['reason'],'EXECUTABLE_START_FAILED');self.assertIs(d['launched'],False);self.assertEqual(d['elapsed_ms'],2)
    def test_transport_failure(self):
        d=self.fake_capture(providers._Capture(True,'PROCESS_TIMEOUT',b'never retain raw content',-9,100));self.assertEqual(d['reason'],'PROCESS_TIMEOUT');self.assertEqual(d['exit_code'],-9);self.assertIs(d['launched'],True);self.assertEqual(d['stream_sha'],providers._digest(b'never retain raw content'));self.assertNotIn('never retain',str(self.receipt()))
    def test_parser_failure(self):
        d=self.fake_capture(providers._Capture(True,'COMPLETED',b'not JSON',0,12));self.assertEqual(d['reason'],'UNVERIFIED_OR_TOOL_EVENT');self.assertEqual(d['exit_code'],0)
    def test_stop_prevents_claim(self):
        core.mode(self.w,'STOPPED')
        with patch.object(self.provider,'run') as run,self.assertRaises(core.WorkError):self.turn()
        run.assert_not_called();self.assertIsNone(self.receipt())
    def test_old_receipt_compatibility(self):
        with patch.object(self.provider,'run',return_value=SimpleNamespace(state='HOLD_UNKNOWN_SEND',receipt={'untyped':'secret'})) as run:
            self.turn();old=self.receipt();self.assertTrue(self.turn()['duplicate']);self.assertEqual(run.call_count,1)
        self.assertEqual(old,self.receipt());self.assertEqual(set(old[1]),{'request_id','prompt_sha','output_sha'})
    def test_arbitrary_metadata_not_stored(self):
        def malicious(prompt,*,cwd,request_id):
            return SimpleNamespace(state='HOLD_UNKNOWN_SEND',receipt={'kind':'ELYSION_PROVIDER_TEXT_RECEIPT_V1','request_id':request_id,'prompt_sha':core.digest(prompt),'state':'HOLD_UNKNOWN_SEND','reason':'credential arbitrary','launched':'raw','exit_code':True,'elapsed_ms':10**20,'stream_sha':'secret','raw_stdout':'secret','auth':'secret'})
        with patch.object(self.provider,'run',side_effect=malicious):self.turn()
        self.assertEqual(self.receipt()[1]['adapter_diagnostic'],{'state':'HOLD_UNKNOWN_SEND'})

if __name__=='__main__':unittest.main()
