"""Synthetic credentials exclusively, no real OAuth connection or inference."""
import base64,hashlib,json,os,tempfile,threading,time,unittest,uuid
from pathlib import Path
from urllib.parse import urlencode
from unittest.mock import patch
from types import SimpleNamespace
try:
    import httpx,jwt
    from cryptography.hazmat.primitives.asymmetric import rsa
    AVAILABLE=True
except ImportError: AVAILABLE=False
from elysion_dev.siwc_auth import (Attempt,AuthHTTP,AuthHold,SCOPES,ISSUER,RESOURCE,DISCOVERY,JWKS,TOKEN,REVOKE,AUTH,session_from_response,complete_login,binding,_verified_record,absolute_deadline,LocalCallback)
from elysion_dev.siwc_store import Store
CLIENT="oaiapp_fixture";SUB="fixture-subject"
def host():return "urn:uuid:"+str(uuid.uuid4())
@unittest.skipUnless(AVAILABLE,"optional SIWC libraries unavailable")
class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        cls.jwk=json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(cls.key.public_key()));cls.jwk.update(kid="fixture",use="sig",alg="RS256")
        cls.keys={"keys":[cls.jwk]}
    def token(self,nonce=None,*,sub=SUB,client=CLIENT,refresh="fixture-refresh-1",edit=None):
        now=int(time.time())
        ac=dict(iss=ISSUER,aud=RESOURCE,sub=sub,client_id=client,scope=" ".join(SCOPES),iat=now,nbf=now,exp=now+600,jti="fixture-jti")
        ic=dict(iss=ISSUER,aud=client,sub=sub,exp=now+600)
        if nonce:ic["nonce"]=nonce
        if edit:edit(ac,ic)
        sign=lambda d:jwt.encode(d,self.key,algorithm="RS256",headers={"kid":"fixture"})
        return dict(access_token=sign(ac),refresh_token=refresh,id_token=sign(ic),token_type="Bearer",scope=" ".join(SCOPES),expires_in=600)
    def attempt(self):return Attempt(host(),1455)
    def callback(self,a,**change):
        p=dict(state=a.state,code="fixture-code",client_id=CLIENT,iss=ISSUER);p.update(change)
        return a.consume("/auth/callback?"+urlencode(p),"127.0.0.1:1455")
    def test_pkce_and_binding(self):
        a=self.attempt();url=a.url();f=self.callback(a)
        challenge=base64.urlsafe_b64encode(hashlib.sha256(f["code_verifier"].encode()).digest()).decode().rstrip("=")
        self.assertIn(challenge,url);self.assertEqual(f["redirect_uri"],a.redirect);self.assertEqual(f["resource"],RESOURCE);self.assertNotIn("client_secret",f)
    def test_drift_and_replay(self):
        for change in ({"state":"wrong"},{"iss":"https://invalid.example"},{"client_id":"dynamic_agent_client"},{"error":"access_denied"}):
            a=self.attempt()
            with self.assertRaises(AuthHold):self.callback(a,**change)
            with self.assertRaises(AuthHold):self.callback(a)
    def test_duplicate_fields(self):
        a=self.attempt()
        with self.assertRaises(AuthHold):a.consume("/auth/callback?state="+a.state+"&state="+a.state,"127.0.0.1:1455")
    def test_returning_wrong_client(self):
        a=Attempt(host(),1455,"oaiapp_other",SUB)
        with self.assertRaises(AuthHold):self.callback(a)
    def test_wrong_host_path(self):
        for t,h in (("/auth/callback","localhost:1455"),("/else","127.0.0.1:1455"),("http://127.0.0.1:1455/auth/callback","127.0.0.1:1455")):
            a=self.attempt()
            with self.assertRaises(AuthHold):a.consume(t,h)
    def test_valid_jwt(self):
        a=self.attempt();r=session_from_response(self.token(a.nonce),self.keys,CLIENT,a.host_id,nonce=a.nonce);self.assertEqual(_verified_record(r)["account_binding"],binding(CLIENT,SUB))
    def test_invalid_claims(self):
        variants=[lambda a,i:i.update(nonce="wrong"),lambda a,i:i.update(aud="bad"),lambda a,i:i.update(iss="bad"),
                  lambda a,i:i.update(exp=1),lambda a,i:a.update(client_id="oaiapp_other"),lambda a,i:a.update(sub="other"),
                  lambda a,i:a.update(aud="bad"),lambda a,i:a.update(scope="openid")]
        for edit in variants:
            a=self.attempt()
            with self.assertRaises(AuthHold):session_from_response(self.token(a.nonce,edit=edit),self.keys,CLIENT,a.host_id,nonce=a.nonce)
    def test_invalid_key(self):
        a=self.attempt()
        for keys in ({"keys":[]},{"keys":[self.jwk,self.jwk]},{"keys":[{**self.jwk,"kid":"other"}]}):
            with self.assertRaises(AuthHold):session_from_response(self.token(a.nonce),keys,CLIENT,a.host_id,nonce=a.nonce)
    def test_token_scope_no_fallback(self):
        a=self.attempt();r=self.token(a.nonce);r["scope"]="openid"
        with self.assertRaises(AuthHold):session_from_response(r,self.keys,CLIENT,a.host_id,nonce=a.nonce)
    def test_azp_and_at_hash_and_time_shape(self):
        for edit in (lambda a,i:i.update(azp="bad"),lambda a,i:i.update(at_hash="wrong"),lambda a,i:a.update(iat=str(a["iat"])),lambda a,i:a.update(nbf=True),lambda a,i:a.update(aud=[RESOURCE,"other"])):
            a=self.attempt()
            with self.assertRaises(AuthHold):session_from_response(self.token(a.nonce,edit=edit),self.keys,CLIENT,a.host_id,nonce=a.nonce)
    @unittest.skipUnless(os.name=="posix","POSIX timer")
    def test_absolute_deadline(self):
        start=time.monotonic()
        with self.assertRaises(AuthHold):
            with absolute_deadline(.05):time.sleep(5)
        self.assertLess(time.monotonic()-start,1)
    @unittest.skipUnless(os.name=="posix","POSIX timer")
    def test_http_slow_deadline(self):
        def fake(req):time.sleep(5);return httpx.Response(200,stream=httpx.ByteStream(b"{}"))
        h=AuthHTTP(transport=httpx.MockTransport(fake));start=time.monotonic()
        with patch("elysion_dev.siwc_auth.absolute_deadline",lambda _:absolute_deadline(.05)),self.assertRaises(AuthHold):h.keys()
        self.assertLess(time.monotonic()-start,1)
    def test_grant_shape_refused(self):
        calls=[]
        h=AuthHTTP(transport=httpx.MockTransport(lambda r:(calls.append(1),httpx.Response(200))[1]))
        with self.assertRaises(AuthHold):h.exchange({"grant_type":"password","client_id":CLIENT,"resource":RESOURCE})
        self.assertFalse(calls)
    def test_transport_default_off(self):
        with self.assertRaises(AuthHold):AuthHTTP()
    def test_mock_endpoints(self):
        calls=[]
        def fake(req):
            calls.append((req.method,str(req.url)))
            data={DISCOVERY:dict(issuer=ISSUER,authorization_endpoint=AUTH,token_endpoint=TOKEN,jwks_uri=JWKS,revocation_endpoint=REVOKE,id_token_signing_alg_values_supported=["RS256"],code_challenge_methods_supported=["S256"]),JWKS:self.keys}[str(req.url)]
            return httpx.Response(200,stream=httpx.ByteStream(json.dumps(data).encode()))
        http=AuthHTTP(transport=httpx.MockTransport(fake));self.assertEqual(http.keys(),self.keys);self.assertEqual(calls,[("GET",DISCOVERY),("GET",JWKS)])
        with self.assertRaises(AuthHold):http._call("GET","https://invalid.example")
    def test_redirect_refused_no_fallback(self):
        calls=[]
        def fake(req):calls.append(req.url);return httpx.Response(302,headers={"Location":"https://invalid.example"},stream=httpx.ByteStream(b""))
        h=AuthHTTP(transport=httpx.MockTransport(fake))
        with self.assertRaises(AuthHold):h.keys()
        self.assertEqual(len(calls),1)

