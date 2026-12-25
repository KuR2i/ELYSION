"""Offline actual-core phone route; fake Discord only."""
import pathlib, sys, tempfile, unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent))
from test_connectors import c, cfg, FakeHTTP, OWN, BOT, GUILD, CH, OTHER, NOW, message
from elysion_dev import core

class PrivateHTTP(FakeHTTP):
    def __init__(self, rows=()):
        super().__init__(rows)
        self.roles=[{"id":GUILD,"permissions":"0"},{"id":OTHER,"permissions":"1024"}]
        self.overwrites=[{"id":GUILD,"type":0,"allow":"0","deny":"1024"},{"id":OWN,"type":1,"allow":"1024","deny":"0"},{"id":BOT,"type":1,"allow":"68608","deny":"0"}]
    def __call__(self,method,path,body):
        if method=="GET" and path=="/guilds/"+GUILD:
            self.calls.append((method,path,body));return 200,dict(id=GUILD,owner_id=self.owner,roles=self.roles)
        if method=="GET" and path=="/channels/"+CH:
            self.calls.append((method,path,body));return 200,dict(id=CH,guild_id=GUILD,type=0,permission_overwrites=self.overwrites)
        return super().__call__(method,path,body)

class StandingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=c.root_path(self.tmp.name);self.scope=cfg()
        core.init(self.root);core.mode(self.root,"RUNNING")
        self.f=PrivateHTTP([message(NOW-1,"RESEARCHER: PLAN research Private test")])
        self.t=c.DiscordTransport(self.scope,self.f)
    def enable(self):
        p=c.standing_preview(self.scope,NOW,1)
        return c.standing_enable(self.root,self.scope,p["issued"],p["expires"],p["approval_phrase"],NOW)
    def tick(self):return c.standing_tick(self.root,self.scope,self.t,NOW)
    def reviewed(self):
        r=self.tick()["results"][0];self.assertEqual(r["state"],"REVIEW")
        self.assertEqual(len(self.f.posts()),0)
        plan=core.connector_admit(self.root,scope_pin=self.scope.pin,channel_id=CH,message_id=self.f.rows[0]["id"],source_sha=c.parse_incoming(self.scope,self.f.rows[0],NOW).source_sha,role="RESEARCHER",text="PLAN research Private test",draft=False)
        core.review(self.root,r["key"],"reviewer",plan["revision"],plan["artifact_sha"],"PASS","Independent fixture")
        return r["key"]
    def test_phone_review_readback_restart(self):
        self.enable();key=self.reviewed()
        r=self.tick()["results"][0]
        self.assertEqual(r["state"],"VERIFIED_READBACK")
        self.assertEqual(len(self.f.posts()),1)
        body=self.f.posts()[0][2]["content"];self.assertIn(key,body);self.assertIn(core.approved_receipt(self.root,key)["receipt_sha"],body)
        self.assertNotIn("Private test",body)
        self.assertEqual(self.tick()["results"][0]["state"],"ALREADY_VERIFIED_NO_REPLAY")
        self.assertEqual(len(self.f.posts()),1)
    def test_disabled_drift_and_audience(self):
        with self.assertRaisesRegex(ValueError,"STANDING"):self.tick()
        self.assertEqual(self.f.calls,[]);self.enable()
        self.f.roles[1]["permissions"]="8"
        with self.assertRaisesRegex(ValueError,"ADMINISTRATOR"):self.tick()
        self.f.roles[1]["permissions"]="1024"
        self.f.overwrites.append({"id":OTHER,"type":0,"allow":"1024","deny":"0"})
        with self.assertRaisesRegex(ValueError,"OTHER_CHANNEL"):self.tick()
        self.f.overwrites.pop();self.f.overwrites[0]["deny"]="0"
        with self.assertRaisesRegex(ValueError,"EVERYONE"):self.tick()
        self.assertEqual(len(self.f.posts()),0);self.assertEqual(core.queue(self.root)["jobs"],[])
    def test_unknown_and_stop(self):
        self.enable();self.reviewed();self.f.fail_after=True
        self.assertEqual(self.tick()["results"][0]["state"],"HOLD_SEND_UNKNOWN")
        with self.assertRaisesRegex(ValueError,"UNKNOWN"):self.tick()
        self.assertEqual(len(self.f.posts()),1)
    def test_expiry_after_final_guard_no_post(self):
        p=c.prepare(self.root,self.scope,"REVIEWER","guard-expiry","Exact",NOW)
        clock=[NOW]
        def guard(intent=None):
            if intent is not None:clock[0]=p["expires"]
        r=c.send(self.root,self.scope,self.t,p["intent"],"Exact",p["approval_phrase"],NOW,clock=lambda:clock[0],guard=guard)
        self.assertEqual(r["state"],"HOLD_SEND_UNKNOWN")
        self.assertEqual(self.f.posts(),[])
    def test_wrong_phrase_expiry_and_stop(self):
        p=c.standing_preview(self.scope,NOW,1)
        with self.assertRaisesRegex(ValueError,"APPROVAL"):c.standing_enable(self.root,self.scope,NOW,p["expires"],"wrong",NOW)
        self.enable();core.mode(self.root,"STOPPED")
        with self.assertRaises(core.WorkError):self.tick()
        self.assertEqual(len(self.f.posts()),0)
        with self.assertRaisesRegex(ValueError,"ACTIVE"):c.standing_grant(self.root,self.scope,NOW+86400)

if __name__=="__main__":unittest.main(verbosity=2)
