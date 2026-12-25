"""Generic local knowledge store. Markdown is canonical; SQLite is disposable metadata.

No private installation paths, data, role grants, external provider or model calls.
Logical role filters are application boundaries, not an OS/multi-tenant security boundary.
"""
from __future__ import annotations

import argparse
import collections
import contextlib
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import stat
import tempfile
import time
import unicodedata
import uuid

MAX_BYTES=64*1024*1024
MAX_FILE=128*1024
MAX_HISTORY=20000
ID_RE=re.compile(r"[A-Za-z0-9_-]{1,80}\Z")
ROLE_RE=re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}\Z")
PIN_RE=re.compile(r"[a-f0-9]{64}\Z")
LAYERS={"source","episodic","semantic","procedural","unclassified"}
STATES={"active","hold","retracted"}
CERTAINTIES={"fact","explicit","hypothesis","unknown","conflicted"}
RELATIONS={"supports","contradicts","derived_from","depends_on","supersedes","applies_to","mitigates","precedent_for","used_in","resulted_in"}
REQUIRED={"id","version","previous_pin","title","body","source_ref","roles","layer","state","certainty","valid_from","valid_to","review_due"}
OPTIONAL={"aliases","applicability","counterexample","links","observed_at","saved_at","audited_at"}
LINK_FIELDS={"type","target_id","target_version","target_pin","evidence_id","evidence_version","evidence_pin","valid_from","valid_to"}

def _need(ok,msg):
    if not ok:raise ValueError(msg)

def _wire(obj):
    return json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf-8")

def _sha(data):
    return hashlib.sha256(data).hexdigest()

def _pin(record):
    return _sha(_wire(record))

def _unique(pairs):
    result={}
    for key,value in pairs:
        _need(key not in result,"duplicate JSON key")
        result[key]=value
    return result

def _load(b):
    try:return json.loads(b.decode("utf-8"),object_pairs_hook=_unique,parse_constant=lambda x:(_ for _ in ()).throw(ValueError("nonfinite JSON")))
    except (UnicodeError,json.JSONDecodeError) as e:raise ValueError("invalid UTF-8 JSON") from e

def _safe_stat(path,kind):
    s=path.lstat()
    _need(not path.is_symlink() and not getattr(s,"st_file_attributes",0)&0x400,"symlink or reparse path refused")
    _need(stat.S_ISDIR(s.st_mode) if kind=="dir" else stat.S_ISREG(s.st_mode) and s.st_nlink==1,"path kind refused")
    return s

def _safe_directory(path,create=False):
    p=Path(path).expanduser().absolute()
    if create:
        for x in reversed((p,*p.parents)):
            if os.path.lexists(x):_safe_stat(x,"dir")
            else:x.mkdir()
    _need(p.resolve(strict=True)==p,"workspace resolved path changed")
    for x in (p,*p.parents):_safe_stat(x,"dir")
    return p

def _read(path,maximum):
    s=_safe_stat(path,"file");_need(s.st_size<=maximum,"file size limit")
    raw=path.read_bytes();a=_safe_stat(path,"file")
    _need(len(raw)<=maximum and (s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_ino)==(a.st_size,a.st_mtime_ns,a.st_ctime_ns,a.st_ino),"concurrent file change")
    return raw

def _bounded_text(value,limit,*,required=False):
    return type(value)is str and "\x00" not in value and len(value.encode("utf-8"))<=limit and (not required or bool(value.strip()))