@unittest.skipUnless(AVAILABLE and os.name=="posix","local POSIX protected store required")
class Storage(Base):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name);self.workspace=self.root/"work";self.workspace.mkdir();self.storepath=self.root/"credentials";self.storepath.mkdir(mode=0o700)
        self.store=Store(self.storepath,self.workspace,local_owner_controlled=True);self.hid=self.store.host_id();self.a=Attempt(self.hid,1455)
        proof=session_from_response(self.token(self.a.nonce),self.keys,CLIENT,self.hid,nonce=self.a.nonce)
        self.rec=_verified_record(proof);self.account=self.store.commit_login(proof)
    def test_roundtrip_modes_and_separation(self):
        self.assertEqual(self.store.host_id(),self.hid);self.assertEqual(self.store._session_record(self.account)["access_token"],self.rec["access_token"])
        self.assertFalse(list(self.workspace.iterdir()))
        for p in self.storepath.iterdir():self.assertEqual(p.stat().st_mode&0o777,0o600)
        with self.assertRaises(AuthHold):Store(self.workspace,self.workspace,local_owner_controlled=True)
        with self.assertRaises(AuthHold):Store(self.storepath,self.workspace)
    def test_unvalidated_session_and_stored_drift(self):
        with self.assertRaises(AuthHold):self.store.commit_login(self.rec)
        with self.store.locked():self.store._write(self.account+".json",dict(self.rec,extra="unexpected"))
        with self.assertRaises(AuthHold):self.store._session_record(self.account)
    def test_permissions_and_hardlink(self):
        path=self.storepath/(self.account+".json")
        path.chmod(0o644)
        with self.assertRaises(AuthHold):self.store._session_record(self.account)
        path.chmod(0o600);os.link(path,self.root/"other")
        with self.assertRaises(AuthHold):self.store._session_record(self.account)
    def test_symlink(self):
        path=self.storepath/(self.account+".json");path.unlink();path.symlink_to(self.storepath/"host.json")
        with self.assertRaises((AuthHold,OSError)):self.store._session_record(self.account)
    def expire(self):
        r=dict(self.rec,expires_at=int(time.time())-1)
        with self.store.locked():self.store._write(self.account+".json",r)
    def test_refresh_serialized(self):
        self.expire();calls=[];outer=self
        class H:
            def keys(self):return outer.keys
            def exchange(self,f):calls.append(f["grant_type"]);time.sleep(.03);return outer.token(refresh="fixture-refresh-2")
        out=[];ts=[threading.Thread(target=lambda:out.append(self.store._session_record(self.account,http=H())["refresh_token"])) for _ in range(4)]
        for t in ts:t.start()
        for t in ts:t.join()
        self.assertEqual(calls,["refresh_token"]);self.assertEqual(out,["fixture-refresh-2"]*4)
    def test_unknown_refresh_no_replay(self):
        self.expire();calls=[];outer=self
        class H:
            def keys(self):return outer.keys
            def exchange(self,f):calls.append(1);raise AuthHold("AUTH_TRANSPORT_UNKNOWN")
        for _ in range(2):
            with self.assertRaises(AuthHold):self.store._session_record(self.account,http=H())
        self.assertEqual(calls,[1]);self.assertNotIn("refresh_token",self.store._read(self.account+".json"))
    def admission(self):
        r=self.store._session_record(self.account);now=int(time.time())
        session=SimpleNamespace(account_binding=self.account,generation=r["generation"],access_token=r["access_token"],expires_at=r["expires_at"])
        rec=dict(account_binding=self.account,model="fixture-model",prompt_sha="1"*64,workspace_key_sha="2"*64,runtime_sha="3"*64,generation=r["generation"],
                 issued_at=now,expires_at=now+60,owner_attested=True,included_only=True,credit_use_off=True,auto_purchase_off=True,app_weekly_cap_percent=90,reserve_percent=10,reserve_verified=True)
        self.store.reserve_admission(rec);return session,rec
    def test_admission_consumed_and_signout_drift(self):
        session,rec=self.admission()
        with self.assertRaises(AuthHold):self.store.reserve_admission(rec)
        with self.store.sending_session(session,rec):pass
        class H:
            def revoke(self,*_):pass
        self.store.revoke(self.account,H())
        with self.assertRaises(AuthHold):
            with self.store.sending_session(session,rec):self.fail("stale session admitted")
    def test_reauth_generation_drift(self):
        session,rec=self.admission()
        a=Attempt(self.hid,1455,CLIENT,SUB)
        proof=session_from_response(self.token(a.nonce,refresh="fixture-refresh-2"),self.keys,CLIENT,self.hid,nonce=a.nonce)
        self.store.commit_login(proof,expected_account=self.account)
        with self.assertRaises(AuthHold):
            with self.store.sending_session(session,rec):self.fail("stale generation admitted")
    def test_send_guard_serializes_signout(self):
        session,rec=self.admission()
        actions=[];started=threading.Event();finished=threading.Event()
        class H:
            def revoke(self,*_):actions.append("revoke")
        def revoke():started.set();self.store.revoke(self.account,H());finished.set()
        with self.store.sending_session(session,rec):
            t=threading.Thread(target=revoke);t.start();started.wait(1)
            self.assertFalse(finished.wait(.1));self.assertEqual(actions,[])
        t.join(2);self.assertTrue(finished.is_set());self.assertEqual(actions,["revoke"])
    def test_revoke_success_or_unknown_local_deny(self):
        class H:
            def revoke(self,*_):raise AuthHold("AUTH_TRANSPORT_UNKNOWN")
        with self.assertRaises(AuthHold):self.store.revoke(self.account,H())
        self.assertEqual(self.store.status(self.account),"REVOKE_UNKNOWN")
        with self.assertRaises(AuthHold):self.store._session_record(self.account)
        self.assertNotIn("access_token",self.store._read(self.account+".json"))
    def test_revoke_confirmed(self):
        class H:
            def revoke(self,*_):pass
        self.assertEqual(self.store.revoke(self.account,H()),"SIGNED_OUT");self.assertNotIn("refresh_token",self.store._read(self.account+".json"))
    def test_code_exchange_exact_once(self):
        a=Attempt(self.hid,1455,CLIENT,SUB);f=self.callback(a);calls=[];outer=self
        class H:
            def keys(self):return outer.keys
            def exchange(self,x):calls.append(x["grant_type"]);return outer.token(a.nonce)
        self.assertEqual(complete_login(a,f,H(),self.store,expected_account=self.account),self.account)
        with self.assertRaises(AuthHold):complete_login(a,f,H(),self.store,expected_account=self.account)
        self.assertEqual(calls,["authorization_code"])
if __name__=="__main__":unittest.main()
