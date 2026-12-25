"""Synthetic foreground renewal. No actual filesystem credentials, OAuth, HTTP or model."""
import copy
import pathlib
import threading
import time
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch
from elysion_dev import siwc_store as s, siwc_cli as cli
from elysion_dev.siwc_auth import AuthHold, RESOURCE

A="a"*64
TOKEN="synthetic-access-fixture"
REFRESH="synthetic-rotation-fixture"
NEW="synthetic-access-replacement"
NOW=1000

def active(exp=NOW+300, earliest=None):
    return dict(state="ACTIVE",issuer="fixture",client_id="oaiapp_fixture",subject="fixture-subject",host_id="fixture-host",account_binding=A,generation=1,
                id_token="fixture-id",access_token=TOKEN,refresh_token=REFRESH,scopes=sorted(s.SCOPES),expires_at=exp,earliest_refresh_at=earliest,saved_at=NOW-100)

class MemoryStore(s.Store):
    """Actual Store renewal/admission entrypoint on a locked synthetic record only."""
    def __init__(self,record):
        self.record=copy.deepcopy(record);self.mutex=threading.RLock();self.writes=[]
    @contextmanager
    def locked(self):
        with self.mutex:yield
    def _name(self,account):
        self.assert_binding(account);return account+".json"
    @staticmethod
    def assert_binding(account):
        if account!=A:raise AuthHold("IDENTITY_REFUSED")
    def _read(self,name):
        if name!=A+".json":raise AssertionError(name)
        return copy.deepcopy(self.record)
    def _write(self,name,r):
        if name!=A+".json":raise AssertionError(name)
        self.record=copy.deepcopy(r);self.writes.append(copy.deepcopy(r))
    def _validate(self,r,account):
        self.assert_binding(account)
        if r["account_binding"]!=account or r["client_id"]!="oaiapp_fixture" or r["subject"]!="fixture-subject" or r["host_id"]!="fixture-host":
            raise AuthHold("STORE_IDENTITY_REFUSED")
        return r

class HTTP:
    def __init__(self,store,*,failure=None,new_exp=NOW+300,drift=False):
        self.store=store;self.failure=failure;self.new_exp=new_exp;self.drift=drift;self.exchanges=[];self.reads=0;self.revokes=0
    def keys(self):
        self.reads+=1;return {"fixture":"keys"}
    def exchange(self,f):
        assert self.store.record["state"]=="REFRESH_UNKNOWN"
        assert not any(k in self.store.record for k in ("access_token","refresh_token","id_token"))
        assert f==dict(grant_type="refresh_token",client_id="oaiapp_fixture",refresh_token=REFRESH,resource=RESOURCE)
        self.exchanges.append(f.copy())
        if self.failure:raise AuthHold(self.failure)
        n=active(self.new_exp);n.update(access_token=NEW,refresh_token="fixture-replacement",generation=2)
        if self.drift:n["subject"]="wrong-fixture"
        return n
    def revoke(self,*args):
        self.revokes+=1

def jwt(token,keys,audience,required):
    if token not in (TOKEN,NEW):raise AssertionError("unexpected synthetic fixture")
    return dict(sub="fixture-subject",client_id="oaiapp_fixture",scope=" ".join(sorted(s.SCOPES)),exp=NOW+3600)