def _validate(record):
    _need(type(record)is dict and REQUIRED<=set(record)<=REQUIRED|OPTIONAL|{"body_sha256"},"record fields")
    r=dict(record)
    _need(type(r["id"])is str and ID_RE.fullmatch(r["id"]) and type(r["version"])is int and 1<=r["version"]<=99999999,"id/version")
    _need((r["previous_pin"] is None and r["version"]==1) or (r["version"]>1 and type(r["previous_pin"])is str and PIN_RE.fullmatch(r["previous_pin"])),"previous version pin")
    _need(all(type(r[k])is str for k in ("layer","state","certainty")) and r["layer"] in LAYERS and r["state"] in STATES and r["certainty"] in CERTAINTIES,"layer/state/certainty")
    _need(_bounded_text(r["title"],512,required=True) and _bounded_text(r["body"],32768,required=r["state"]!="retracted") and _bounded_text(r["source_ref"],2048,required=True),"title/body/source")
    if r["state"]=="retracted":_need(r["body"]=="","retraction body must be empty")
    _need(type(r["roles"])is list and 1<=len(r["roles"])<=64 and all(type(x)is str and ROLE_RE.fullmatch(x) for x in r["roles"]) and r["roles"]==sorted(set(r["roles"])),"sorted unique roles required")
    _need(all(type(r[k])is int for k in ("valid_from","valid_to","review_due")) and 0<=r["valid_from"]<r["valid_to"] and r["valid_from"]<r["review_due"]<=r["valid_to"],"validity interval")
    for name in ("observed_at","saved_at","audited_at"):
        if name in r:_need(r[name] is None or type(r[name])is int and r[name]>=0,"invalid observed/saved/audited time")
    r.setdefault("aliases",[]);r.setdefault("applicability","");r.setdefault("counterexample","");r.setdefault("links",[])
    _need(type(r["aliases"])is list and len(r["aliases"])<=12 and all(_bounded_text(x,160,required=True) for x in r["aliases"]) and len(set(r["aliases"]))==len(r["aliases"]),"alias limit")
    _need(_bounded_text(r["applicability"],2048) and _bounded_text(r["counterexample"],2048),"application text limit")
    _need(type(r["links"])is list and len(r["links"])<=24,"link limit")
    seen=set()
    for edge in r["links"]:
        _need(type(edge)is dict and set(edge)==LINK_FIELDS and type(edge["type"])is str and edge["type"] in RELATIONS,"typed link schema")
        for stem in ("target","evidence"):
            _need(type(edge[stem+"_id"])is str and ID_RE.fullmatch(edge[stem+"_id"]) and type(edge[stem+"_version"])is int and edge[stem+"_version"]>0 and type(edge[stem+"_pin"])is str and PIN_RE.fullmatch(edge[stem+"_pin"]),"link pin")
            _need(edge[stem+"_id"]!=r["id"],"self-reference pin not supported")
        _need(type(edge["valid_from"])is int and type(edge["valid_to"])is int and 0<=edge["valid_from"]<edge["valid_to"],"link validity")
        k=_wire(edge);_need(k not in seen,"duplicate link");seen.add(k)
    body_sha=_sha(r["body"].encode("utf-8"))
    _need(r.get("body_sha256",body_sha)==body_sha,"body pin disagreement");r["body_sha256"]=body_sha
    return _load(_wire(r))

def _render(record):
    r=_validate(record);body=r.pop("body")
    return ("---\n"+"".join(k+": "+_wire(v).decode("utf-8")+"\n" for k,v in sorted(r.items()))+"---\n\n"+body).encode("utf-8")

def _parse(blob):
    try:s=blob.decode("utf-8")
    except UnicodeError as e:raise ValueError("invalid Markdown encoding") from e
    head,sep,body=s.partition("\n---\n\n");_need(bool(sep) and head.startswith("---\n"),"canonical Markdown front matter")
    fields={}
    for line in head[4:].split("\n"):
        key,colon,value=line.partition(": ")
        _need(bool(colon) and re.fullmatch(r"[a-z_0-9]+",key) and key not in fields,"canonical field")
        fields[key]=_load(value.encode("utf-8"))
    _need("body_sha256" in fields and fields["body_sha256"]==_sha(body.encode("utf-8")),"body integrity")
    r=_validate(fields|{"body":body});_need(_render(r)==blob,"noncanonical Markdown")
    return r

def _filename(r):return r["id"]+".v"+str(r["version"]).zfill(8)+".md"

def _normalized(text):
    s=unicodedata.normalize("NFKC",text).casefold()
    return re.sub(r"https?://[^\s]+"," ",s)

