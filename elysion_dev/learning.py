"""Local evidence-bound experience candidates.
No model calls, automatic skill adoption, execution authority or external writes.
All data belongs to the selected local workspace, never an implicit global store.
"""
from __future__ import annotations
import hashlib
import json
import pathlib
import re
import sqlite3
import time

EXPERIENCE_KIND="EXPERIENCE_V1"
LIMIT=5000
def need(ok,message):
    if not ok:raise ValueError(message)
def canonical(x):return json.dumps(x,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False)
def digest(x):return hashlib.sha256(canonical(x).encode("utf-8")).hexdigest()
def rawsha(x):return hashlib.sha256(x.encode("utf-8")).hexdigest()
def pin(x):return type(x)is str and re.fullmatch("[a-f0-9]{64}",x) is not None
def exact(x,keys):return type(x)is dict and set(x)==set(keys.split())
def clone(x):return json.loads(canonical(x))
def load_json(raw):
    def pairs(xs):
        out={}
        for k,v in xs:
            need(k not in out,"duplicate JSON key");out[k]=v
        return out
    return json.loads(raw,object_pairs_hook=pairs)
def _db(workspace):
    base=pathlib.Path(workspace).resolve(strict=True)
    path=base/".elysion"/"core.sqlite3"
    need(base.is_dir() and path.is_file() and path.resolve(strict=True)==path,"initialized local workspace required")
    for p in (path,path.parent):
        st=p.lstat();need(not p.is_symlink() and not getattr(st,"st_file_attributes",0)&1024,"workspace reparse refused")
    c=sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,isolation_level=None,timeout=2)
    c.execute("PRAGMA trusted_schema=OFF")
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA synchronous=FULL")
    return c