class Renewal(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        patch.object(s.time,"time",return_value=NOW).start()
        patch.object(s,"session_from_response",side_effect=lambda result,*a,**kw:result).start()
        patch.object(s,"_verified_record",side_effect=lambda r:r).start()
        patch.object(s,"jwt_claims",side_effect=jwt).start()
    def test_fresh_zero_refresh(self):
        st=MemoryStore(active(NOW+61));h=HTTP(st)
        view=st.get_session_view(A,http=h,renew_if_needed=True)
        self.assertEqual(view.generation,1);self.assertEqual(h.exchanges,[]);self.assertEqual(st.writes,[])
    def test_default_low_level_cannot_auto_refresh(self):
        st=MemoryStore(active(NOW+60));h=HTTP(st)
        with self.assertRaisesRegex(AuthHold,"^REFRESH_REQUIRED$"):st.get_session_view(A,http=h)
        self.assertFalse(h.exchanges or h.reads or st.writes)
    def test_expired_foreground_rotates_once(self):
        st=MemoryStore(active(NOW-1));h=HTTP(st)
        v=st.get_session_view(A,http=h,renew_if_needed=True)
        self.assertEqual(v.generation,2);self.assertEqual(v.account_binding,A);self.assertEqual(v.access_token,NEW)
        self.assertEqual(len(h.exchanges),1);self.assertEqual([x["state"] for x in st.writes],["REFRESH_UNKNOWN","ACTIVE"])
        self.assertEqual(st.get_session_view(A,http=h,renew_if_needed=True).generation,2);self.assertEqual(len(h.exchanges),1)
    def test_concurrent_renewal_one_exchange(self):
        st=MemoryStore(active(NOW+60));h=HTTP(st);out=[];errors=[]
        def call():
            try:out.append(st.get_session_view(A,http=h,renew_if_needed=True).generation)
            except Exception as e:errors.append(type(e).__name__)
        ts=[threading.Thread(target=call) for _ in range(5)]
        for t in ts:t.start()
        for t in ts:t.join()
        self.assertEqual(errors,[]);self.assertEqual(out,[2]*5);self.assertEqual(len(h.exchanges),1)
    def test_provider_earliest_refresh_preserved(self):
        st=MemoryStore(active(NOW+55,earliest=NOW+10));h=HTTP(st)
        with self.assertRaisesRegex(AuthHold,"^REFRESH_TOO_EARLY$"):st.get_session_view(A,http=h,renew_if_needed=True)
        self.assertFalse(h.exchanges or h.reads or st.writes)
    def test_unknown_no_replay(self):
        st=MemoryStore(active(NOW-1));h=HTTP(st,failure="AUTH_TRANSPORT_UNKNOWN")
        with self.assertRaisesRegex(AuthHold,"AUTH_TRANSPORT_UNKNOWN"):st.get_session_view(A,http=h,renew_if_needed=True)
        with self.assertRaisesRegex(AuthHold,"SESSION_HELD"):st.get_session_view(A,http=h,renew_if_needed=True)
        self.assertEqual(len(h.exchanges),1);self.assertEqual(st.record["state"],"REFRESH_UNKNOWN");self.assertNotIn("refresh_token",st.record)
    def test_terminal_refresh_invalid_clears(self):
        st=MemoryStore(active(NOW-1));h=HTTP(st,failure="TERMINAL_SESSION_INVALID")
        with self.assertRaisesRegex(AuthHold,"TERMINAL_SESSION_INVALID"):st.get_session_view(A,http=h,renew_if_needed=True)
        with self.assertRaisesRegex(AuthHold,"SESSION_HELD"):st.get_session_view(A,http=h,renew_if_needed=True)
        self.assertEqual(len(h.exchanges),1);self.assertEqual(st.record["state"],"SESSION_INVALID");self.assertNotIn("access_token",st.record)
    def test_signout_stops_renewal(self):
        st=MemoryStore(active(NOW-1));h=HTTP(st);st.revoke(A,h)
        self.assertEqual(h.revokes,1);self.assertEqual(st.record["state"],"SIGNED_OUT")
        with self.assertRaisesRegex(AuthHold,"SESSION_HELD"):st.get_session_view(A,http=h,renew_if_needed=True)
        self.assertFalse(h.exchanges)
    def test_wrong_identity_after_rotation_never_admitted(self):
        st=MemoryStore(active(NOW-1));h=HTTP(st,drift=True)
        with self.assertRaisesRegex(AuthHold,"STORE_IDENTITY_REFUSED"):st.get_session_view(A,http=h,renew_if_needed=True)
        with self.assertRaisesRegex(AuthHold,"SESSION_HELD"):st.get_session_view(A,http=h,renew_if_needed=True)
        self.assertEqual(len(h.exchanges),1);self.assertEqual(st.record["state"],"REFRESH_UNKNOWN")
    def test_short_replacement_holds_no_second_exchange(self):
        st=MemoryStore(active(NOW-1));h=HTTP(st,new_exp=NOW+60)
        with self.assertRaisesRegex(AuthHold,"REFRESH_REQUIRED"):st.get_session_view(A,http=h,renew_if_needed=True)
        self.assertEqual(len(h.exchanges),1);self.assertEqual(st.record["generation"],2)
    def test_exact_boolean_required(self):
        st=MemoryStore(active(NOW-1));h=HTTP(st)
        with self.assertRaisesRegex(AuthHold,"RENEWAL_SCOPE_REFUSED"):st.get_session_view(A,http=h,renew_if_needed=1)
        self.assertFalse(h.exchanges or h.reads or st.writes)

class Foreground(unittest.TestCase):
    def test_valid_job_consent_renewal_admission_order(self):
        events=[]
        def prepare(*a):events.append("job");return "synthetic prompt"
        def confirm(*a):events.append("owner")
        class Fake:
            def get_session_view(self,account,*,http,renew_if_needed=False):
                self.asserted=(account==A and renew_if_needed is True);events.append("renew");return SimpleNamespace(generation=2,expires_at=NOW+300)
            def reserve_admission(self,x):
                events.append("admit");assert x["generation"]==2;raise AuthHold("FIXTURE_STOP_BEFORE_PROVIDER")
        fs=Fake()
        with patch.object(cli,"prepared_prompt",side_effect=prepare),patch.object(cli.time,"time",return_value=NOW):
            with self.assertRaisesRegex(AuthHold,"FIXTURE_STOP_BEFORE_PROVIDER"):
                cli.run_foreground(fs,pathlib.Path(__file__).parent,"fixture","planner",0,A,"fixture-model",90,10,"c"*64,owner_confirm=confirm,transport_factory=lambda *_:self.fail("model"),auth_http=object())
        self.assertTrue(fs.asserted);self.assertEqual(events,["job","owner","renew","job","admit"])
    def test_declined_and_invalid_job_no_renewal(self):
        class Fake:
            def get_session_view(self,*a,**kw):raise AssertionError("must not authenticate")
        for invalid in (False,True):
            def prepare(*a):
                if invalid:raise AuthHold("WORK_CHECKPOINT_REFUSED")
                return "synthetic prompt"
            def confirm(*a):raise AuthHold("OWNER_DECLINED")
            with patch.object(cli,"prepared_prompt",side_effect=prepare):
                with self.assertRaises(AuthHold):
                    cli.run_foreground(Fake(),pathlib.Path(__file__).parent,"fixture","planner",0,A,"fixture-model",90,10,"c"*64,owner_confirm=confirm,transport_factory=lambda *_:self.fail("model"),auth_http=object())
    def test_job_drift_after_renewal_no_admission(self):
        class Fake:
            def get_session_view(self,*a,**kw):return SimpleNamespace(generation=2,expires_at=NOW+300)
            def reserve_admission(self,*a):raise AssertionError("must not admit drift")
        with patch.object(cli,"prepared_prompt",side_effect=["synthetic prompt","drift"]):
            with self.assertRaisesRegex(AuthHold,"WORK_CHECKPOINT_REFUSED"):
                cli.run_foreground(Fake(),pathlib.Path(__file__).parent,"fixture","planner",0,A,"fixture-model",90,10,"c"*64,owner_confirm=lambda *_:None,transport_factory=lambda *_:self.fail("model"),auth_http=object())

if __name__=="__main__":unittest.main()
