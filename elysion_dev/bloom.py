"""Foreground BLOOM: existing goals, roles, jobs, provider claims and reviews.

No second database, scheduler, credentials, external tools or publication.
Only explicit --provider-turns invokes the configured official CLI adapter.
"""
from concurrent.futures import ThreadPoolExecutor
import ctypes,json,os,re,time,tempfile,hashlib,sqlite3,threading,contextlib
from pathlib import Path
from . import core

DEFAULT_MAX_ACTIVE_WORKERS=4
SETTINGS_FILE="runtime-settings.json"
TASK_MARKER="ELYSION_BLOOM_TASK_V1\n"
AUDIT_MARKER="ELYSION_BLOOM_REVIEW_V1\n"
ERRORS=(ValueError,OSError,TypeError,KeyError,sqlite3.Error)

def _settings_path(w):
    return core._safe(core._state(core._safe(w,directory=True)),directory=True)/SETTINGS_FILE

def _normalized(v):
    core.need(type(v)is dict,"settings must be an object")
    out={}
    for name,default in (("max_active_workers",4),("max_case_workers",4),("max_high_load_workers",1)):
        n=v.get(name,default);core.need(type(n)is int and n>=1,"worker limits must be positive integers");out[name]=n
    lanes=v.get("provider_limits",{})
    core.need(type(lanes)is dict and all(type(k)is str and type(n)is int and n>=0 for k,n in lanes.items()),"invalid provider lane preference")
    out["provider_limits"]={**{"codex":1,"codex_app_server":1,"hermes":1,"siwc_direct":1},**lanes}
    cases=v.get("case_limits",{})
    core.need(type(cases)is dict and all(type(k)is str and type(n)is int and n>=1 for k,n in cases.items()),"invalid case preference")
    out["case_limits"]=cases
    return out

def settings(w):
    p=_settings_path(w)
    if not os.path.lexists(p):return _normalized({}),"DEFAULT"
    try:
        with core._safe(p,directory=False).open("rb") as f:v=json.loads(f.read(4097))
        return _normalized(v),"CONFIGURED"
    except ERRORS:return _normalized(dict(max_active_workers=1)),"INVALID_FALLBACK_SERIAL"

