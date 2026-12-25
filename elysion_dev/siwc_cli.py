"""Optional foreground SIWC command path, never called by normal work/tick."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
import sys
import time
import webbrowser
from contextlib import contextmanager
from pathlib import Path
from . import core
from .siwc_auth import AuthHold,AuthHTTP,LocalCallback,complete_login,need,absolute_deadline
from .siwc_store import Store

NOTICE="""Official Sign in with ChatGPT; free local ELYSION Developer only.
Terms: https://openai.com/policies/sign-in-with-chatgpt-terms/
Use personally controlled local storage, not a managed/cloud/synced filesystem.
Official consent shares basic account identity and app-specific plan scopes.
The local protected store keeps issued client identity, ID/access/refresh tokens
and scopes. Never shared with repositories, workspaces or other providers.
An approved foreground task may use the existing same-account refresh token
near expiry without a separate renewal prompt. No automatic sign-in or background
renewal. Sign out/disconnect stops use; invalid or unknown renewal holds.
Only the selected approved job text is sent to OpenAI; no other chat history,
memory, other personal knowledge, API key, or tools. No background use, retries, paid fallback,
account pooling, or automatic credit purchases. Sign out locally and disconnect
in ChatGPT Settings. Read SIWC.md for full limitations. Live operation unverified.
"""

def approve(phrase):
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise AuthHold("INTERACTIVE_OWNER_REQUIRED")
    need(input("Type exactly "+phrase+" to proceed: ")==phrase,"OWNER_DECLINED")

def local_store(workspace):
    need(os.name=="posix","NATIVE_WINDOWS_UNSUPPORTED")
    import pwd
    home=Path(pwd.getpwuid(os.getuid()).pw_dir);need(home.is_absolute() and home.resolve(strict=True)==home and not str(home).startswith("/mnt/"),"LOCAL_HOME_REFUSED")
    config=home/".config";root=config/"elysion-siwc"
    def local_mount():
        # The root (including a child/bind mount) must resolve on a conservative local type.
        mounts=[]
        try:
            for line in Path("/proc/self/mountinfo").read_text().splitlines():
                left,right=line.split(" - ",1);mount=left.split()[4]
                mount=re.sub(r"\\([0-7]{3})",lambda m:chr(int(m[1],8)),mount)
                mp=Path(mount)
                if mp==root or mp in root.parents:mounts.append((len(mp.parts),right.split()[0]))
        except Exception:raise AuthHold("LOCAL_MOUNT_UNVERIFIED") from None
        need(mounts and max(mounts)[1] in {"ext4","xfs","btrfs","zfs"},"LOCAL_MOUNT_UNVERIFIED")
    local_mount()
    # The user has attested local owner control before this path is created.
    need(config.resolve(strict=False)==config and root.resolve(strict=False)==root,"STORE_PATH_REFUSED")
    config.mkdir(mode=0o700,exist_ok=True);root.mkdir(mode=0o700,exist_ok=True)
    local_mount()
    return Store(root,workspace,local_owner_controlled=True,mount_check=local_mount)

def prepared_prompt(workspace,key,actor,revision,*,evidence_request=None,evidence_sha=None,return_context_pin=False):
    need(type(revision) is int and revision>=0,"REVISION_REFUSED")
    with core._db(workspace) as c:
        core._running(c)
        job=core._json_job(c,key)
        need(job["producer"]==actor and job["revision"]==revision and job["state"] in ("QUEUED","REVISION"),"WORK_CHECKPOINT_REFUSED")
        previous=c.execute("SELECT 1 FROM provider_claims WHERE key=? AND revision=?",(key,revision+1)).fetchone()
        need(previous is None,"CLAIM_ALREADY_EXISTS")
        preset=c.execute("SELECT preset FROM roles WHERE name=?",(job["producer"],)).fetchone()["preset"]
        base=core._provider_task_prompt(job,workspace=workspace,preset=preset)
    from . import lttf_context as lttf
    opts=lttf.request() if evidence_request is None else lttf.request(**evidence_request)
    bundle=lttf.prepare(workspace,key,actor,revision,**opts);bound=lttf.pin(bundle)
    need(evidence_sha is None or evidence_sha==bound,"WORK_CHECKPOINT_REFUSED")
    prompt=lttf.attach_prompt(base,bundle,job,revision)
    return (prompt,bound) if return_context_pin else prompt

def run_foreground(store,workspace,key,actor,revision,account,model,app_cap,reserve,runtime_sha,*,owner_confirm,transport_factory,auth_http,evidence_request=None,evidence_sha=None):
    """Exactly one foreground work claim, owner-readback admission and no fallback.
    owner_confirm is trusted local interactive confirmation; not remote evidence.
    transport_factory is a trusted local runtime seam, invoked only after approval.
    """
    from .siwc_responses import Admission,SendPermit,run_text
    from .providers import _MODEL
    need(type(model) is str and bool(_MODEL.fullmatch(model)),"MODEL_REFUSED")
    need(type(runtime_sha) is str and bool(re.fullmatch(r"[0-9a-f]{64}",runtime_sha)),"RUNTIME_PIN_REFUSED")
    need(type(app_cap) is int and 0<app_cap<=90 and type(reserve) is int and 10<=reserve<=100,"ALLOWANCE_REFUSED")
    # Check the exact job and obtain its existing foreground owner consent
    # before any renewal; an invalid or declined task cannot touch session tokens.
    prompt,context_pin=prepared_prompt(workspace,key,actor,revision,evidence_request=evidence_request,evidence_sha=evidence_sha,return_context_pin=True)
    psha=hashlib.sha256(prompt.encode()).hexdigest()
    owner_confirm(prompt,psha,account,model,app_cap,reserve,runtime_sha)
    session=store.get_session_view(account,http=auth_http,renew_if_needed=True)
    # Renewal can take time. Revalidate immutable prompt/checkpoint before claim.
    need(prepared_prompt(workspace,key,actor,revision,evidence_request=evidence_request,evidence_sha=context_pin)==prompt,"WORK_CHECKPOINT_REFUSED")
    now=int(time.time())
    fields=dict(account_binding=account,model=model,prompt_sha=psha,issued_at=now,
                expires_at=min(now+120,session.expires_at-10),owner_attested=True,included_only=True,
                credit_use_off=True,auto_purchase_off=True,app_weekly_cap_percent=app_cap,reserve_percent=reserve,reserve_verified=True)
    # Link owner review to exact workspace/revision without persisting raw path or job text.
    ksha=hashlib.sha256(json.dumps([str(workspace.resolve(strict=True)),key,revision+1],separators=(",",":")).encode()).hexdigest()
    record=fields|{"workspace_key_sha":ksha,"runtime_sha":runtime_sha,"generation":session.generation}
    store.reserve_admission(record)
    admission=Admission(**fields)
    @contextmanager
    def pre_catalog(current,approved,request_id,deadline):
        need(current is session and approved is admission and time.monotonic()<deadline,"CATALOG_BINDING_REFUSED")
        with store.sending_session(current,record):
            yield
    @contextmanager
    def pre_send(current,approved,request_id,deadline):
        need(current is session and approved is admission and time.monotonic()<deadline,"SEND_BINDING_REFUSED")
        with store.sending_session(current,record):
            # Atomic local send admission: STOP before this transaction wins; STOP
            # after commitment cannot cancel an already admitted external effect.
            with core._db(workspace,writing=True) as db:
                need(time.monotonic()<deadline and int(time.time())<admission.expires_at,"SEND_DEADLINE")
                core._running(db);job=core._json_job(db,key)
                need(job["producer"]==actor and job["revision"]==revision and job["state"] in ("QUEUED","REVISION"),"SEND_CHECKPOINT_REFUSED")
                marker=json.dumps({"state":"SIWC_SEND_ADMITTED","prompt_sha":psha},separators=(",",":"))
                changed=db.execute("UPDATE provider_claims SET receipt=? WHERE key=? AND revision=? AND request_id=? AND prompt_sha=? AND state='PENDING' AND receipt IS NULL",(marker,key,revision+1,request_id,psha)).rowcount
                need(changed==1,"SEND_CLAIM_REFUSED")
            yield SendPermit(account_binding=account,model=model,prompt_sha=psha,request_id=request_id,generation=session.generation,expires_at=admission.expires_at)
    class Provider:
        def run(self,prompt,*,cwd,request_id):
            return run_text(session,admission,model,prompt,request_id,transport=transport_factory(runtime_sha),pre_catalog=pre_catalog,pre_send=pre_send)
    return core.provider_work(workspace,key,actor,expected_revision=revision,provider=Provider(),evidence_request=evidence_request,evidence_sha=context_pin)

def interactive_admission(prompt,psha,account,model,cap,reserve,runtime_sha):
    print("Selected job text to send to OpenAI (local review):\n"+prompt)
    print("Model:",model,"App account binding:",account,"Approved runtime SHA:",runtime_sha)
    print("Verify this exact connected app/account in official ChatGPT Settings > Usage.")
    print("Attest: app weekly cap",cap,"percent; app credit use OFF; automatic purchase OFF; applicable included reserve visibly at least",reserve,"percent.")
    print("No programmatic official SIWC quota proof is available. If not visible, cancel.")
    approve("ALLOW ONE INCLUDED TEXT TURN "+psha[:16])

def main(argv=None):
    p=argparse.ArgumentParser(description="Optional foreground SIWC; default normal CLI stays offline.")
    p.add_argument("--workspace",required=True,type=Path)
    sub=p.add_subparsers(dest="command",required=True)
    log=sub.add_parser("sign-in");log.add_argument("--account")
    ref=sub.add_parser("refresh");ref.add_argument("--account",required=True)
    out=sub.add_parser("sign-out");out.add_argument("--account",required=True)
    run=sub.add_parser("work");run.add_argument("key");run.add_argument("--actor",required=True);run.add_argument("--expected-revision",required=True,type=int);run.add_argument("--account",required=True);run.add_argument("--model",required=True);run.add_argument("--app-cap-percent",required=True,type=int);run.add_argument("--reserve-percent",required=True,type=int);run.add_argument("--python-sha",required=True)
    from . import lttf_context
    lttf_context.add_options(run)
    a=p.parse_args(argv)
    try:
        print(NOTICE)
        workspace=a.workspace.resolve(strict=True);need(workspace.is_dir(),"WORKSPACE_REFUSED")
        approve("I CONTROL THIS LOCAL RUNTIME AND AGREE TO SIWC TERMS")
        s=local_store(workspace)
        if a.command=="sign-in":
            approve("CONNECT ELYSION")
            prior=s._identity(a.account) if a.account else None
            # Nothing is sent until explicit user invokes and confirms this separate action.
            with LocalCallback(s.host_id(),prior["client_id"] if prior else None,prior["subject"] if prior else None) as c:
                url=c.attempt.url()
                with absolute_deadline(max(0,c.attempt.deadline-time.monotonic())):
                    opened=webbrowser.open(url)
                if not opened:
                    # No access/refresh token or authorization code in this URL.
                    # Display only to the local user; never copy it into support transcripts.
                    print("Open this one-time official authorization URL in your own browser. Do not share or log it:\n"+url)
                form=c.wait()
            account=complete_login(c.attempt,form,AuthHTTP(local_owner_authorized=True),s,expected_account=a.account)
            print(json.dumps({"state":"CONNECTED_IDENTITY_VALIDATED","account_binding":account,"inference":False}))
        elif a.command=="refresh":
            approve("REFRESH THIS ELYSION SESSION")
            # No model or quota action, only one explicit allowed foreground renewal if near expiry.
            s.refresh(a.account,AuthHTTP(local_owner_authorized=True));print('{"state":"SESSION_CURRENT","inference":false}')
        elif a.command=="sign-out":
            approve("SIGN OUT ELYSION")
            print(json.dumps({"state":s.revoke(a.account,AuthHTTP(local_owner_authorized=True))}))
        elif a.command=="work":
            from .siwc_responses import FixedHTTPS
            result=run_foreground(s,workspace,a.key,a.actor,a.expected_revision,a.account,a.model,a.app_cap_percent,a.reserve_percent,a.python_sha,owner_confirm=interactive_admission,transport_factory=lambda pin:FixedHTTPS(python_sha=pin),auth_http=AuthHTTP(local_owner_authorized=True),evidence_request=lttf_context.options(a),evidence_sha=a.evidence_sha)
            print(json.dumps(result))
        return 0
    except AuthHold as e:
        # Only finite local classification strings, never exception payloads or provider bodies.
        reason=str(e) if str(e) in {"LOCAL_SIGNOUT_REMOTE_REVOCATION_UNCONFIRMED","OWNER_DECLINED","SESSION_HELD","WORK_CHECKPOINT_REFUSED","CLAIM_ALREADY_EXISTS","LOCAL_MOUNT_UNVERIFIED","NATIVE_WINDOWS_UNSUPPORTED","REFRESH_REQUIRED","REFRESH_TOO_EARLY","AUTHORIZATION_DECLINED","CALLBACK_UNVERIFIED","JWT_VALIDATION_REFUSED","STORED_ACCESS_DRIFT","TERMINAL_SESSION_INVALID"} else "BOUNDARY_UNVERIFIED"
        print(json.dumps({"state":"SIWC_HELD","reason":reason,"no_replay":True}),file=sys.stderr);return 2
    except Exception:
        # Errors may contain token-bearing URL, raw responses or OS secrets. Do not print them.
        print('{"state":"SIWC_HELD","inference_or_auth_result_unverified":true,"no_replay":true}',file=sys.stderr);return 2
if __name__=="__main__":raise SystemExit(main())
