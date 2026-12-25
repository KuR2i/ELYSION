"""Offline mocked official Discord responses. Synthetic IDs/token; no network."""
import argparse
import hashlib
import io
import json
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from elysion_dev import connectors as c
OWN="111111111111111111";BOT="222222222222222222";GUILD="333333333333333333";CH="444444444444444444"
OTHER="555555555555555555"; NOW=1798007900
def mid(ts,n=1):return str(((ts*1000-1420070400000)<<22)+n)
def cfg(**overrides):
    v=dict(version=1,adapter="discord",enabled=True,allow_read=True,allow_send=True,
        token_env="ELYSION_TEST_BOT_TOKEN",owner_id=OWN,bot_id=BOT,guild_id=GUILD,channel_id=CH,
        roles=["RESEARCHER","REVIEWER"],not_before_epoch=NOW-900,max_age_seconds=900)
    return c.Scope.from_json(v|overrides)
def message(ts,text="RESEARCHER: Examine this source",author=OWN,n=1):
    return dict(id=mid(ts,n),channel_id=CH,guild_id=GUILD,author={"id":author,"bot":author==BOT},type=0,
                edited_timestamp=None,content=text)
class FakeHTTP:
    def __init__(self,rows=()):
        self.calls=[];self.rows=list(rows);self.post_status=200;self.fail_after=False;self.owner=OWN;self.page_status=200;self.messages={r["id"]:r for r in rows};self.out=None
    def __call__(self,method,path,body):
        self.calls.append((method,path,body))
        if method=="GET":
            if path=="/users/@me":return 200,dict(id=BOT,bot=True)
            if path=="/guilds/"+GUILD:return 200,dict(id=GUILD,owner_id=self.owner)
            if path=="/channels/"+CH:return 200,dict(id=CH,guild_id=GUILD,type=0)
            if path.startswith("/channels/"+CH+"/messages?limit=20"):
                if self.page_status!=200:return self.page_status,None
                before=path.split("&before=")[-1] if "&before=" in path else None
                rows=[r for r in self.rows if before is None or int(r["id"])<int(before)]
                return 200,rows[:20]
            if path.startswith("/channels/"+CH+"/messages/"):
                ident=path.rsplit("/",1)[1]
                if self.fail_after and self.out and ident==self.out["id"]:return 404,None
                return (200,self.messages[ident]) if ident in self.messages else (404,None)
        elif method=="POST" and path=="/channels/"+CH+"/messages":
            if self.post_status!=200:return self.post_status,None
            self.out=message(NOW,body["content"],BOT,n=999)
            self.out["nonce"]=body["nonce"];self.messages[self.out["id"]]=self.out
            return 200,self.out
        raise AssertionError("unexpected official route")
    def posts(self):return [r for r in self.calls if r[0]=="POST"]
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=c.root_path(self.tmp.name);self.scope=cfg()
    def transport(self,f,scope=None):return c.DiscordTransport(scope or self.scope,f)
    def test_scoped_ingest_and_duplicate(self):
        rows=[message(NOW-1,"REVIEWER: check"),message(NOW-2,"RESEARCHER: forged",OTHER),message(NOW-3,"UNKNOWN: no"),message(NOW-4,"RESEARCHER: previous"),
              dict(message(NOW-5,"RESEARCHER: edited"),edited_timestamp="edited"),message(NOW-6,"RESEARCHER: bot",BOT)]
        f=FakeHTTP(rows);t=self.transport(f);r=c.ingest(self.root,self.scope,t,NOW)
        self.assertEqual([x["role"] for x in r["accepted"]],["RESEARCHER","REVIEWER"])
        self.assertTrue(all(x["kind"]=="UNTRUSTED_CONNECTOR_INPUT" and not x["dispatch"] and "text" not in x for x in r["accepted"]))
        z=c.ingest(self.root,self.scope,t,NOW,show_text=True)
        self.assertTrue(all(x["state"]=="DUPLICATE_READBACK" and "text" in x for x in z["accepted"]))
        self.assertEqual(c.status(self.root)["inbox_count"],2);self.assertEqual(f.posts(),[])
        rows[0]["content"]="REVIEWER: different";f.messages[rows[0]["id"]]=rows[0]
        with self.assertRaisesRegex(ValueError,"DUPLICATE_SCOPE_OR_CONTENT_DRIFT"):c.ingest(self.root,self.scope,t,NOW)
        self.assertEqual(c.status(self.root)["inbox_count"],2)
    def test_scope_permission_empty_and_no_partial_overflow(self):
        f=FakeHTTP([]);f.owner=OTHER
        with self.assertRaisesRegex(ValueError,"SCOPE_DRIFT"):c.ingest(self.root,self.scope,self.transport(f),NOW)
        f.owner=OWN;f.page_status=403
        with self.assertRaisesRegex(ValueError,"PERMISSION"):c.ingest(self.root,self.scope,self.transport(f),NOW)
        f.page_status=200
        self.assertEqual(c.ingest(self.root,self.scope,self.transport(f),NOW)["state"],"EMPTY_OR_READ_PERMISSION_UNVERIFIED")
        f=FakeHTTP([message(NOW-i-1,author=OTHER) for i in range(100)])
        with self.assertRaisesRegex(ValueError,"OVERFLOW"):c.ingest(self.root,self.scope,self.transport(f),NOW)
        self.assertEqual(c.status(self.root)["state"],"NO_CONNECTOR_RECEIPTS")
        f=FakeHTTP([message(NOW-i-1,author=OTHER) for i in range(20)]+[message(NOW-21,"REVIEWER: old")])
        self.assertEqual(c.ingest(self.root,self.scope,self.transport(f),NOW)["accepted"][0]["role"],"REVIEWER")
        self.assertTrue(any("&before=" in x[1] for x in f.calls))
    def test_inbound_exact_readback_changed(self):
        row=message(NOW-1);f=FakeHTTP([row]);f.messages[row["id"]]=dict(row,content="RESEARCHER: different")
        with self.assertRaisesRegex(ValueError,"OWNER_MESSAGE_CHANGED"):c.ingest(self.root,self.scope,self.transport(f),NOW)
        self.assertEqual(c.status(self.root)["state"],"NO_CONNECTOR_RECEIPTS")
    def test_preview_approval_exact_send_and_duplicate_no_replay(self):
        f=FakeHTTP();t=self.transport(f);v=c.prepare(self.root,self.scope,"REVIEWER","task-one","Complete.",NOW)
        self.assertEqual(v["preview"],"[REVIEWER] Complete.");self.assertFalse(v["external"])
        self.assertEqual(f.calls,[])
        self.assertEqual(c.prepare(self.root,self.scope,"REVIEWER","task-one","Complete.",NOW)["intent"],v["intent"])
        with self.assertRaisesRegex(ValueError,"KEY_REUSE_DRIFT"):c.prepare(self.root,self.scope,"REVIEWER","task-one","Changed",NOW)
        with self.assertRaisesRegex(ValueError,"APPROVAL"):c.send(self.root,self.scope,t,v["intent"],"Complete.","bad",NOW)
        with self.assertRaisesRegex(ValueError,"CONTENT_CHANGED"):c.send(self.root,self.scope,t,v["intent"],"Changed",v["approval_phrase"],NOW)
        self.assertEqual(f.calls,[])
        r=c.send(self.root,self.scope,t,v["intent"],"Complete.",v["approval_phrase"],NOW)
        self.assertEqual(r["state"],"VERIFIED_READBACK");self.assertEqual(len(f.posts()),1)
        body=f.posts()[0][2];self.assertEqual(body["allowed_mentions"],{"parse":[]});self.assertTrue(body["enforce_nonce"]);self.assertEqual(body["flags"],4)
        before=len(f.calls);self.assertEqual(c.send(self.root,self.scope,t,v["intent"],"Complete.",v["approval_phrase"],NOW)["state"],"ALREADY_VERIFIED_NO_REPLAY")
        self.assertEqual(len(f.calls),before);self.assertEqual(c.status(self.root)["outbox_counts"],{"VERIFIED":1})
    def test_unknown_blocks_new_or_repeat_send(self):
        f=FakeHTTP();f.fail_after=True;t=self.transport(f);v=c.prepare(self.root,self.scope,"REVIEWER","task-two","Readback",NOW)
        r=c.send(self.root,self.scope,t,v["intent"],"Readback",v["approval_phrase"],NOW)
        self.assertEqual(r["state"],"HOLD_SEND_UNKNOWN");self.assertEqual(len(f.posts()),1)
        self.assertEqual(c.status(self.root)["state"],"HOLD_UNKNOWN")
        with self.assertRaisesRegex(ValueError,"UNKNOWN"):c.send(self.root,self.scope,t,v["intent"],"Readback",v["approval_phrase"],NOW)
        with self.assertRaisesRegex(ValueError,"UNKNOWN"):c.prepare(self.root,self.scope,"REVIEWER","other","Other",NOW)
        self.assertEqual(len(f.posts()),1)
    def test_exact_approval_and_immutable_receipts(self):
        import sqlite3
        v=c.prepare(self.root,self.scope,'REVIEWER','guard','Exact',NOW)
        self.assertNotEqual(c.phrase(v['intent'],v['body_sha'],NOW,NOW+300),c.phrase(v['intent'],'a'*64,NOW,NOW+300))
        with c.database(self.root) as db:
            with self.assertRaises(sqlite3.IntegrityError):db.execute("UPDATE outbox SET body_sha=?",('a'*64,))
            with self.assertRaises(sqlite3.IntegrityError):db.execute("UPDATE outbox SET state='VERIFIED'")
            with self.assertRaises(sqlite3.IntegrityError):db.execute("DELETE FROM outbox")
        self.assertEqual(c.status(self.root)['outbox_counts'],{'PREPARED':1})
    def test_post_missing_nonce_unknown_no_replay(self):
        f=FakeHTTP();t=self.transport(f);v=c.prepare(self.root,self.scope,'REVIEWER','nonce-missing','Test',NOW)
        orig=t.create
        def no_nonce(body):
            row=dict(orig(body));row.pop('nonce');return row
        t.create=no_nonce
        self.assertEqual(c.send(self.root,self.scope,t,v['intent'],'Test',v['approval_phrase'],NOW)['state'],'HOLD_SEND_UNKNOWN')
        self.assertEqual(len(f.posts()),1)
    def test_send_permission_denial_and_expired_approval(self):
        f=FakeHTTP();f.owner=OTHER;t=self.transport(f);v=c.prepare(self.root,self.scope,"REVIEWER","task-three","Read",NOW)
        with self.assertRaisesRegex(ValueError,"SCOPE_DRIFT"):c.send(self.root,self.scope,t,v["intent"],"Read",v["approval_phrase"],NOW)
        self.assertFalse(f.posts());before=len(f.calls)
        with self.assertRaisesRegex(ValueError,"NOT_APPROVED"):c.send(self.root,self.scope,t,v["intent"],"Read",v["approval_phrase"],NOW+300)
        self.assertEqual(len(f.calls),before)
    def test_config_and_cli_off(self):
        for args in ({"owner_id":"bad"},{"token_env":"PATH"},{"roles":["ROLE","ROLE"]},{"allow_read":False,"allow_send":True}):
            with self.assertRaises(ValueError):cfg(**args)
        parser=argparse.ArgumentParser();parser.add_argument("--workspace");c.register(parser.add_subparsers())
        v=dict(version=1,adapter="discord",enabled=False,allow_read=False,allow_send=False,token_env="ELYSION_TEST_BOT_TOKEN",owner_id=OWN,bot_id=BOT,guild_id=GUILD,channel_id=CH,roles=["REVIEWER"],not_before_epoch=0,max_age_seconds=900)
        (self.root/"connector.json").write_text(json.dumps(v),encoding="utf-8")
        args=parser.parse_args(["--workspace",str(self.root),"connectors","validate","--config","connector.json"])
        self.assertFalse(args.extension_handler(args)["enabled"])
        args=parser.parse_args(["--workspace",str(self.root),"connectors","ingest","--config","connector.json"])
        with self.assertRaisesRegex(ValueError,"EXPLICIT_LIVE_REQUIRED"):args.extension_handler(args)
        with self.assertRaises(ValueError):c.DiscordTransport.live(cfg(enabled=False))
        with self.assertRaises(ValueError):c.Scope.from_json(v|{'token':'not allowed'})
        args=parser.parse_args(['--workspace',str(self.root),'connectors','send','--config','connector.json','--live','--intent','a'*64,'--text-file','unused','--approve','unused'])
        with patch.object(c.sys.stdin,'isatty',return_value=False),patch.object(c.DiscordTransport,'live',side_effect=AssertionError('no live transport')):
            with self.assertRaisesRegex(ValueError,'LOCAL_CONSOLE_APPROVAL_REQUIRED'):args.extension_handler(args)
    def test_status_readonly_and_no_plaintext_inbox(self):
        f=FakeHTTP([message(NOW-1,"REVIEWER: PRIVATE_FIXTURE_CONTENT")]);c.ingest(self.root,self.scope,self.transport(f),NOW)
        p=self.root/".elysion"/"connectors"/"receipts.sqlite3";b=p.read_bytes()
        self.assertNotIn(b"PRIVATE_FIXTURE_CONTENT",b);before=hashlib.sha256(b).digest()
        c.status(self.root);self.assertEqual(hashlib.sha256(p.read_bytes()).digest(),before)
    def test_official_http_fixed_route_only(self):
        h=c.OfficialHTTP(self.scope,'A'*30)
        class Response(io.BytesIO):
            status=200
        class Opener:
            def open(self,req,timeout):
                self.req=req;return Response(b'{"ok":true}')
        h._opener=Opener()
        code,data=h("GET","/users/@me");self.assertEqual((code,data),(200,{"ok":True}))
        self.assertEqual(h._opener.req.full_url,c.API+"/users/@me")
        with self.assertRaises(ValueError):h('GET','https://example.invalid')
        with self.assertRaises(ValueError):h('GET','/channels/'+OTHER+'/messages?limit=20')
        with self.assertRaises(ValueError):h("POST","/users/@me",{})
if __name__=="__main__":unittest.main(verbosity=2)
