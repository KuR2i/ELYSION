import unittest,tempfile,sqlite3,hashlib
from pathlib import Path
from unittest.mock import patch
from elysion_dev import core,cli,providers
from types import SimpleNamespace
class TestBYOM(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.w=Path(self.tmp.name)
        core.init(self.w);core.mode(self.w,'RUNNING')
        self.j=core.plan(self.w,'test','Synthetic report','general','Synthetic data only')
        self.p=providers.OfficialCLIProvider(providers.ProviderConfig(kind='codex',executable='fake',executable_sha256='0'*64,workspace_root=str(self.w),isolation_policy='owner-attested-isolated-text',enabled=True))
        self.calls=0
    def invoke(self,*args):
        return cli.run(cli.parser().parse_args(['--workspace',str(self.w),*map(str,args)]))
    def turn(self):
        return self.invoke('work','test','--actor',self.j['producer'],'--expected-revision',0,'--provider-turn')
    def call(self,prompt,*,cwd,request_id):
        self.calls+=1
        assert cwd==self.w
        assert 'Synthetic data only' in prompt
        return SimpleNamespace(state='VERIFIED_OUTPUT',text='Synthetic reviewed draft',receipt={'request_id':request_id,'prompt_sha':core.digest(prompt),'output_sha':core.digest('Synthetic reviewed draft')})
    def scope(self):
        return patch.object(providers,'config_from_env',return_value=self.p),patch.object(providers.ProviderConfig,'validated',return_value=(self.w/'fake',self.w))
    def count_claims(self):
        with core._db(self.w) as c:return c.execute('SELECT count(*) FROM provider_claims').fetchone()[0]
    def test_disabled_no_claim(self):
        with patch.object(providers,'config_from_env',return_value=providers.DisabledProvider()),self.assertRaises(core.WorkError): self.turn()
        self.assertEqual(self.count_claims(),0)
    def test_bad_config_no_claim(self):
        with patch.object(providers,'config_from_env',return_value=self.p),patch.object(providers.ProviderConfig,'validated',side_effect=ValueError('bad pin')),self.assertRaises(ValueError): self.turn()
        self.assertEqual(self.count_claims(),0)
    def test_wrong_root_no_claim(self):
        with patch.object(providers,'config_from_env',return_value=self.p),patch.object(providers.ProviderConfig,'validated',return_value=(self.w/'fake',self.w.parent)),self.assertRaises(core.WorkError): self.turn()
        self.assertEqual(self.count_claims(),0)
    def test_success_review_and_no_replay(self):
        a,b=self.scope()
        with a,b,patch.object(self.p,'run',side_effect=self.call):
            self.assertEqual(self.turn()['state'],'VERIFIED')
            self.assertTrue(self.turn()['duplicate'])
        self.assertEqual(self.calls,1)
        r=self.invoke('artifact','test')
        with self.assertRaises(core.WorkError):self.invoke('review','test','--actor',self.j['producer'],'--revision',1,'--sha',r['artifact_sha'],'--decision','PASS','--reason','wrong role')
        self.invoke('review','test','--actor',self.j['reviewer'],'--revision',1,'--sha',r['artifact_sha'],'--decision','PASS','--reason','synthetic independent review')
        self.assertEqual(self.invoke('receipt','test')['decision'],'PASS')
    def test_unknown_no_replay(self):
        a,b=self.scope()
        with a,b,patch.object(self.p,'run',return_value=SimpleNamespace(state='HOLD_UNKNOWN_SEND')) as f:
            self.assertEqual(self.turn()['state'],'HOLD_UNKNOWN');self.assertTrue(self.turn()['duplicate']);self.assertEqual(f.call_count,1)
        with self.assertRaises(core.WorkError):self.invoke('work','test','--actor',self.j['producer'],'--expected-revision',0,'--offline-draft')
    def test_verified_stopped_reconcile(self):
        def stop(prompt,**kw):
            core.mode(self.w,'STOPPED')
            return self.call(prompt,**kw)
        a,b=self.scope()
        with a,b,patch.object(self.p,'run',side_effect=stop):
            self.assertEqual(self.turn()['state'],'VERIFIED_STOPPED')
        with self.assertRaises(core.WorkError): self.invoke('provider-reconcile','test','--actor',self.j['producer'],'--revision',1)
        core.mode(self.w,'RUNNING')
        self.assertEqual(self.invoke('provider-reconcile','test','--actor',self.j['producer'],'--revision',1)['adapter_calls'],0)
        self.assertEqual(self.calls,1)
    def test_context_options_do_not_grant_provider_authority(self):
        with patch.object(providers,'config_from_env',return_value=providers.DisabledProvider()) as p:
            for option in ('--knowledge-query','--experience-key'):
                with self.assertRaises(core.WorkError): self.invoke('work','test','--actor',self.j['producer'],'--expected-revision',0,'--provider-turn',option,'test')
            self.assertEqual(p.call_count,2);self.assertEqual(self.count_claims(),0)
if __name__=='__main__':unittest.main()
