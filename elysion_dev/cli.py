"""Command-line entry for the private local Developer candidate."""
import argparse
import importlib
import json
import sqlite3
import time
from . import core

def parser():
    p=argparse.ArgumentParser(prog="elysion-dev")
    p.add_argument("--workspace",default=".",help="local directory containing the .elysion workspace")
    s=p.add_subparsers(dest="command",required=True)
    init=s.add_parser("init")
    init.add_argument("--roles",help="comma-separated presets or name:preset assignments (1–11)")
    init.add_argument("--model",choices=["offline"],default="offline")
    init.add_argument("--tool",choices=["manual"],default="manual")
    for name in ("start","status","stop","resume","queue"):
        s.add_parser(name)
    g1=s.add_parser("goal")
    g1.add_argument("name");g1.add_argument("title")
    g1.add_argument("--kind",choices=core.KINDS,default="general")
    g1.add_argument("--signal-file",required=True)
    s.add_parser("goals")
    for label in ("tick","run"):
        t=s.add_parser(label)
        t.add_argument("--draft",action="store_true")
        if label=="run":
            t.add_argument("--ticks",type=int,default=1)
            t.add_argument("--interval",type=float,default=1.0)
    p1=s.add_parser("role-add")
    p1.add_argument("role")
    p1=s.add_parser("plan")
    p1.add_argument("key")
    p1.add_argument("title")
    p1.add_argument("--kind",choices=core.KINDS,default="general")
    p1.add_argument("--context",default="")
    p1=s.add_parser("work")
    p1.add_argument("key")
    p1.add_argument("--actor",required=True)
    p1.add_argument("--expected-revision",required=True,type=int)
    g=p1.add_mutually_exclusive_group(required=True)
    g.add_argument("--offline-draft",action="store_true")
    g.add_argument("--artifact-file")
    g.add_argument("--provider-turn",action="store_true",help="explicit opt-in single text-only turn; provider setup must already be isolated and approved")
    from . import lttf_context
    lttf_context.add_options(p1)
    p1=s.add_parser("provider-reconcile")
    p1.add_argument("key")
    p1.add_argument("--actor",required=True)
    p1.add_argument("--revision",required=True,type=int)
    p1=s.add_parser("artifact")
    p1.add_argument("key")
    p1.add_argument("--revision",type=int)
    p1=s.add_parser("review")
    p1.add_argument("key")
    p1.add_argument("--actor",required=True)
    p1.add_argument("--revision",required=True,type=int)
    p1.add_argument("--sha",required=True)
    p1.add_argument("--decision",required=True,choices=["PASS","REVISE"])
    p1.add_argument("--reason",required=True)
    p1.add_argument("--learn",action="store_true")
    p1=s.add_parser("receipt")
    p1.add_argument("key")
    for name in ("knowledge","connectors","learning","prompt_profiles","lttf_context","bloom","notion_knowledge"):
        try:
            extension=importlib.import_module("."+name,__package__)
        except ModuleNotFoundError as exc:
            if exc.name != __package__+"."+name:
                raise
            continue
        if callable(getattr(extension,"register",None)):
            extension.register(s)
    return p

def run(a):
    w=a.workspace
    if hasattr(a,"extension_handler"):return a.extension_handler(a)
    if a.command=="init":return core.init(w,a.roles.split(",") if a.roles is not None else None,model=a.model,tool=a.tool)
    if a.command in ("start","resume","stop"):return core.mode(w,"STOPPED" if a.command=="stop" else "RUNNING")
    if a.command=="status":return core.status(w)
    if a.command=="queue":return core.queue(w)
    if a.command=="goal":return core.goal(w,a.name,a.title,a.kind,a.signal_file)
    if a.command=="goals":return core.goals(w)
    if a.command=="tick":return core.tick(w,draft=a.draft)
    if a.command=="run":
        core.need(1<=a.ticks<=100 and 0.1<=a.interval<=300,"run limit is 1–100 ticks and 0.1–300 seconds interval")
        reports=[]
        for i in range(a.ticks):
            report=core.tick(w,draft=a.draft); reports.append(report)
            if report["state"]!="RUNNING":break
            if i+1<a.ticks:time.sleep(a.interval)
        return {"state":reports[-1]["state"],"ticks":reports}
    if a.command=="role-add":return core.add_role(w,a.role)
    if a.command=="plan":return core.plan(w,a.key,a.title,a.kind,a.context)
    if a.command=="work":
        core.need(0<=a.expected_revision<=2147483646,"invalid checkpoint revision")
        if a.provider_turn:
            from . import providers,lttf_context
            provider=providers.config_from_env()
            core.need(isinstance(provider,providers.OfficialCLIProvider),"explicit owner provider configuration required; nothing sent")
            _,root=provider.config.validated()
            core.need(providers._absolute_path(w,file=False)==root,"exact approved provider workspace required; nothing sent")
            return core.provider_work(w,a.key,a.actor,expected_revision=a.expected_revision,provider=provider,evidence_request=lttf_context.options(a),evidence_sha=a.evidence_sha)
        core.need(a.evidence_sha is None,"evidence preview pin applies to provider turn only")
        if a.skill_keys:
            core.need(a.offline_draft,"skills only apply to offline draft or explicit provider turn")
            from . import lttf_context
            bundle=lttf_context.prepare(w,a.key,a.actor,a.expected_revision,**lttf_context.options(a))
            return core.work(w,a.key,a.actor,expected_revision=a.expected_revision,evidence=bundle)
        artifact=core.read_artifact(a.artifact_file) if a.artifact_file else None
        core.need(not a.knowledge_query or a.offline_draft,"knowledge context is only supported for an offline draft")
        evidence=core.work_evidence(w,a.key,a.actor,a.knowledge_query) if a.knowledge_query else None
        core.need(not a.experience_key or a.offline_draft,"experience is only supported for an offline draft")
        experience=core.work_experience(w,a.key,a.actor,a.experience_key) if a.experience_key else None
        return core.work(w,a.key,a.actor,expected_revision=a.expected_revision,artifact=artifact,evidence=evidence,experience=experience)
    if a.command=="provider-reconcile":
        core.need(1<=a.revision<=2147483647,"invalid provider revision")
        return core.provider_reconcile(w,a.key,a.actor,a.revision)
    if a.command=="artifact":return core.artifact(w,a.key,a.revision)
    if a.command=="review":
        reviewed=core.review(w,a.key,a.actor,a.revision,a.sha,a.decision,a.reason)
        # --learn is retained for compatibility; review already records it.
        return reviewed
    if a.command=="receipt":return core.approved_receipt(w,a.key)
    raise core.WorkError("unknown command")

def main():
    a=parser().parse_args()
    try:
        print(json.dumps(run(a),ensure_ascii=True,sort_keys=True))
        return 0
    except KeyboardInterrupt:
        print('{"state":"INTERRUPTED_NO_REPLAY"}')
        return 130
    except (ValueError, OSError, sqlite3.Error) as exc:
        # Extension ValueErrors are their own stable public errors; IO/SQL details can include private paths.
        reason=str(exc) if isinstance(exc,ValueError) and not isinstance(exc,UnicodeError) else "local state or input unavailable"
        print(json.dumps({"error":reason},ensure_ascii=True,sort_keys=True))
        return 2