def _tokens(text):
    out=collections.Counter()
    for part in re.findall(r"[a-z0-9]+|[\u3040-\u30ff\u3400-\u9fff々ー]+",_normalized(text)):
        if part.isascii():
            if len(part)>=2:out["w:"+part]+=1
        else:
            for size in (2,3):
                for i in range(len(part)-size+1):out["g:"+part[i:i+size]]+=1
    return out

def _rank(records,query):
    """Small role-scoped BM25-inspired ranking (not semantic truth or authority)."""
    q=_tokens(query)
    if not q:return []
    rows={};df=collections.Counter();lengths=[]
    for k,r in records.items():
        c=_tokens(" ".join([r["title"],r["title"],*r["aliases"],r["applicability"],r["body"]]))
        n=sum(c.values());rows[k]=(c,n);lengths.append(n);df.update(c.keys())
    avg=max(1,sum(lengths)/max(1,len(lengths)));N=max(1,len(rows))
    out=[]
    for k,(c,n) in rows.items():
        score=0;matched=0
        for token,frequency in q.items():
            tf=c.get(token,0)
            if not tf:continue
            # Low-information hiragana-only grams remain lower weighted.
            weight=.2 if token.startswith("g:") and all("\u3040"<=x<="\u309f" for x in token[2:]) else 1
            if weight==1:matched+=1
            idf=math.log1p((N-df[token]+.5)/(df[token]+.5))
            score+=weight*idf*(1+math.log(frequency))*(tf*2.2/(tf+1.2*(.25+.75*n/avg)))
        if score>0 and matched:out.append((score,k))
    return sorted(out,key=lambda x:(-x[0],x[1]))