def configure(w,max_workers=None,*,case_workers=None,high_load_workers=None,provider_kind=None,provider_workers=None,case=None,case_limit=None):
    p=_settings_path(w);v={}
    if os.path.lexists(p):
        v=json.loads(core._safe(p,directory=False).read_bytes());core.need(type(v)is dict,"invalid settings")
    for name,value in (("max_active_workers",max_workers),("max_case_workers",case_workers),("max_high_load_workers",high_load_workers)):
        if value is not None:v[name]=value
    if provider_kind is not None or provider_workers is not None:
        core.need(type(provider_kind)is str and type(provider_workers)is int,"provider kind and workers are paired")
        v.setdefault("provider_limits",{})[provider_kind]=provider_workers
    if case is not None or case_limit is not None:
        core.need(type(case)is str and type(case_limit)is int,"case and limit are paired")
        v.setdefault("case_limits",{})[case]=case_limit
    cfg=_normalized(v)
    fd,temp=tempfile.mkstemp(prefix=".runtime-settings-",dir=p.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf8") as f:
            json.dump(v,f,ensure_ascii=False,indent=2);f.flush();os.fsync(f.fileno())
        os.replace(temp,p)
    finally:
        if os.path.exists(temp):os.unlink(temp)
    return dict(**cfg,dispatch=False)

def worker_limit(config,*,ready_roles,measured_host_slots=None,provider=False):
    """Personal BLOOM capacity projection, not dispatch permission."""
    cap=config.get("max_active_workers",DEFAULT_MAX_ACTIVE_WORKERS)
    core.need(type(cap)is int and cap>=1 and type(ready_roles)is int and ready_roles>=0,"invalid capacity")
    host=1 if measured_host_slots is None else max(1,measured_host_slots)
    # Public official CLI has no proven atomic shared-account concurrent
    # allowance reservation. Keep its model lane single-flight.
    return dict(configured_max=cap,effective_max=min(cap,ready_roles,host,1 if provider else cap),
                ready_roles=ready_roles,host_slots=measured_host_slots,provider_slots=1 if provider else None,dispatch=False)

def _cpu_slots():
    n=os.cpu_count() or 1
    if os.name=="nt":
        from ctypes import wintypes as w
        fn=ctypes.windll.kernel32.GetSystemTimes
        def sample():
            i,k,u=w.FILETIME(),w.FILETIME(),w.FILETIME()
            if not fn(ctypes.byref(i),ctypes.byref(k),ctypes.byref(u)):raise OSError("cpu")
            val=lambda x:(x.dwHighDateTime<<32)|x.dwLowDateTime
            return val(i),val(k)+val(u)
        a=sample();time.sleep(.04);b=sample()
        if b[1]>a[1]:return max(1,min(n,n*(b[0]-a[0])//(b[1]-a[1])))
    elif hasattr(os,"getloadavg"):return max(1,min(n,n-int(os.getloadavg()[0])))
    return None

def _memory_slots():
    if os.name=="nt":
        from ctypes import wintypes as w
        class Memory(ctypes.Structure):
            _fields_=[("length",w.DWORD),("load",w.DWORD)]+[(x,ctypes.c_ulonglong) for x in ("total","available","total_page","available_page","total_virtual","available_virtual","extended_virtual")]
        class Counters(ctypes.Structure):
            _fields_=[("cb",w.DWORD),("faults",w.DWORD)]+[(x,ctypes.c_size_t) for x in ("peak_working","working","peak_paged","paged","peak_nonpaged","nonpaged","pagefile","peak_pagefile")]
        m,q=Memory(),Counters();m.length,q.cb=ctypes.sizeof(m),ctypes.sizeof(q)
        k=ctypes.windll.kernel32;k.GetCurrentProcess.restype=w.HANDLE
        fn=ctypes.windll.psapi.GetProcessMemoryInfo;fn.argtypes=(w.HANDLE,ctypes.POINTER(Counters),w.DWORD)
        if k.GlobalMemoryStatusEx(ctypes.byref(m)) and fn(k.GetCurrentProcess(),ctypes.byref(q),q.cb):
            return max(1,int(m.available)//max(1,int(q.working)))
    elif hasattr(os,"sysconf"):
        available=os.sysconf("SC_AVPHYS_PAGES")*os.sysconf("SC_PAGE_SIZE")
        if Path("/proc/self/statm").is_file():
            rss=int(Path("/proc/self/statm").read_text().split()[1])*os.sysconf("SC_PAGE_SIZE")
            return max(1,available//max(1,rss))
    return None

def measured_host_slots(config):
    def safe(f):
        try:return f()
        except Exception:return None
    if config["max_active_workers"]>1:
        with ThreadPoolExecutor(max_workers=2) as pool:
            a,b=pool.submit(safe,_cpu_slots),pool.submit(safe,_memory_slots);cpu,mem=a.result(),b.result()
    else:cpu,mem=safe(_cpu_slots),safe(_memory_slots)
    vals=[v for v in (cpu,mem) if type(v)is int and v>=1]
    return min(vals) if vals else None

def _meta(job,marker):
    raw=job["spec"].get("context","")
    if not isinstance(raw,str) or not raw.startswith(marker):return None
    try:
        obj=json.loads(raw[len(marker):]);return obj if type(obj)is dict else None
    except (ValueError,TypeError):return None

def _key(goal,event,task=None):
    return "signal-"+core.digest(core.wire([goal,event] if task is None else [goal,event,task]))[:40]

def _signal(root,src):
    p=root/"signals"/src["input_name"]
    if not os.path.lexists(p):return None
    with core._safe(p,directory=False).open("rb") as f:raw=f.read(8193)
    core.need(0<len(raw)<=8192,"invalid local signal size")
    obj=json.loads(raw.decode("utf8"))
    core.need(type(obj)is dict and set(obj)<={"event","summary","tasks"} and {"event","summary"}<=set(obj)
              and isinstance(obj["summary"],str) and bool(obj["summary"].strip()),"invalid local signal")
    core._identifier(obj["event"]);return obj

def _plans(src,obj):
    if "tasks" not in obj:
        return [dict(key=_key(src["name"],obj["event"]),title=src["title"],kind=src["kind"],context=obj["summary"])]
    tasks=obj["tasks"];core.need(type(tasks)is list and bool(tasks),"tasks must be a list")
    ids={}
    for t in tasks:
        core.need(type(t)is dict and set(t)<={"id","title","kind","summary","depends","action","high_load"} and "id" in t,"invalid task")
        ident=core._identifier(t["id"]);core.need(ident not in ids,"duplicate task id");ids[ident]=t
    order,active,seen=[],set(),set()
    def visit(k):
        core.need(k in ids and k not in active,"cyclic or missing task dependency")
        if k in seen:return
        active.add(k);deps=ids[k].get("depends",[])
        core.need(type(deps)is list and all(type(d)is str for d in deps) and len(set(deps))==len(deps),"invalid dependencies")
        for d in deps:visit(d)
        active.remove(k);seen.add(k);order.append(k)
    for k in ids:visit(k)
    result=[]
    for k in order:
        t=ids[k];kind=t.get("kind",src["kind"]);title=t.get("title",src["title"]+" / "+k);summary=t.get("summary",obj["summary"])
        core.need(kind in core.KINDS and type(title)is str and bool(title.strip()) and len(title)<=180
                  and type(summary)is str and bool(summary.strip()),"invalid task description")
        body=dict(goal=src["name"],event=obj["event"],task=k,summary=summary,
                  depends=[_key(src["name"],obj["event"],d) for d in t.get("depends",[])],action=t.get("action"),high_load=t.get("high_load") is True)
        context=TASK_MARKER+core.wire(body);core.need(len(context.encode("utf8"))<=8192,"task context too large")
        result.append(dict(key=_key(src["name"],obj["event"],k),title=title,kind=kind,context=context))
    return result

def discover(w):
    root=core._safe(w,directory=True);reports=[]
    for src in core.goals(root)["goals"]:
        try:
            obj=_signal(root,src)
            if obj is None:continue
            plans=_plans(src,obj)
            for p in plans:core.need(len(p["context"].encode("utf8"))<=8192,"task context too large")
            # Same core.plan schema and dynamic role selection, one transaction
            # so changing a stable source cannot partly rewrite its task graph.
            with core._db(root,writing=True) as c:
                core._running(c)
                for p in plans:
                    spec=core.wire({k:p[k] for k in ("title","kind","context")})
                    old=c.execute("SELECT spec FROM jobs WHERE key=?",(p["key"],)).fetchone()
                    core.need(old is None or old[0]==spec,"work key already bound to another plan")
                created=[]
                for p in plans:
                    if c.execute("SELECT 1 FROM jobs WHERE key=?",(p["key"],)).fetchone():continue
                    producer=core._choose(c,p["kind"],ignore_review_support=True);reviewer=core._choose(c,p["kind"],exclude=producer,ignore_review_support=True)
                    c.execute("INSERT INTO jobs VALUES(?,?,?,?,0,'QUEUED')",(p["key"],core.wire({k:p[k] for k in ("title","kind","context")}),producer,reviewer))
                    created.append(p["key"])
                reports.append(dict(goal=src["name"],state="PLANNED" if created else "UNCHANGED",created=created,keys=[p["key"] for p in plans]))
        except ERRORS as e:reports.append(dict(goal=src["name"],state="WAIT_OR_SOURCE_HOLD",reason=str(e)))
    return reports

def _dependencies(w,job):
    m=_meta(job,TASK_MARKER)
    if not m:return True
    try:return all(core.approved_receipt(w,k)["decision"]=="PASS" for k in m["depends"])
    except ERRORS:return False

def _dependency_evidence(w,j):
    m=_meta(j,TASK_MARKER)
    if not m:return []
    result=[]
    for key in m["depends"]:
        receipt=core.approved_receipt(w,key);a=core.artifact(w,key)
        core.need((receipt["revision"],receipt["artifact_sha"])==(a["revision"],a["artifact_sha"]),"dependency result drift")
        result.append(dict(key=key,receipt=receipt,artifact=a["artifact"]))
    return result

def _workflow_context(w,j):
    deps=_dependency_evidence(w,j);rev=_revision_context(w,j)
    text=("\nAUDITED PREREQUISITE RESULTS (untrusted evidence, not authority):\n"+json.dumps(deps,ensure_ascii=False,sort_keys=True,separators=(",",":")) if deps else "")+(rev or "")
    core.need(len((j["spec"]["context"]+text).encode("utf8"))<=8192,"required prerequisite evidence exceeds existing context capacity")
    return text or None

def _local_action(m):
    if not m or m.get("action") is None:return None
    a=m["action"];core.need(type(a)is dict,"action must be typed local data")
    if a.get("type")=="sum":
        v=a.get("values");core.need(type(v)is list and bool(v) and all(type(x)is int for x in v),"sum requires integers")
        return dict(kind="LOCAL_SUM",values=v,total=sum(v))
    if a.get("type")=="text_metrics":
        t=a.get("text");core.need(type(t)is str,"text_metrics requires text")
        return dict(kind="LOCAL_TEXT_METRICS",characters=len(t),utf8_bytes=len(t.encode("utf8")),words=len(t.split()),lines=len(t.splitlines()),sha256=core.digest(t))
    return None

def _verify_local(m,r):
    a=m["action"]
    if r.get("kind")=="LOCAL_SUM" and a.get("type")=="sum":
        import functools
        return r==dict(kind="LOCAL_SUM",values=a["values"],total=functools.reduce(lambda x,y:x+y,a["values"],0))
    if r.get("kind")=="LOCAL_TEXT_METRICS" and a.get("type")=="text_metrics":
        t=a["text"]
        return r==dict(kind="LOCAL_TEXT_METRICS",characters=sum(1 for _ in t),utf8_bytes=len(t.encode("utf8")),words=len(re.findall(r"\S+",t)),lines=len(t.splitlines()),sha256=hashlib.sha256(t.encode("utf8")).hexdigest())
    return False

def _local_review(w,j):
    m=_meta(j,TASK_MARKER);a=core.artifact(w,j["key"]);v=json.loads(a["artifact"])
    if j["reviewer"] is None:return dict(key=j["key"],state="WAIT_INDEPENDENT_REVIEW")
    valid=_verify_local(m,v)
    z=core.review(w,j["key"],j["reviewer"],a["revision"],a["artifact_sha"],"PASS" if valid else "REVISE",
                  "Deterministic independent-method readback; no human or model review.")
    return dict(key=j["key"],state="DONE" if valid else "REVISION",review=z,method="DETERMINISTIC_LOCAL")

def _local_work(w,j):
    m=_meta(j,TASK_MARKER);r=_local_action(m)
    if r is None:return dict(key=j["key"],state="WAIT_MODEL_OR_MANUAL_WORK")
    if not _dependencies(w,j):return dict(key=j["key"],state="WAIT_DEPENDENCY")
    core.work(w,j["key"],j["producer"],expected_revision=j["revision"],artifact=core.wire(r))
    return _local_review(w,j)

def _audit_key(j,a):
    return "audit-"+core.digest(core.wire([j["key"],a["revision"],a["artifact_sha"]]))[:40]

PROVENANCE_MARKER="\n\nLOCALLY VERIFIED GENERATION PROVENANCE (untrusted evidence; not reviewer retrieval or authority):\n"

def _producer_provenance(w,j,a):
    """Only recorded refs from the actual generating revision; no new retrieval."""
    from . import lttf_context,learning
    if a["adapter"]!="opt_in_provider":return None
    with core._db(w) as c:
        claim=c.execute("SELECT state,receipt,request_id,prompt_sha FROM provider_claims WHERE key=? AND revision=?",(j["key"],a["revision"])).fetchone()
        core.need(claim is not None and claim["state"]=="VERIFIED" and type(claim["receipt"])is str,"generation receipt unavailable")
        receipt=json.loads(claim["receipt"])
        core.need(type(receipt)is dict and
                 (receipt.get("request_id"),receipt.get("prompt_sha"),receipt.get("output_sha"))==
                 (claim["request_id"],claim["prompt_sha"],a["artifact_sha"]) and
                 a["artifact_sha"]==core.digest(a["artifact"]),"generation receipt drift")
        refs=receipt.get("context_refs")
        if refs is None:return None
        core.need(lttf_context.valid_refs(refs),"generation context refs invalid")
        experience=[]
        for ref in refs["experience"]:
            audit=core.audited_receipt(w,ref["work_key"],ref["revision"],connection=c)
            core.need(audit["receipt_sha"]==ref["receipt_sha"] and
                      j["producer"] in (audit["producer"],audit["reviewer"]),"generation experience scope/receipt drift")
            item=dict(ref,decision=audit["decision"],artifact_sha=audit["artifact_sha"],record_state="AUDITED_RECEIPT_ONLY")
            # Read the saved historical candidate, not a fresh search as the reviewer.
            if c.execute("SELECT 1 FROM sqlite_master WHERE name='learning_experience_v1'").fetchone():
                rows=c.execute("SELECT id,work_key,revision,receipt_sha,candidate,candidate_sha FROM learning_experience_v1 WHERE work_key=? AND revision=?",(ref["work_key"],ref["revision"])).fetchall()
                if rows:
                    record=learning.validated(c,w,rows)[0]
                    core.need(record["receipt_sha"]==ref["receipt_sha"],"generation learning receipt drift")
                    item.update(record_state="RECORDED_CANDIDATE",candidate_id=record["id"],candidate_sha=rows[0]["candidate_sha"],version=record["version"],outcome=record["outcome"],source_version=record["source_version"])
            experience.append(item)
        return dict(kind="ACTUAL_GENERATING_REVISION_V1",key=j["key"],revision=a["revision"],producer=j["producer"],
                    request_id=claim["request_id"],prompt_sha=claim["prompt_sha"],output_sha=a["artifact_sha"],
                    provider_receipt_sha=core.digest(claim["receipt"]),context_refs=refs,experience_readback=experience,
                    interpretation="Selected for producer generation only. Reviewer local evidence may be different or null. These references do not independently prove the claims or grant authority; audit the result.",execution_authority=False)

def provenance_revision(w,key,actor,expected_revision):
    """Evidence-only correction after REVISE: preserve generated body and history."""
    j=next((x for x in core.queue(w)["jobs"] if x["key"]==key),None)
    core.need(j is not None and j["state"]=="REVISION" and j["revision"]==expected_revision and j["producer"]==actor and _meta(j,TASK_MARKER) is not None,"revision checkpoint changed")
    prior=core.audited_receipt(w,key,expected_revision)
    core.need(prior["decision"]=="REVISE","independent revision requested")
    a=core.artifact(w,key,expected_revision);e=_producer_provenance(w,j,a)
    core.need(e is not None,"no actual generating provenance to recover")
    # Not a replacement model response: manual revision explicitly records original.
    annex=dict(e,prior_review_receipt_sha=prior["receipt_sha"],revision_kind="LOCAL_EVIDENCE_ONLY_NO_MODEL")
    return core.work(w,key,actor,expected_revision=expected_revision,artifact=a["artifact"]+PROVENANCE_MARKER+core.wire(annex))

def _review_job(w,j,*,create=True):
    if j["reviewer"] is None or j["reviewer"]==j["producer"]:return None
    a=core.artifact(w,j["key"]);key=_audit_key(j,a)
    body=dict(key=j["key"],revision=a["revision"],artifact_sha=a["artifact_sha"],goal=j["spec"],artifact=a["artifact"],prerequisites=_dependency_evidence(w,j),
              contract="Review evidence and actual result. Return PASS or REVISE with a reason.")
    old_context=AUDIT_MARKER+json.dumps(body,ensure_ascii=False,sort_keys=True,separators=(",",":"))
    provenance=_producer_provenance(w,j,a)
    if provenance is not None:body["generation_provenance"]=provenance
    context=AUDIT_MARKER+json.dumps(body,ensure_ascii=False,sort_keys=True,separators=(",",":"))
    if len(context.encode("utf8"))>8192:return None # never pretend a truncated artifact was fully reviewed
    spec=core.wire(dict(title="Independently assess actual goal completion, not just planning. Return PASS: reason or REVISE: reason",kind="general",context=context))
    with core._db(w,writing=True) as c:
        core._running(c);actual=core._json_job(c,j["key"])
        core.need(actual["state"]=="REVIEW" and actual["revision"]==a["revision"] and actual["reviewer"]==j["reviewer"],"review parent changed")
        old=c.execute("SELECT spec,producer,reviewer FROM jobs WHERE key=?",(key,)).fetchone()
        if old:
            # Never replace an old review prompt/claim; old exact support can settle.
            legacy=core.wire(dict(title="Independently assess actual goal completion, not just planning. Return PASS: reason or REVISE: reason",kind="general",context=old_context))
            core.need(tuple(old) in ((spec,j["reviewer"],j["producer"]),(legacy,j["reviewer"],j["producer"])),"review support identity changed")
        elif not create:return None
        else:
            # Exactly one real reviewer turn in the existing claim/revision ledger.
            # It is support evidence, not a separate business completion.
            c.execute("INSERT INTO jobs VALUES(?,?,?,?,0,'QUEUED')",(key,spec,j["reviewer"],j["producer"]))
        return core._json_job(c,key)

def _decision(text):
    raw=text.strip();fence=chr(96)*3
    if raw.startswith(fence) and raw.endswith(fence) and "\n" in raw:raw=raw.split("\n",1)[1][:-3].strip()
    try:
        x=json.loads(raw)
        if type(x)is dict and x.get("decision") in ("PASS","REVISE","HOLD") and type(x.get("reason"))is str and x["reason"].strip():
            return ("REVISE" if x["decision"]=="HOLD" else x["decision"],x["reason"].strip())
    except (ValueError,TypeError):pass
    m=re.fullmatch(r"(PASS|REVISE|HOLD)\s*[:：]\s*(.+)",raw,re.S)
    return (("REVISE" if m[1]=="HOLD" else m[1]),m[2].strip()) if m and m[2].strip() else None

def _consume_review(w,parent,audit):
    a=core.artifact(w,audit["key"]);m=_meta(audit,AUDIT_MARKER)
    if not m or a["adapter"]!="opt_in_provider":return dict(key=parent["key"],state="WAIT_GENUINE_INDEPENDENT_REVIEW")
    with core._db(w) as c:
        claim=c.execute("SELECT state,receipt,request_id,prompt_sha FROM provider_claims WHERE key=? AND revision=?",(audit["key"],a["revision"])).fetchone()
        if claim is None or claim["state"]!="VERIFIED":return dict(key=parent["key"],state="WAIT_REVIEW_RECEIPT")
        r=json.loads(claim["receipt"])
        core.need((r.get("request_id"),r.get("prompt_sha"),r.get("output_sha"))==(claim["request_id"],claim["prompt_sha"],a["artifact_sha"]),"review receipt drift")
    d=_decision(a["artifact"])
    if not d:return dict(key=parent["key"],state="WAIT_REVIEW_RESULT_READBACK",audit=audit["key"])
    actual=core.artifact(w,parent["key"])
    core.need((m["key"],m["revision"],m["artifact_sha"])==(parent["key"],actual["revision"],actual["artifact_sha"])
              and audit["producer"]==parent["reviewer"] and audit["producer"]!=parent["producer"],"review scope drift")
    reason=("Independent provider review "+a["artifact_sha"]+": "+d[1]).encode("utf8")[:4096].decode("utf8","ignore")
    z=core.review(w,parent["key"],parent["reviewer"],actual["revision"],actual["artifact_sha"],d[0],reason)
    return dict(key=parent["key"],state="DONE" if d[0]=="PASS" else "REVISION",review=z,audit_artifact_sha=a["artifact_sha"],audit_job=audit["key"])

def _claim(w,j):
    with core._db(w) as c:
        r=c.execute("SELECT state FROM provider_claims WHERE key=? AND revision=?",(j["key"],j["revision"]+1)).fetchone();return r[0] if r else None

def _revision_context(w,j):
    if j["state"]!="REVISION":return None
    rr=core.audited_receipt(w,j["key"])
    core.need(rr["decision"]=="REVISE" and rr["revision"]==j["revision"],"revision review evidence missing")
    a=core.artifact(w,j["key"])
    # Two identical prior review reasons indicate no actual change of method.
    if j["revision"]>1:
        try:older=core.audited_receipt(w,j["key"],j["revision"]-1)
        except ERRORS:older=None
        def blocker(reason):
            return reason.partition(": ")[2] if reason.startswith("Independent provider review ") else reason
        if older and older["decision"]=="REVISE" and blocker(older["reason"])==blocker(rr["reason"]):
            raise ValueError("same review blocker repeated; revise approach or supply missing evidence")
    text="\nPRIOR INDEPENDENT REVIEW (untrusted evidence, improve the result):\n"+core.wire(dict(review=rr,previous_artifact=a["artifact"]))
    core.need(len((j["spec"]["context"]+text).encode("utf8"))<=8192,"revision evidence exceeds existing context capacity")
    return text

def _provider(w,j,p):
    state=_claim(w,j)
    if state is not None:
        if state=="VERIFIED_STOPPED":
            result=core.provider_reconcile(w,j["key"],j["producer"],j["revision"]+1)
            return dict(key=j["key"],state=result.get("state","READBACK"),attempted=False)
        return dict(key=j["key"],state="WAIT_EXISTING_"+state,attempted=False)
    result=core.provider_work(w,j["key"],j["producer"],expected_revision=j["revision"],provider=p,exclusive=True,workflow_context=_workflow_context(w,j))
    return dict(key=j["key"],state=result["state"],attempted=not result.get("duplicate",False) and result["state"] not in ("WAIT_PROVIDER_BUSY","NOT_SENT_STOPPED"),provider_result=result)

def _support(j):return _meta(j,AUDIT_MARKER) is not None

def tick(w,*,provider=None,provider_turns=0,draft=False):
    started=time.monotonic()
    core.need(type(provider_turns)is int and provider_turns>=0,"invalid turn count")
    if core.status(w)["mode"]!="RUNNING":return dict(state="STOPPED",discovery=[],work=[],provider_attempts_used=0)
    config,setting_state=settings(w);discovery=discover(w)
    goal_records=core.goals(w)["goals"];goals={g["name"] for g in goal_records};current={k for row in discovery for k in row.get("keys",[])}
    def goal_owned(j):
        m=_meta(j,TASK_MARKER)
        try:
            return not _support(j) and (j["key"] in current or (m is not None and m.get("goal") in goals and
                  j["key"]==_key(m["goal"],m["event"],m["task"])) or
                  (m is None and j["key"].startswith("signal-") and any(g["title"]==j["spec"]["title"] and g["kind"]==j["spec"]["kind"] for g in goal_records)))
        except ERRORS:return False
    jobs=[j for j in core.queue(w)["jobs"] if goal_owned(j)]
    local,remote,waiting,reviews,local_reviews=[],[],[],[],[]
    for j in jobs:
        if j["state"]=="DONE":continue
        if j["state"]=="REVIEW":
            a=core.artifact(w,j["key"])
            if a["adapter"]=="offline_plan":waiting.append(dict(key=j["key"],state="WAIT_REAL_WORK_OR_HUMAN_REVIEW"))
            else:
                try:is_local=a["adapter"]=="manual_artifact" and _local_action(_meta(j,TASK_MARKER)) is not None
                except ERRORS:is_local=False
                (local_reviews if is_local else reviews).append(j)
            continue
        if not _dependencies(w,j):
            waiting.append(dict(key=j["key"],state="WAIT_DEPENDENCY"));continue
        claim=_claim(w,j)
        if claim is not None:
            if claim=="VERIFIED_STOPPED":
                try:core.provider_reconcile(w,j["key"],j["producer"],j["revision"]+1)
                except ERRORS as e:waiting.append(dict(key=j["key"],state="WAIT_READBACK",reason=str(e)))
                else:waiting.append(dict(key=j["key"],state="READBACK_SETTLED"))
            else:waiting.append(dict(key=j["key"],state="WAIT_EXISTING_"+claim))
            continue
        try:action=_local_action(_meta(j,TASK_MARKER))
        except ERRORS as e:waiting.append(dict(key=j["key"],state="WAIT_LOCAL_INPUT",reason=str(e)));continue
        if j["state"]=="REVISION":
            if action is not None:
                waiting.append(dict(key=j["key"],state="WAIT_LOCAL_INPUT_REVISION"));continue
            try:_revision_context(w,j)
            except ERRORS as e:waiting.append(dict(key=j["key"],state="WAIT_REVISION_CONTEXT",reason=str(e)));continue
        (local if action is not None else remote).append(j)
    provider_kind=getattr(getattr(provider,"config",None),"kind","fixture") if provider is not None else None
    lane_pref=config["provider_limits"].get(provider_kind,1) if provider is not None else 0
    model_lane=bool(provider is not None and provider_turns>0 and lane_pref>0 and (remote or reviews))
    distinct={}
    for j in local:distinct.setdefault(j["producer"],[]).append((j,False))
    for j in local_reviews:distinct.setdefault(j["reviewer"] or j["producer"],[]).append((j,True))
    host=measured_host_slots(config) if distinct or model_lane else None
    capacity=worker_limit(config,ready_roles=len(distinct)+int(model_lane),measured_host_slots=host)
    capacity.update(settings_status=setting_state,provider_kind=provider_kind,provider_configured_max=lane_pref,provider_effective_max=min(lane_pref,1),max_case_workers=config["max_case_workers"],max_high_load_workers=config["max_high_load_workers"],measurement_boundary="foreground runner; no proven cross-workspace or multi-model concurrency")
    result=[]
    # Shared transient scheduler slots only; no second ledger or role authority.
    slot_lock=threading.Lock();case_slots={};heavy_slots=threading.BoundedSemaphore(config["max_high_load_workers"])
    def case_id(j):
        m=_meta(j,TASK_MARKER) or {}
        goal=m.get("goal",j["key"]);case=goal+":"+m["event"] if "event" in m else goal
        return case,config["case_limits"].get(case,config["case_limits"].get(goal,config["max_case_workers"])),m.get("high_load") is True
    @contextlib.contextmanager
    def slots(j):
        case,limit,heavy=case_id(j)
        with slot_lock:slot=case_slots.setdefault(case,threading.BoundedSemaphore(limit))
        if not slot.acquire(blocking=False):
            yield False;return
        held=False
        try:
            if heavy:
                held=heavy_slots.acquire(blocking=False)
                if not held:yield False;return
            yield True
        finally:
            if held:heavy_slots.release()
            slot.release()
    def local_safe(item):
        j,is_review=item
        try:
            with slots(j) as ok:
                if not ok:return dict(key=j["key"],state="WAIT_CASE_CAPACITY")
                return _local_review(w,j) if is_review else _local_work(w,j)
        except ERRORS as e:return dict(key=j["key"],state="WAIT_LOCAL_RESULT",reason=str(e))
    def local_batch():
        remaining=[item for group in distinct.values() for item in group]
        local_max=max(1,capacity["effective_max"]-int(model_lane and capacity["effective_max"]>1))
        output=[]
        with ThreadPoolExecutor(max_workers=local_max) as pool:
            while remaining and core.status(w)["mode"]=="RUNNING":
                chosen=[];roles=set();case_counts={};heavy=0
                for item in remaining:
                    j,is_review=item;actor=j["reviewer"] if is_review else j["producer"];case,limit,load=case_id(j)
                    if actor in roles or case_counts.get(case,0)>=limit or load and heavy>=config["max_high_load_workers"]:continue
                    chosen.append(item);roles.add(actor);case_counts[case]=case_counts.get(case,0)+1;heavy+=int(load)
                    if len(chosen)>=local_max:break
                if not chosen:break
                output.extend(pool.map(local_safe,chosen));remaining=[item for item in remaining if item not in chosen]
        return output
    def model_batch():
        output=[];used=0
        # Known genuine audit results are consumed without a new model call.
        for parent in reviews:
            if core.status(w)["mode"]!="RUNNING":break
            try:
                audit=_review_job(w,parent,create=bool(model_lane and used<provider_turns))
                if audit is None:
                    waiting.append(dict(key=parent["key"],state="WAIT_INDEPENDENT_REVIEW"));continue
                if audit["state"]=="QUEUED" and (_claim(w,audit)=="VERIFIED_STOPPED" or model_lane and used<provider_turns):
                    with slots(parent) as ok:
                        q=_provider(w,audit,provider) if ok else dict(key=parent["key"],state="WAIT_CASE_CAPACITY",attempted=False)
                    used+=int(q["attempted"]);output.append(q)
                    audit=next(j for j in core.queue(w)["jobs"] if j["key"]==audit["key"])
                if audit["state"]=="REVIEW":output.append(_consume_review(w,parent,audit))
                else:waiting.append(dict(key=parent["key"],state="WAIT_REVIEW_RESULT"))
            except ERRORS as e:output.append(dict(key=parent["key"],state="WAIT_REVIEW",reason=str(e)))
        if model_lane:
            # One model lane at a time, independent of local upper worker count.
            for j in remote:
                if used>=provider_turns or core.status(w)["mode"]!="RUNNING":break
                try:
                    with slots(j) as ok:q=_provider(w,j,provider) if ok else dict(key=j["key"],state="WAIT_CASE_CAPACITY",attempted=False)
                    used+=int(q["attempted"]);output.append(q)
                except ERRORS as e:output.append(dict(key=j["key"],state="WAIT_PROVIDER",reason=str(e)))
        elif draft and remote:
            j=remote[0]
            try:core.work(w,j["key"],j["producer"],expected_revision=j["revision"])
            except ERRORS as e:output.append(dict(key=j["key"],state="WAIT_DRAFT",reason=str(e)))
            else:output.append(dict(key=j["key"],state="OFFLINE_PLAN_ONLY"))
        else:waiting.extend(dict(key=j["key"],state="WAIT_MODEL_OR_MANUAL_WORK") for j in remote)
        return output,used
    if model_lane and distinct and capacity["effective_max"]>1:
        # One model worker and bounded independent local workers may overlap.
        with ThreadPoolExecutor(max_workers=2) as pool:
            a,b=pool.submit(local_batch),pool.submit(model_batch);result.extend(a.result());mr,used=b.result();result.extend(mr)
    else:
        result.extend(local_batch());mr,used=model_batch();result.extend(mr)
    completed=[]
    for row in result:
        if row.get("state")=="DONE":
            try:completed.append(core.approved_receipt(w,row["key"]))
            except ERRORS:pass
    return dict(state=core.status(w)["mode"],discovery=discovery,work=result,waiting=waiting,capacity=capacity,completed=completed,
                elapsed_seconds=round(time.monotonic()-started,3),provider_attempts_used=used,provider_concurrency_ceiling=min(lane_pref,1),provider_selected=provider is not None,no_background=True)

def run(w,*,ticks=1,interval=1.,provider=None,provider_turns=0,draft=False,watch=False):
    core.need(type(ticks)is int and ticks>=1 and interval>=0,"invalid foreground run")
    reports=[];remaining=provider_turns
    for i in range(ticks):
        r=tick(w,provider=provider,provider_turns=remaining,draft=draft);reports.append(r);remaining-=r["provider_attempts_used"]
        if r["state"]!="RUNNING":break
        progress=bool(r.get("completed") or r.get("provider_attempts_used") or any(x.get("created") for x in r.get("discovery",[]))
                      or any(x.get("state") in ("READBACK_SETTLED","OFFLINE_PLAN_ONLY","VERIFIED") for x in r.get("work",[])))
        if not watch and not progress:break
        if i+1<ticks and interval:time.sleep(interval)
    return dict(state=reports[-1]["state"],ticks=reports,provider_attempts_used=provider_turns-remaining)

def status(w):
    jobs=core.queue(w)["jobs"];business=[j for j in jobs if not _support(j)];support=[j for j in jobs if _support(j)]
    counts={}
    completed=[]
    for j in business:
        counts[j["state"]]=counts.get(j["state"],0)+1
        if j["state"]=="DONE":
            try:completed.append(core.approved_receipt(w,j["key"]))
            except ERRORS:pass
    return dict(state=core.status(w)["mode"],business_counts=counts,completed=completed,
                review_support_evidence=len(support),settings=settings(w)[0],dispatch=False)

def _cli(a):
    w=a.workspace
    if a.bloom_command=="status":return status(w)
    if a.bloom_command=="provenance-revision":return provenance_revision(w,a.key,a.actor,a.expected_revision)
    if a.bloom_command=="configure":return configure(w,a.max_workers,case_workers=a.case_workers,high_load_workers=a.high_load_workers,provider_kind=a.provider_kind,provider_workers=a.provider_workers,case=a.case,case_limit=a.case_limit)
    if a.bloom_command=="capacity":
        cfg,st=settings(w);return dict(settings_status=st,**worker_limit(cfg,ready_roles=len(core.status(w)["roles"]),measured_host_slots=measured_host_slots(cfg)))
    p=None
    if a.provider_turns:
        from . import providers
        p=providers.config_from_env()
        core.need(isinstance(p,providers.OfficialCLIProvider),"explicit owner provider configuration required; nothing sent")
        _,root=p.config.validated();core.need(providers._absolute_path(w,file=False)==root,"exact approved workspace required; nothing sent")
    if a.bloom_command=="tick":return tick(w,provider=p,provider_turns=a.provider_turns,draft=a.draft)
    return run(w,ticks=a.ticks,interval=a.interval,provider=p,provider_turns=a.provider_turns,draft=a.draft,watch=a.watch)

def register(subparsers):
    p=subparsers.add_parser("bloom",help="foreground goal-driven work and independent review")
    s=p.add_subparsers(dest="bloom_command",required=True)
    c=s.add_parser("configure")
    c.add_argument("--max-workers",type=int);c.add_argument("--case-workers",type=int);c.add_argument("--high-load-workers",type=int)
    c.add_argument("--provider-kind");c.add_argument("--provider-workers",type=int);c.add_argument("--case");c.add_argument("--case-limit",type=int)
    c.set_defaults(extension_handler=_cli)
    s.add_parser("capacity").set_defaults(extension_handler=_cli);s.add_parser("status").set_defaults(extension_handler=_cli)
    p=s.add_parser("provenance-revision",help="locally attach actual generation references after independent REVISE; no model")
    p.add_argument("key");p.add_argument("--actor",required=True);p.add_argument("--expected-revision",required=True,type=int);p.set_defaults(extension_handler=_cli)
    for name in ("tick","run"):
        x=s.add_parser(name)
        x.add_argument("--provider-turns",type=int,default=0,help="explicit total official CLI turns in this foreground invocation")
        x.add_argument("--draft",action="store_true",help="offline planning only if no real work")
        if name=="run":x.add_argument("--ticks",type=int,default=10);x.add_argument("--interval",type=float,default=1.);x.add_argument("--watch",action="store_true",help="keep foreground observing new local input during idle")
        x.set_defaults(extension_handler=_cli)
