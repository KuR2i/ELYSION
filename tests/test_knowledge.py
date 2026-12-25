"""Synthetic knowledge tests; no personal data or external service."""
import argparse
import json
import pathlib
import sqlite3
import contextlib
import tempfile
import unittest

from elysion_dev.knowledge import KnowledgeVault,register

NOW=200
def record(id,body,*,roles=None,state="active",certainty="explicit",end=1000,links=None,title=None,version=1,previous_pin=None):
    return dict(id=id,version=version,previous_pin=previous_pin,title=title or id,body=body,source_ref="local:synthetic-"+id,roles=roles or ["reader"],layer="semantic",state=state,certainty=certainty,valid_from=1,valid_to=end,review_due=end,links=links or [])
def edge(target,evidence,relation="supports"):
    return dict(type=relation,target_id=target["id"],target_version=target["version"],target_pin=target["record_pin"],evidence_id=evidence["id"],evidence_version=evidence["version"],evidence_pin=evidence["record_pin"],valid_from=1,valid_to=1000)
class KnowledgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="elysion-generic-knowledge-")
        self.addCleanup(self.tmp.cleanup)
        self.root=pathlib.Path(self.tmp.name).resolve()
        self.v=KnowledgeVault.initialize(self.root)
    def test_search_acl_hold_expiry_provenance_links_and_retraction(self):
        proof=self.v.put(record("proof","合成出典記録",title="合成出典"))
        target=self.v.put(record("target","保守担当者への連絡確認",title="引継ぎ先"))
        source=self.v.put(record("source","監査記録再構築の手順を確認する",title="監査記録再構築",links=[edge(target,proof)]))
        self.v.put(record("held","監査記録再構築を試す未確認仮説",state="hold",certainty="hypothesis"))
        self.v.put(record("expired","監査記録再構築の期限切れ",end=NOW))
        self.v.put(record("restricted","監査記録再構築 非公開",roles=["other"]))
        out=self.v.search("監査記録再構築","reader",NOW,limit=2,depth=1)
        self.assertEqual([x["id"] for x in out["records"]],["source","target"])
        src,rel=out["records"];self.assertEqual(src["record_pin"],source["record_pin"])
        self.assertEqual(rel["via"]["evidence_pin"],proof["record_pin"])
        self.assertEqual(src["source_confirmation"],"NOT_PERFORMED")
        self.assertFalse(src["execution_authority"])
        self.assertEqual(out["index_state"],"CURRENT")
        self.assertEqual(self.v.search("監査記録再構築","reader",NOW,limit=2,depth=0)["records"][0]["id"],"source")
        self.assertIsNone(self.v.get("restricted","reader",NOW)["record"])
        self.assertIsNone(self.v.get("held","reader",NOW)["record"])
        self.assertIsNone(self.v.get("expired","reader",NOW)["record"])
        # A dependency requires target + exact evidence and loses use when target retracts.
        dep=self.v.put(record("depends","手順の依存先",links=[edge(target,proof,"depends_on")]))
        self.assertIsNotNone(self.v.get("depends","reader",NOW)["record"])
        newer=record("target","",state="retracted",version=2,previous_pin=target["record_pin"])
        self.v.put(newer)
        self.assertIsNone(self.v.get("target","reader",NOW)["record"])
        self.assertIsNone(self.v.get("depends","reader",NOW)["record"])
        self.assertNotIn("target",[x["id"] for x in self.v.search("監査記録再構築","reader",NOW,limit=3)["records"]])
        with self.assertRaises(ValueError):self.v.put(newer)
        # Explicit link pin from previous version cannot be re-admitted.
        with self.assertRaises(ValueError):self.v.put(record("stale","stale",links=[edge(target,proof)]))
    def test_index_tamper_delete_corrupt_rebuild_and_canonical_failure(self):
        self.v.put(record("doc","端末の復旧確認方法",title="端末復旧"))
        before=self.v.search("端末復旧","reader",NOW)
        with contextlib.closing(sqlite3.connect(self.v.index)) as c:
            c.execute("INSERT INTO roles VALUES('doc','intruder')");c.commit()
        self.assertEqual(self.v.status()["index_state"],"STALE")
        self.assertIsNone(self.v.get("doc","intruder",NOW)["record"])
        self.assertEqual(self.v.get("doc","reader",NOW)["record"]["id"],"doc")
        self.v.rebuild()
        self.v.index.unlink()
        missing=self.v.search("端末復旧","reader",NOW)
        self.assertEqual(missing["index_state"],"MISSING")
        self.assertFalse(self.v.index.exists())
        self.assertEqual(missing["records"],before["records"])
        self.v.rebuild()
        self.v.index.write_bytes(b"not a sqlite index")
        self.assertEqual(self.v.status()["index_state"],"UNREADABLE")
        self.v.rebuild()
        after=self.v.search("端末復旧","reader",NOW)
        self.assertEqual(before["manifest_pin"],after["manifest_pin"])
        self.assertEqual(before["records"],after["records"])
        p=self.v.vault/"doc.v00000001.md";canonical=p.read_bytes()
        p.write_bytes(canonical+b"tampered")
        with self.assertRaises(ValueError):self.v.search("端末復旧","reader",NOW)
        p.write_bytes(canonical);self.assertEqual(self.v.rebuild()["state"],"INDEX_REBUILT")
    def test_contradiction_and_failed_write_lock(self):
        proof=self.v.put(record("proof","合成の検証記録"))
        a=self.v.put(record("a","仕様確認"))
        self.v.put(record("b","矛盾する仕様",links=[edge(a,proof,"contradicts")]))
        self.assertIsNone(self.v.get("a","reader",NOW)["record"])
        self.assertIsNone(self.v.get("b","reader",NOW)["record"])
        self.v.lock.write_bytes(b"external-lock")
        mark=self.v.status()["manifest_pin"]
        with self.assertRaises(ValueError):self.v.put(record("new","失敗する書込"))
        self.assertEqual(self.v.lock.read_bytes(),b"external-lock")
        self.assertEqual(self.v.status()["manifest_pin"],mark)
        self.v.lock.unlink()
    def test_cli_registration_and_pending_index_recovery(self):
        p=argparse.ArgumentParser();p.add_argument("--workspace",required=True);register(p.add_subparsers(dest="cmd",required=True))
        def command(*args):
            a=p.parse_args(["--workspace",str(self.root),"knowledge",*args]);return a.extension_handler(a)
        data=self.root/"sample.json";data.write_text(json.dumps(record("example","復元の確認"),ensure_ascii=False),encoding="utf-8")
        self.assertEqual(command("put","--record",str(data))["state"],"COMMITTED")
        self.assertEqual(command("get","example","--role","reader","--at",str(NOW))["record"]["id"],"example")
        self.assertEqual(command("search","復元の確認","--role","reader","--at",str(NOW))["records"][0]["id"],"example")
        self.assertEqual(command("rebuild")["state"],"INDEX_REBUILT")
        self.assertEqual(command("status")["records"],1)

if __name__=="__main__":unittest.main()