TABLES={
 "learning_experience_v1":"""CREATE TABLE IF NOT EXISTS learning_experience_v1(
 id TEXT PRIMARY KEY,work_key TEXT NOT NULL,revision INTEGER NOT NULL,
 receipt_sha TEXT NOT NULL UNIQUE,candidate TEXT NOT NULL,candidate_sha TEXT NOT NULL,
 UNIQUE(work_key,revision))""",
 "learning_index_v1":"""CREATE TABLE IF NOT EXISTS learning_index_v1(
 id TEXT PRIMARY KEY REFERENCES learning_experience_v1(id),scope_pin TEXT NOT NULL,
 outcome TEXT NOT NULL,source_version TEXT,expires INTEGER,procedure_pin TEXT)""",
}
def schema(c):
    need(c.in_transaction,"learning schema needs transaction")
    for sql in TABLES.values():c.execute(sql)
    for n,cols in (("learning_experience_v1",("id","work_key","revision","receipt_sha","candidate","candidate_sha")),("learning_index_v1",("id","scope_pin","outcome","source_version","expires","procedure_pin"))):
        need(tuple(r[1] for r in c.execute("PRAGMA table_info("+n+")"))==cols,"learning schema drift")
        need(not c.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND tbl_name=?",(n,)).fetchone(),"learning trigger refused")
def snapshot(c,workspace,key,revision=None):
    from . import core
    # Core owns authorization and independent audit verification. Re-read from
    # this same transaction for atomic binding, not a caller-supplied hash.
    prior_factory=c.row_factory
    try:
        c.row_factory=sqlite3.Row
        receipt=core.audited_receipt(workspace,key,revision=revision,connection=c)
    finally:c.row_factory=prior_factory
    need(type(receipt)is dict and receipt.get("key")==key and type(receipt.get("revision"))is int and
         receipt.get("decision") in ("PASS","REVISE") and receipt.get("producer")!=receipt.get("reviewer") and
         all(pin(receipt.get(k)) for k in ("artifact_sha","receipt_sha")),"independent audited receipt required")
    rv=receipt["revision"]
    row=c.execute("SELECT artifact,artifact_sha,adapter,created_at FROM revisions WHERE key=? AND revision=?",(key,rv)).fetchone()
    job=c.execute("SELECT spec,producer FROM jobs WHERE key=?",(key,)).fetchone()
    review=c.execute("SELECT reviewer,decision,reason,artifact_sha,receipt_sha,created_at FROM reviews WHERE key=? AND revision=?",(key,rv)).fetchone()
    need(row and job and review and (row[1],job[1],review[0],review[1],review[3],review[4])==
         (receipt["artifact_sha"],receipt["producer"],receipt["reviewer"],receipt["decision"],receipt["artifact_sha"],receipt["receipt_sha"]),"review source mismatch")
    need(type(row[0])is str and rawsha(row[0])==row[1] and type(review[2])is str and type(review[5])is int,"artifact/readback mismatch")
    spec=load_json(job[0]);need(exact(spec,"title kind context"),"work source schema")
    return dict(receipt=clone(receipt),artifact=row[0],adapter=row[2],created_at=row[3],spec=spec,
                reviewed_at=review[5],review_reason_sha=rawsha(review[2]))
def _structured(raw):
    """Only an exact structured artifact schema supplies reusable claims.
    Unknown/freeform output remains a receipt-backed historical observation."""
    try:z=load_json(raw)
    except (ValueError,TypeError):return None
    if not exact(z,"kind scope source_version environment valid_until conditions counterexamples steps") or z["kind"]!=EXPERIENCE_KIND:return None
    for k in ("scope","source_version","environment"):
        need(type(z[k])is str and re.fullmatch("[A-Za-z0-9_.:-]{1,96}",z[k]),"experience scope/version token")
    need(type(z["valid_until"])is int and z["valid_until"]>0,"experience expiry")
    for k in ("conditions","counterexamples","steps"):
        x=z[k];need(type(x)is list and 1<=len(x)<=8 and all(type(y)is str and 1<=len(y)<=200 and "\x00" not in y for y in x) and len(set(x))==len(x),"structured experience fields")
    return z
def _field(value,where,snap):
    return dict(value=value,locator=where,value_sha=digest(value),
                provenance_status="WORK_CONTEXT_NOT_INDEPENDENTLY_REVIEWED" if where.startswith("jobs.spec") else "ARTIFACT_OR_REVIEW_RECEIPT_BOUND",
                artifact_sha=snap["receipt"]["artifact_sha"],review_receipt_sha=snap["receipt"]["receipt_sha"])
def project(snap):
    r=snap["receipt"];z=_structured(snap["artifact"])
    # A review result indicates local audited workflow outcome, not proof of real-world success/failure.
    outcome="AUDIT_PASS" if r["decision"]=="PASS" else "AUDIT_REVISE"
    scope_pin=digest([z["scope"],z["environment"]] if z else snap["spec"]["context"])
    fields={
        "outcome":_field(outcome,"reviews.decision",snap),
        "scope":_field(scope_pin,"revisions.artifact#scope+environment" if z else "jobs.spec#context",snap),
        "review_reason":_field(snap["review_reason_sha"],"reviews.reason#sha256",snap),
        "reviewed_at":_field(snap["reviewed_at"],"reviews.created_at",snap),
    }
    if z:
        for k in ("scope","environment","source_version","valid_until","conditions","counterexamples","steps"):
            fields["structured_"+k]=_field(z[k],"revisions.artifact#"+k,snap)
    pid=digest(["ELYSION_EXPERIENCE_V1",r["key"],r["revision"],r["receipt_sha"]])
    body=dict(kind="EPISODIC_CANDIDATE_V1",id=pid,version=1,work_key=r["key"],work_revision=r["revision"],
              receipt_sha=r["receipt_sha"],artifact_sha=r["artifact_sha"],producer=r["producer"],reviewer=r["reviewer"],
              outcome=outcome,scope_pin=scope_pin,source_version=z["source_version"] if z else None,
              expires=z["valid_until"] if z else None,fields=fields,structured=z is not None,
              authority="UNTRUSTED_EVIDENCE_NOT_RULE",promotion=False,execution_authority=False,external_write=False)
    return body
def _index(p):
    if p["structured"]:
        f=p["fields"];proc=digest([f["structured_steps"]["value"],f["structured_conditions"]["value"],f["structured_counterexamples"]["value"]])
    else:proc=None
    return (p["id"],p["scope_pin"],p["outcome"],p["source_version"],p["expires"],proc)
def record(workspace,key,revision=None):
    c=_db(workspace)
    try:
        c.execute("BEGIN IMMEDIATE");schema(c)
        s=snapshot(c,workspace,key,revision);p=project(s);raw=canonical(p);h=digest(p)
        old=c.execute("SELECT candidate,candidate_sha FROM learning_experience_v1 WHERE work_key=? AND revision=?",(p["work_key"],p["work_revision"])).fetchone()
        if old:
            need(old==(raw,h),"immutable experience conflict")
            need(c.execute("SELECT * FROM learning_index_v1 WHERE id=?",(p["id"],)).fetchone()==_index(p),"experience index drift; reindex first")
            state="DUPLICATE"
        else:
            c.execute("INSERT INTO learning_experience_v1 VALUES(?,?,?,?,?,?)",(p["id"],p["work_key"],p["work_revision"],p["receipt_sha"],raw,h))
            c.execute("INSERT INTO learning_index_v1 VALUES(?,?,?,?,?,?)",_index(p));state="RECORDED_CANDIDATE"
        need(snapshot(c,workspace,key,p["work_revision"])==s,"audit source changed during record")
        c.commit()
        return dict(state=state,id=p["id"],outcome=p["outcome"],structured=p["structured"],candidate_sha=h,execution_authority=False,promotion=False)
    except BaseException:
        if c.in_transaction:c.rollback()
        raise
    finally:c.close()
def validated(c,workspace,rows):
    need(len(rows)<=LIMIT,"learning retrieval bound; split workspace/archive explicitly")
    out=[]
    for ident,key,rev,receipt,raw,h in rows:
        p=load_json(raw);need(canonical(p)==raw and digest(p)==h and p["id"]==ident and p["receipt_sha"]==receipt,"experience data drift")
        fresh=project(snapshot(c,workspace,key,rev));need(fresh==p,"experience audited source drift")
        out.append(p)
    return out
def reindex(workspace):
    c=_db(workspace)
    try:
        c.execute("BEGIN IMMEDIATE");schema(c)
        rows=c.execute("SELECT * FROM learning_experience_v1 ORDER BY id LIMIT ?",(LIMIT+1,)).fetchall()
        ps=validated(c,workspace,rows)
        c.execute("DELETE FROM learning_index_v1")
        c.executemany("INSERT INTO learning_index_v1 VALUES(?,?,?,?,?,?)",[_index(p) for p in ps])
        need(c.execute("SELECT count(*) FROM learning_index_v1").fetchone()==(len(ps),),"learning reindex readback")
        c.commit();return dict(state="REINDEXED_VERIFIED",count=len(ps),promotion=False,execution_authority=False)
    except BaseException:
        if c.in_transaction:c.rollback()
        raise
    finally:c.close()
def retrieve(workspace,scope_pin=None):
    c=_db(workspace)
    try:
        c.execute("BEGIN IMMEDIATE");schema(c)
        raw=c.execute("SELECT * FROM learning_experience_v1 ORDER BY id LIMIT ?",(LIMIT+1,)).fetchall()
        ps=validated(c,workspace,raw);now=int(time.time())
        expected=sorted(_index(p) for p in ps)
        need(c.execute("SELECT * FROM learning_index_v1 ORDER BY id").fetchall()==expected,"learning index drift; reindex first")
        c.commit()
        return dict(state="CANDIDATES_ONLY",rows=[dict(id=p["id"],outcome=p["outcome"],scope_pin=p["scope_pin"],work_key=p["work_key"],
                       revision=p["work_revision"],source_version=p["source_version"],expired=p["expires"] is not None and now>=p["expires"],
                       structured=p["structured"],receipt_sha=p["receipt_sha"])
                       for p in ps if scope_pin is None or p["scope_pin"]==scope_pin],execution_authority=False,promotion=False)
    except BaseException:
        if c.in_transaction:c.rollback()
        raise
    finally:c.close()
def propose(workspace,ids):
    need(type(ids)is list and 2<=len(ids)<=5 and len(set(ids))==len(ids) and all(pin(x) for x in ids),"distinct candidate IDs required")
    c=_db(workspace)
    try:
        c.execute("BEGIN IMMEDIATE");schema(c)
        rows=[c.execute("SELECT * FROM learning_experience_v1 WHERE id=?",(id,)).fetchone() for id in ids]
        need(all(rows),"candidate not found")
        ps=validated(c,workspace,rows);first=ps[0];now=int(time.time())
        need(all(p["structured"] and p["outcome"]=="AUDIT_PASS" and type(p["expires"])is int and now<p["expires"] for p in ps),"reusable verified success required; expired/failure is historical only")
        # Repeated verified work must be distinct, not two retries or multiple
        # references to the same artifact/receipt. Exact scope/version/conditions.
        need(len({p["work_key"] for p in ps})==len(ps) and len({p["receipt_sha"] for p in ps})==len(ps) and
             len({p["artifact_sha"] for p in ps})==len(ps),"independent distinct work records required")
        fs=("structured_scope","structured_environment","structured_source_version","structured_conditions","structured_counterexamples","structured_steps")
        need(all(p["scope_pin"]==first["scope_pin"] and p["source_version"]==first["source_version"] and
                 all(p["fields"][k]["value"]==first["fields"][k]["value"] for k in fs) for p in ps),"scope/version/conditions/procedure mismatch")
        p=dict(kind="PROCEDURAL_CANDIDATE_V1",sources=[x["id"] for x in ps],fields={k:dict(value=first["fields"][k]["value"],
                evidence=[dict(candidate=x["id"],provenance=x["fields"][k]) for x in ps]) for k in fs},expires=min(x["expires"] for x in ps),
               review_required=True,authority="UNTRUSTED_EVIDENCE_NOT_RULE",execution_authority=False,promotion=False,external_write=False)
        c.commit();return p|dict(candidate_sha=digest(p))
    except BaseException:
        if c.in_transaction:c.rollback()
        raise
    finally:c.close()
def extension_handler(args):
    if args.experience_action=="record":return record(args.workspace,args.key,args.revision)
    if args.experience_action=="reindex":return reindex(args.workspace)
    if args.experience_action=="list":return retrieve(args.workspace,args.scope_pin)
    if args.experience_action=="propose":return propose(args.workspace,args.ids)
    raise ValueError("unknown experience action")
def register(subparsers):
    p=subparsers.add_parser("experience",help="local independently reviewed experience candidates")
    q=p.add_subparsers(dest="experience_action",required=True)
    r=q.add_parser("record");r.add_argument("key");r.add_argument("--revision",type=int)
    q.add_parser("reindex");r=q.add_parser("list");r.add_argument("--scope-pin")
    r=q.add_parser("propose");r.add_argument("ids",nargs="+")
    for x in q.choices.values():x.set_defaults(extension_handler=extension_handler)