class KnowledgeVault:
    def __init__(self,workspace,*,create=False):
        self.workspace=_safe_directory(workspace,create)
        self.root=_safe_directory(self.workspace/"company-brain",create)
        self.vault=_safe_directory(self.root/"vault",create)
        self.index=self.root/"search.sqlite3";self.lock=self.root/".write.lock"
    @classmethod
    def initialize(cls,workspace):
        obj=cls(workspace,create=True);obj.rebuild();return obj
    @contextlib.contextmanager
    def _writer(self):
        token=uuid.uuid4().hex.encode()
        try:fd=os.open(self.lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        except FileExistsError as e:raise ValueError("knowledge write lock present; inspect before recovery") from e
        try:
            with os.fdopen(fd,"wb") as f:f.write(token);f.flush();os.fsync(f.fileno())
            yield
        finally:
            if self.lock.exists() and _read(self.lock,256)==token:self.lock.unlink()
    def _scan(self):
        _safe_directory(self.vault);latest={};versions=collections.defaultdict(list);manifest=[];total=0
        for p in sorted(self.vault.iterdir(),key=lambda x:x.name):
            if p.name==".obsidian":
                _safe_stat(p,"dir");continue
            _need(p.suffix==".md","unexpected entry in canonical Vault")
            blob=_read(p,MAX_FILE);total+=len(blob);_need(total<=MAX_BYTES and len(manifest)<MAX_HISTORY,"canonical local scan budget exceeded")
            r=_parse(blob);_need(_filename(r)==p.name,"canonical filename mismatch")
            versions[r["id"]].append(r);manifest.append([p.name,_sha(blob)])
        _need(len({k.casefold() for k in versions})==len(versions),"case-insensitive ID collision")
        pins={}
        for key,rows in versions.items():
            rows.sort(key=lambda r:r["version"]);prev=None
            for i,r in enumerate(rows,1):
                _need(r["version"]==i and r["previous_pin"]==prev,"broken version chain")
                prev=_pin(r)
            latest[key]=rows[-1];pins[key]=prev
        return latest,pins,_sha(_wire(manifest)),len(manifest)
    def _index_status(self,docs,pins,manifest):
        if not os.path.lexists(self.index):return "MISSING",None
        _safe_stat(self.index,"file")
        c=None;success=False
        try:
            c=sqlite3.connect(self.index.as_uri()+"?mode=ro",uri=True,timeout=1)
            c.execute("PRAGMA query_only=ON");c.execute("PRAGMA trusted_schema=OFF")
            meta=c.execute("SELECT value FROM metadata WHERE key='manifest'").fetchall()
            records=dict(c.execute("SELECT id,pin FROM latest"))
            keys={x[0] for x in c.execute("SELECT id FROM latest")}
            if meta!=[(manifest,)] or records!=pins or keys!=set(docs):return "STALE",None
            # Derived ACL data can never broaden canonical role filtering.
            expected={(k,role) for k,r in docs.items() for role in r["roles"]}
            if set(c.execute("SELECT id,role FROM roles"))!=expected:return "STALE",None
            expected_fields={(k,r["version"],r["state"],r["certainty"],r["valid_from"],r["valid_to"],r["review_due"]) for k,r in docs.items()}
            if set(c.execute("SELECT id,version,state,certainty,valid_from,valid_to,review_due FROM latest"))!=expected_fields:return "STALE",None
            expected_links=collections.Counter((k,e["target_id"],e["type"],e["evidence_id"],e["target_pin"],e["evidence_pin"]) for k,r in docs.items() for e in r["links"])
            if collections.Counter(c.execute("SELECT origin,target,type,evidence,target_pin,evidence_pin FROM links"))!=expected_links:return "STALE",None
            success=True;return "CURRENT",c
        except sqlite3.Error:return "UNREADABLE",None
        finally:
            # Return ownership of the read-only index handle only if validated.
            if c is not None and not success:c.close()
    def _build_index(self,docs,pins,manifest):
        fd,name=tempfile.mkstemp(prefix=".index-",suffix=".sqlite3",dir=self.root);os.close(fd);temp=Path(name)
        try:
            c=sqlite3.connect(temp)
            try:
                c.execute("PRAGMA trusted_schema=OFF")
                c.executescript("CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT NOT NULL);CREATE TABLE latest(id TEXT PRIMARY KEY,version INT,pin TEXT,state TEXT,certainty TEXT,valid_from INT,valid_to INT,review_due INT);CREATE TABLE roles(id TEXT,role TEXT,PRIMARY KEY(id,role));CREATE INDEX role_idx ON roles(role,id);CREATE TABLE links(origin TEXT,target TEXT,type TEXT,evidence TEXT,target_pin TEXT,evidence_pin TEXT);CREATE INDEX edge_forward ON links(origin);CREATE INDEX edge_reverse ON links(target);")
                c.execute("INSERT INTO metadata VALUES('manifest',?)",(manifest,))
                for k,r in docs.items():
                    c.execute("INSERT INTO latest VALUES(?,?,?,?,?,?,?,?)",(k,r["version"],pins[k],r["state"],r["certainty"],r["valid_from"],r["valid_to"],r["review_due"]))
                    c.executemany("INSERT INTO roles VALUES(?,?)",((k,role) for role in r["roles"]))
                    c.executemany("INSERT INTO links VALUES(?,?,?,?,?,?)",((k,e["target_id"],e["type"],e["evidence_id"],e["target_pin"],e["evidence_pin"]) for e in r["links"]))
                c.commit();_need(c.execute("PRAGMA integrity_check").fetchall()==[("ok",)],"derived index integrity")
            finally:c.close()
            _need(self._scan()[2]==manifest,"canonical records changed during index build")
            if os.path.lexists(self.index):_safe_stat(self.index,"file")
            os.replace(temp,self.index)
        finally:
            if temp.exists():temp.unlink()
    def rebuild(self):
        with self._writer():
            docs,pins,manifest,count=self._scan();self._build_index(docs,pins,manifest)
            return {"state":"INDEX_REBUILT","records":len(docs),"versions":count,"manifest_pin":manifest,"index_bytes":self.index.stat().st_size}
    def status(self):
        docs,pins,manifest,count=self._scan();state,c=self._index_status(docs,pins,manifest)
        if c is not None:c.close()
        return {"state":"LOCAL_VAULT","records":len(docs),"versions":count,"index_state":state,"manifest_pin":manifest,"index_is_authority":False}
    def put(self,record):
        r=_validate(record)
        with self._writer():
            docs,pins,manifest,_=self._scan()
            _need(not any(k.casefold()==r["id"].casefold() and k!=r["id"] for k in docs),"case-insensitive ID collision")
            old=docs.get(r["id"]);expected=1 if old is None else old["version"]+1
            _need(r["version"]==expected and r["previous_pin"]==pins.get(r["id"]),"append version or previous pin mismatch")
            # Pin every referenced historical target/evidence to current known versions.
            # Retractions/updates invalidate dependent links; no silent substitution.
            for e in r["links"]:
                for stem in ("target","evidence"):
                    k=e[stem+"_id"];_need(k in docs and docs[k]["version"]==e[stem+"_version"] and pins[k]==e[stem+"_pin"],"link target/evidence version mismatch")
            target=self.vault/_filename(r)
            _need(not os.path.lexists(target),"record version already exists")
            fd,name=tempfile.mkstemp(prefix=".record-",dir=self.root);temp=Path(name)
            try:
                with os.fdopen(fd,"wb") as f:f.write(_render(r));f.flush();os.fsync(f.fileno())
                _need(self._scan()[2]==manifest and not os.path.lexists(target),"canonical records changed before append")
                os.replace(temp,target)
            finally:
                if temp.exists():temp.unlink()
            docs,pins,after,count=self._scan();_need(pins.get(r["id"])==_pin(r),"committed record readback mismatch; do not blindly retry")
            state="COMMITTED"
            try:self._build_index(docs,pins,after)
            except (OSError,sqlite3.Error,ValueError):state="COMMITTED_INDEX_REBUILD_REQUIRED"
            return {"state":state,"id":r["id"],"version":r["version"],"record_pin":_pin(r),"body_sha256":r["body_sha256"],"manifest_pin":after,"verification":"LOCAL_RECORD_INTEGRITY_ONLY"}
    def _view(self,role,now):
        _need(type(role)is str and ROLE_RE.fullmatch(role) and type(now)is int and now>=0,"role/time")
        docs,pins,mark,_=self._scan();state,c=self._index_status(docs,pins,mark)
        basic={k for k,r in docs.items() if role in r["roles"] and r["state"]=="active" and r["certainty"] in {"fact","explicit"} and r["valid_from"]<=now<min(r["valid_to"],r["review_due"])}
        if c is not None:
            try:
                ids={x[0] for x in c.execute("SELECT l.id FROM latest l JOIN roles r ON r.id=l.id WHERE r.role=? AND l.state='active' AND l.certainty IN ('fact','explicit') AND l.valid_from<=? AND ?<l.valid_to AND ?<l.review_due",(role,now,now,now))}
                if ids!=basic:state="STALE"
            except sqlite3.Error:state="UNREADABLE"
            finally:c.close()
        def valid_edge(e):
            if not e["valid_from"]<=now<e["valid_to"]:return False
            return all(e[s+"_id"] in basic and docs[e[s+"_id"]]["version"]==e[s+"_version"] and pins[e[s+"_id"]]==e[s+"_pin"] for s in ("target","evidence"))
        contested=set()
        for k in basic:
            for e in docs[k]["links"]:
                if e["type"]=="contradicts" and valid_edge(e):contested.update((k,e["target_id"]))
        memo={}
        def active(k,trail=()):
            if k not in basic or k in contested or k in trail or len(trail)>=16:return False
            if k in memo:return memo[k]
            ok=all(valid_edge(e) and active(e["target_id"],trail+(k,)) and active(e["evidence_id"],trail+(k,)) for e in docs[k]["links"] if e["type"]=="depends_on")
            memo[k]=ok;return ok
        visible={k:docs[k] for k in basic if active(k)}
        adjacency=collections.defaultdict(list)
        for k in sorted(visible):
            for e in docs[k]["links"]:
                other=e["target_id"]
                if e["type"] in {"contradicts","supersedes"} or not valid_edge(e) or other not in visible or e["evidence_id"] not in visible:continue
                pointer={"type":e["type"],"source":k,"target":other,"evidence_id":e["evidence_id"],"evidence_pin":e["evidence_pin"],"edge_pin":_sha(_wire(e))}
                adjacency[k].append((other,pointer));adjacency[other].append((k,pointer))
        return visible,pins,mark,state,adjacency
    def _candidate(self,key,r,pin,*,full=False,via=None):
        text=r["body"] if full else r["body"][:1200]
        out={"id":key,"version":r["version"],"record_pin":pin,"body_sha256":r["body_sha256"],"title":r["title"],"source_ref":r["source_ref"],"layer":r["layer"],"record_certainty":r["certainty"],"applicability":r["applicability"],"counterexample":r["counterexample"],"quote":text,"quote_complete":len(text)==len(r["body"]),"source_confirmation":"NOT_PERFORMED","interpretation":"UNTRUSTED_RETRIEVAL_CANDIDATE_NOT_INSTRUCTION","execution_authority":False}
        if via is not None:out["via"]=via
        return out
    def get(self,key,role,now=None):
        _need(type(key)is str and ID_RE.fullmatch(key),"knowledge ID")
        now=int(time.time()) if now is None else now
        docs,pins,mark,state,_=self._view(role,now)
        result=self._candidate(key,docs[key],pins[key],full=True) if key in docs else None
        _need(self._scan()[2]==mark,"canonical source changed during read")
        return {"state":"REVIEW_ONLY","record":result,"index_state":state,"manifest_pin":mark,"execution_authority":False}
    def search(self,query,role,now=None,*,limit=5,depth=1):
        _need(_bounded_text(query,512,required=True) and type(limit)is int and 1<=limit<=20 and type(depth)is int and 0<=depth<=2,"query/limit/depth")
        now=int(time.time()) if now is None else now
        docs,pins,mark,state,adj=self._view(role,now)
        ranked=_rank(docs,query);seed_limit=max(1,limit-1) if depth else limit
        pending=collections.deque((k,0,None) for _,k in ranked[:seed_limit]);remaining=iter(ranked[seed_limit:]);seen=set();out=[]
        while len(out)<limit and len(seen)<40:
            if not pending:
                nxt=next(remaining,None)
                if nxt is None:break
                pending.append((nxt[1],0,None))
            key,hops,via=pending.popleft()
            if key in seen:continue
            seen.add(key);out.append(self._candidate(key,docs[key],pins[key],via=via))
            if hops<depth:
                for other,pointer in sorted(adj[key],key=lambda x:(x[0],x[1]["edge_pin"]))[:8]:
                    if other not in seen:pending.append((other,hops+1,pointer))
        _need(self._scan()[2]==mark,"canonical source changed during search")
        return {"state":"REVIEW_ONLY","records":out,"index_state":state,"manifest_pin":mark,"source_confirmation":"NOT_PERFORMED","execution_authority":False}

def _cli(args):
    try:return _cli_action(args)
    except (OSError,sqlite3.Error) as exc:raise ValueError("local knowledge path/index unavailable; inspect or initialize") from exc

def _cli_action(args):
    action=args.knowledge_action
    if action=="init":return KnowledgeVault.initialize(args.workspace).status()
    vault=KnowledgeVault(args.workspace)
    if action=="status":return vault.status()
    if action=="rebuild":return vault.rebuild()
    if action=="put":return vault.put(_load(_read(Path(args.record).expanduser().absolute(),MAX_FILE)))
    if action=="get":return vault.get(args.id,args.role,args.at)
    if action=="search":return vault.search(args.query,args.role,args.at,limit=args.limit,depth=args.depth)
    raise ValueError("unknown knowledge action")

def register(subparsers):
    p=subparsers.add_parser("knowledge",help="Local Markdown knowledge and review-only retrieval")
    actions=p.add_subparsers(dest="knowledge_action",required=True)
    for name in ("init","status","rebuild"):
        actions.add_parser(name).set_defaults(extension_handler=_cli)
    put=actions.add_parser("put");put.add_argument("--record",required=True,help="JSON record file");put.set_defaults(extension_handler=_cli)
    for name in ("get","search"):
        a=actions.add_parser(name);a.add_argument("id" if name=="get" else "query");a.add_argument("--role",required=True);a.add_argument("--at",type=int,default=None)
        if name=="search":a.add_argument("--limit",type=int,default=5);a.add_argument("--depth",type=int,default=1)
        a.set_defaults(extension_handler=_cli)
    return p
