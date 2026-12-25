"""OFF-by-default, official SIWC direct Responses text-only transport.

No login, refresh, token persistence, connector or billing fallback here.
The trusted integrator must validate OAuth, consume a durable one-use admission
before calling run_text, and use only approved plan/credit settings evidence.
No programmatic app-specific quota windows are asserted by this adapter.
"""
from __future__ import annotations
import base64
import hashlib
import json
import math
import os
import pathlib
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from .providers import (ProviderResult, _receipt, _text, _digest, _safe_request_id,
                        VERIFIED_OUTPUT, HOLD_LOCAL_CONFIG, HOLD_UNKNOWN_SEND,
                        MAX_PROMPT_BYTES, MAX_TEXT_BYTES)

HOST="api.openai.com"
_PATHS={("GET","/v1/models"),("POST","/v1/responses")}
_MAX_BODY=1024*1024
_MAX_EVENTS=4096
_MAX_TIMEOUT=120
_SHA=re.compile(r"[0-9a-f]{64}\Z")
_MODEL=re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z")
_TOKEN=re.compile(r"[\x21-\x7e]{1,16384}\Z")
REASONS=frozenset({"SIWC_ADMISSION_REFUSED","SIWC_CATALOG_REFUSED","SIWC_TRANSPORT_REFUSED",
                   "SIWC_HTTP_REFUSED","SIWC_STREAM_REFUSED","SIWC_PROCESS_UNKNOWN","SIWC_TEXT_COMPLETED"})
ERROR_CODES=frozenset({
 "subscription_sharing_user_not_eligible","subscription_sharing_usage_limit_exceeded",
 "subscription_sharing_usage_unavailable","subscription_sharing_unsupported_capability",
 "subscription_sharing_route_not_supported","subscription_sharing_invalid_user",
 "chatpass_v2_scope_not_authorized","chatpass_v2_invalid_authorization_context",
 "subscription_sharing_user_unavailable","OTHER","NONE"})
ERROR_SHAPES=frozenset({"NONE","ERROR_OBJECT","DETAIL","OTHER","STREAM_ERROR"})
STREAM_PHASES=frozenset({"NONE","CONTENT_TYPE","SSE_FRAME","SSE_JSON","SSE_HEADER","DONE_SENTINEL","EVENT_SEQUENCE","EVENT_SHAPE","RESPONSE_KEYS","RESPONSE_AUTHORITY","RESPONSE_STATUS","RESPONSE_INPUT","RESPONSE_REASONING","RESPONSE_TEXT","OUTPUT_ITEM","OUTPUT_TEXT","TERMINAL_RECONCILE","MISSING_COMPLETION","TOKEN_ECHO","OTHER"})
STREAM_EVENTS=frozenset({"NONE","OTHER","response.created","response.in_progress","response.queued","response.completed","response.failed","response.incomplete","error","response.output_item.added","response.output_item.done","response.content_part.added","response.content_part.done","response.output_text.delta","response.output_text.done","response.reasoning_summary_part.added","response.reasoning_summary_part.done","response.reasoning_summary_text.delta","response.reasoning_summary_text.done","response.reasoning_text.delta","response.reasoning_text.done"})
STREAM_DETAILS=frozenset({"NONE","UNKNOWN_EVENT","EVENT_AFTER_COMPLETION","SEQUENCE","ENVELOPE_MISSING","ENVELOPE_UNSAFE_EXTRA","ENVELOPE_META_TYPE","ENVELOPE_ID_MISMATCH","RESPONSE_OBJECT","RESPONSE_ID","RESPONSE_ORDER","RESPONSE_REQUIRED","RESPONSE_EXTRA_UNSAFE","RESPONSE_META_BOUND","RESPONSE_META_TYPE","RESPONSE_ID_ALIAS","RESPONSE_MODEL","RESPONSE_FATAL","RESPONSE_STATUS_VALUE","RESPONSE_TOOL","RESPONSE_STORAGE","RESPONSE_TIER","RESPONSE_PROGRAM","RESPONSE_CONTEXT","RESPONSE_CACHE","RESPONSE_DEFAULT_VALUE","RESPONSE_INPUT_VALUE","RESPONSE_REASONING_VALUE","RESPONSE_TEXT_VALUE"})
_EVENT_BASE={"type","sequence_number"}
_RESPONSE_EVENTS={"response.created","response.in_progress","response.queued","response.completed"}
_ERROR_EVENTS={"response.failed","response.incomplete","error"}
_ITEM_EVENTS={"response.output_item.added","response.output_item.done"}
_TEXT_BASE=_EVENT_BASE|{"item_id","output_index","content_index"}
_REASON_BASE=_EVENT_BASE|{"item_id","output_index"}
_EVENT_REQUIRED={k:_EVENT_BASE|{"response"} for k in _RESPONSE_EVENTS}
_EVENT_REQUIRED.update({k:_EVENT_BASE|{"item","output_index"} for k in _ITEM_EVENTS})
_EVENT_REQUIRED.update({k:_TEXT_BASE|{"part"} for k in ("response.content_part.added","response.content_part.done")})
_EVENT_REQUIRED.update({"response.output_text.delta":_TEXT_BASE|{"delta"},"response.output_text.done":_TEXT_BASE|{"text"}})
_EVENT_REQUIRED.update({k:_REASON_BASE|{"summary_index","part"} for k in ("response.reasoning_summary_part.added","response.reasoning_summary_part.done")})
_EVENT_REQUIRED.update({k:_REASON_BASE|{"summary_index",v} for k,v in (("response.reasoning_summary_text.delta","delta"),("response.reasoning_summary_text.done","text"))})
_EVENT_REQUIRED.update({k:_REASON_BASE|{"content_index",v} for k,v in (("response.reasoning_text.delta","delta"),("response.reasoning_text.done","text"))})
_ALL_EVENT_FIELDS=set().union(*_EVENT_REQUIRED.values())|{"logprobs"}
# Unknown extra scalar metadata is not authority and is never read by execution
# or saved. Reject action-bearing names, all nested structures, and known data
# fields in the wrong envelope. This is narrower than SDK BaseModel extra=allow.
_UNSAFE_META=re.compile(r"tool|function|action|approval|command|instruction|content|text|output|input|response|model|role|status|error|store|usage|service|reasoning|credential|token|auth|scope|tier|call|web|shell|delegate|agent|exec|file|mcp|network|url|uri|path|permission|policy|grant|billing|credit|password|secret|key|override",re.I)
_META_NAME=re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}\Z")
def _inert_scalar(value):
    return (value is None or type(value) is bool or type(value) is int and abs(value)<=2**63-1 or
            type(value) is float and math.isfinite(value) or
            type(value) is str and len(value)<=4096 and not any(ord(c)<32 or ord(c)==127 for c in value))

WIRE_MEDIA=frozenset({"SSE","JSON","HTML","MISSING","BINARY","TEXT","OTHER"})
WIRE_FRAMING=frozenset({"SSE","JSON","HTML","EMPTY","BINARY","OTHER"})
def _wire_class(content_type,body):
    # Only fixed enum projections, never retain header values or body prefix.
    mime=content_type.split(";")[0].strip().lower()
    media={"text/event-stream":"SSE","application/json":"JSON","text/html":"HTML",
           "application/xhtml+xml":"HTML","application/octet-stream":"BINARY","text/plain":"TEXT","":"MISSING"}.get(mime,"OTHER")
    prefix=body[:512].lstrip(b" \t\r\n")
    if not body:framing="EMPTY"
    elif prefix.startswith((b"event:",b"data:",b":")):framing="SSE"
    elif prefix.startswith((b"{",b"[")):framing="JSON"
    elif prefix.startswith(b"<"):framing="HTML"
    elif any(x==0 or x<9 for x in prefix):framing="BINARY"
    else:framing="OTHER"
    return {"media":media,"framing":framing}

class Hold(ValueError):
    def __init__(self,reason):
        assert reason in REASONS
        super().__init__(reason)

def need(ok,reason="SIWC_STREAM_REFUSED"):
    if not ok:raise Hold(reason)

@dataclass(frozen=True)
class SessionView:
    access_token:str=field(repr=False)
    account_binding:str
    expires_at:int
    direct_scope_granted:bool
    generation:int

@dataclass(frozen=True)
class Admission:
    account_binding:str
    model:str
    prompt_sha:str
    issued_at:int
    expires_at:int
    owner_attested:bool
    included_only:bool
    credit_use_off:bool
    auto_purchase_off:bool
    app_weekly_cap_percent:int
    reserve_percent:int
    reserve_verified:bool

@dataclass(frozen=True)
class SendPermit:
    """In-process projection of the integrator's durable one-use SENDING claim.

    The trusted pre_send context manager owns the actual store generation/STOP
    locking and durable admission. A permit is never persisted or auto-reused.
    """
    account_binding:str
    model:str
    prompt_sha:str
    request_id:str
    generation:int
    expires_at:int
    _used:bool=field(default=False,init=False,repr=False,compare=False)
    def consume(self,session,admission,request_id):
        need(not self._used and self.account_binding==session.account_binding and
             self.model==admission.model and self.prompt_sha==admission.prompt_sha and
             self.request_id==request_id and type(self.generation) is int and
             self.generation==session.generation and type(self.expires_at) is int and
             time.time()<self.expires_at<=min(session.expires_at,admission.expires_at),
             "SIWC_ADMISSION_REFUSED")
        object.__setattr__(self,"_used",True)

@dataclass(frozen=True)
class HttpReply:
    status:int
    content_type:str
    body:bytes=field(repr=False)
    request_id_sha:str|None=None

def _unique(pairs):
    d={}
    for k,v in pairs:
        if k in d:raise ValueError("duplicate")
        d[k]=v
    return d

def _bad_constant(_):raise ValueError("nonfinite")

def _json(raw):
    return json.loads(raw,object_pairs_hook=_unique,parse_constant=_bad_constant)

# The fixed child consumes a bounded request on stdin and emits only a bounded
# encoded reply. No token in argv/env/files; no proxy/redirect/retry logic.
_WORKER=r"""
import base64,hashlib,http.client,json,ssl,sys,time
def main():
 q=json.loads(sys.stdin.buffer.read(200000))
 assert set(q)=={'method','path','token','body','deadline','max_body'}
 assert (q['method'],q['path']) in {('GET','/v1/models'),('POST','/v1/responses')}
 assert type(q['token']) is str and 0<len(q['token'])<=16384 and all(33<=ord(x)<=126 for x in q['token'])
 assert type(q['max_body']) is int and q['max_body']==1048576
 assert type(q['deadline']) in (int,float) and 0<q['deadline']-time.monotonic()<=120
 data=None if q['body'] is None else base64.b64decode(q['body'],validate=True)
 assert (q['method']=='GET' and data is None) or (q['method']=='POST' and type(data) is bytes and len(data)<=131072)
 headers={'Authorization':'Bearer '+q['token'],'Accept':'application/json' if data is None else 'text/event-stream','Accept-Encoding':'identity','Connection':'close'}
 if data is not None:headers['Content-Type']='application/json'
 ctx=ssl.create_default_context();assert ctx.check_hostname and ctx.verify_mode==ssl.CERT_REQUIRED
 remaining=q['deadline']-time.monotonic();assert 0<remaining<=120
 c=http.client.HTTPSConnection('api.openai.com',443,timeout=remaining,context=ctx)
 try:
  assert time.monotonic()<q['deadline']
  c.request(q['method'],q['path'],body=data,headers=headers)
  r=c.getresponse();raw=r.read(q['max_body']+1)
  assert len(raw)<=q['max_body']
  content=r.getheader('Content-Type') or ''
  request_id=r.getheader('x-request-id')
  rid=hashlib.sha256(request_id.encode()).hexdigest() if type(request_id) is str and len(request_id)<=256 else None
  print(json.dumps({'status':r.status,'content_type':content[:256],'body':base64.b64encode(raw).decode('ascii'),'request_id_sha':rid},separators=(',',':')))
 finally:c.close()
try:main()
except BaseException:sys.exit(2)
"""

class FixedHTTPS:
    """Explicit trusted opt-in, direct TLS endpoint and one child per HTTP call.

    Local absolute deadline includes child setup, DNS/connect/read. On timeout
    the child is killed; the remote request remains unknown and is not retried.
    """
    def __init__(self,*,python_sha=None):
        self.python_sha=python_sha;self.last_closed=None
    def request(self,method,path,token,body,deadline):
        self.last_closed=None
        need(type(self.python_sha) is str and bool(_SHA.fullmatch(self.python_sha)),"SIWC_ADMISSION_REFUSED")
        try:
            exe=pathlib.Path(sys.executable).resolve(strict=True)
            need(exe.is_absolute() and exe.is_file(),"SIWC_ADMISSION_REFUSED")
            with exe.open("rb") as f:actual_sha=hashlib.file_digest(f,"sha256").hexdigest()
            need(actual_sha==self.python_sha,"SIWC_ADMISSION_REFUSED")
        except Exception:raise Hold("SIWC_ADMISSION_REFUSED") from None
        need((method,path) in _PATHS,"SIWC_TRANSPORT_REFUSED")
        remaining=deadline-time.monotonic()
        need(0<remaining<=_MAX_TIMEOUT,"SIWC_TRANSPORT_REFUSED")
        q={"method":method,"path":path,"token":token,
           "body":None if body is None else base64.b64encode(body).decode("ascii"),
           "deadline":deadline,"max_body":_MAX_BODY}
        raw=json.dumps(q,separators=(",",":"),ensure_ascii=True).encode()
        # Exclude proxy, CA override, API-key, token, user config and site-package environment.
        env={k:os.environ[k] for k in ("SYSTEMROOT","WINDIR","LANG","LC_ALL","TZ") if k in os.environ}
        p=None
        try:
            kwargs={"creationflags":getattr(subprocess,"CREATE_NO_WINDOW",0)} if os.name=="nt" else {"start_new_session":True}
            p=subprocess.Popen([str(exe),"-I","-S","-B","-c",_WORKER],
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                env=env,shell=False,**kwargs)
            out,_=p.communicate(raw,timeout=max(.001,deadline-time.monotonic()))
            self.last_closed=p.poll() is not None
            need(self.last_closed and p.returncode==0 and time.monotonic()<=deadline and len(out)<=2*_MAX_BODY,"SIWC_TRANSPORT_REFUSED")
            v=_json(out);need(type(v) is dict and set(v)=={"status","content_type","body","request_id_sha"},"SIWC_TRANSPORT_REFUSED")
            encoded=v["body"];need(type(encoded) is str,"SIWC_TRANSPORT_REFUSED")
            result=HttpReply(v["status"],v["content_type"],base64.b64decode(encoded,validate=True),v["request_id_sha"])
            return _reply(result)
        except Exception:
            if p is not None:
                if p.poll() is None:
                    try:p.kill();p.communicate(timeout=1)
                    except Exception:pass
                self.last_closed=p.poll() is not None
            raise Hold("SIWC_PROCESS_UNKNOWN" if self.last_closed is False else "SIWC_TRANSPORT_REFUSED") from None

def _reply(r):
    need(type(r) is HttpReply and type(r.status) is int and 100<=r.status<=599 and
         type(r.content_type) is str and len(r.content_type)<=256 and
         type(r.body) is bytes and len(r.body)<=_MAX_BODY and
         (r.request_id_sha is None or type(r.request_id_sha) is str and _SHA.fullmatch(r.request_id_sha)),
         "SIWC_TRANSPORT_REFUSED")
    return r

def _admitted(s,a,model,prompt_sha,now):
    need(type(s) is SessionView and type(a) is Admission,"SIWC_ADMISSION_REFUSED")
    need(type(s.access_token) is str and bool(_TOKEN.fullmatch(s.access_token)) and
         type(s.account_binding) is str and bool(_SHA.fullmatch(s.account_binding)) and
         s.direct_scope_granted is True and type(s.generation) is int and s.generation>0 and type(s.expires_at) is int and s.expires_at>now,
         "SIWC_ADMISSION_REFUSED")
    need(a.account_binding==s.account_binding and a.model==model and a.prompt_sha==prompt_sha and
         type(a.issued_at) is int and type(a.expires_at) is int and
         0<=now-a.issued_at<=300 and now<a.expires_at<=min(s.expires_at,a.issued_at+300) and
         a.owner_attested is True and a.included_only is True and a.credit_use_off is True and
         a.auto_purchase_off is True and type(a.app_weekly_cap_percent) is int and
         0<a.app_weekly_cap_percent<=90 and type(a.reserve_percent) is int and
         10<=a.reserve_percent<100 and a.reserve_verified is True,
         "SIWC_ADMISSION_REFUSED")

def _catalog(body,model):
    try:d=_json(body)
    except Exception:raise Hold("SIWC_CATALOG_REFUSED") from None
    need(type(d) is dict and type(d.get("models")) is list and 0<len(d["models"])<=512 and
         d.get("has_more",False) is False and d.get("next_cursor") is None,
         "SIWC_CATALOG_REFUSED")
    rows=d["models"]
    need(all(type(x) is dict and type(x.get("slug")) is str and bool(_MODEL.fullmatch(x["slug"]))
             and type(x.get("visibility")) is str for x in rows),"SIWC_CATALOG_REFUSED")
    matches=[x for x in rows if x["slug"]==model]
    need(len(matches)==1 and matches[0]["visibility"]=="list","SIWC_CATALOG_REFUSED")
    m=matches[0]
    # Official SIWC catalog guarantees slug/visibility; optional metadata is not a positive entitlement proof.
    need(m.get("model_specialty") is None and ("input_modalities" not in m or
         type(m["input_modalities"]) is list and "text" in m["input_modalities"]),
         "SIWC_CATALOG_REFUSED")
    if "supported_reasoning_levels" in m:
        levels=m["supported_reasoning_levels"]
        need(type(levels) is list and any(type(x) is dict and x.get("effort")=="low" for x in levels),
             "SIWC_CATALOG_REFUSED")

def _error(body,stream=False):
    try:x=_json(body) if type(body) is bytes else body
    except Exception:return ("OTHER","OTHER")
    if stream and type(x) is dict:
        e=x.get("error")
        if type(e) is not dict and type(x.get("response")) is dict:e=x["response"].get("error")
        if type(e) is not dict:e=x
        c=e.get("code");return ("STREAM_ERROR",c if type(c) is str and c in ERROR_CODES-{"NONE"} else "OTHER")
    if type(x) is dict and type(x.get("error")) is dict:
        c=x["error"].get("code");return ("ERROR_OBJECT",c if type(c) is str and c in ERROR_CODES-{"NONE"} else "OTHER")
    if type(x) is dict and "detail" in x:return ("DETAIL","OTHER")
    return ("OTHER","OTHER")

def _sse(raw,stream):
    stream.phase="SSE_FRAME";need(type(raw) is bytes and 0<len(raw)<=_MAX_BODY and b"\x00" not in raw)
    try:s=raw.decode("utf-8",errors="strict")
    except UnicodeError:raise Hold("SIWC_STREAM_REFUSED") from None
    s=s.replace("\r\n","\n");need("\r" not in s and s.endswith("\n\n"))
    n=0
    done=False
    for block in s.split("\n\n"):
        if not block:continue
        stream.phase="DONE_SENTINEL" if done else "SSE_FRAME"
        need(not done)
        name=None;data=[]
        for line in block.split("\n"):
            if line.startswith(":"):continue
            k,sep,v=line.partition(":")
            need(sep==":" and k in ("event","data"))
            if v.startswith(" "):v=v[1:]
            if k=="event":
                need(name is None and 0<len(v)<=128);name=v
            else:data.append(v)
        if not data:
            need(name is None);continue
        # The official SDK recognizes the wire terminator; never let it replace
        # a verified completed response or hide subsequent data/events.
        if data==["[DONE]"]:
            stream.phase="DONE_SENTINEL";need(name is None and stream.completed and not done)
            done=True;continue
        stream.phase="SSE_JSON"
        try:e=_json("\n".join(data))
        except Exception:raise Hold("SIWC_STREAM_REFUSED") from None
        stream.phase="SSE_HEADER"
        need(type(e) is dict and type(e.get("type")) is str and (name is None or name==e["type"]))
        n+=1;need(n<=_MAX_EVENTS);yield e

def _id(x):
    need(type(x) is str and 0<len(x)<=256);return x

def _idx(x):
    need(type(x) is int and 0<=x<128);return x

def _plain(part):
    need(type(part) is dict and set(part)<={"type","text","annotations","logprobs"} and part.get("type")=="output_text" and
         part.get("annotations",[])==[] and part.get("logprobs") in (None,[]) and type(part.get("text")) is str)
    t=part["text"];need(len(t.encode())<=MAX_TEXT_BYTES and "\x00" not in t);return t

def _message(x):
    need(type(x) is dict and {"type","id","role","content"}<=set(x)<={"type","id","role","status","content","phase"} and x.get("type")=="message" and x.get("role")=="assistant" and
         x.get("status") in (None,"completed") and x.get("phase") in (None,"final_answer") and type(x.get("content")) is list and len(x["content"])==1)
    return _text(_plain(x["content"][0]))

def _reasoning_item(x,terminal=False):
    need(type(x) is dict and set(x)<={"type","id","summary","content","encrypted_content","status"} and
         x.get("type")=="reasoning" and type(x.get("summary")) is list)
    for z in x["summary"]:
        need(type(z) is dict and set(z)=={"type","text"} and z["type"]=="summary_text" and type(z["text"]) is str)
    if x.get("content") is not None:
        need(type(x["content"]) is list and all(type(z) is dict and set(z)=={"type","text"} and z["type"]=="reasoning_text" and type(z["text"]) is str for z in x["content"]))
    need(x.get("encrypted_content") is None or type(x["encrypted_content"]) is str)
    need(x.get("status") in ((None,"completed") if terminal else (None,"in_progress","completed")))

_RESPONSE_KEYS={"id","object","access_programs","created_at","completed_at","status","error","incomplete_details","input","instructions",
 "max_output_tokens","max_tool_calls","model","output","parallel_tool_calls","previous_response_id","reasoning","reasoning_effort","store",
 "temperature","text","tool_choice","tools","top_p","truncation","usage","user","metadata","service_tier","background","conversation",
 "prompt_cache_key","prompt_cache_retention","safety_identifier","include",
 "top_logprobs","image","input_transformations","moderation","prompt","prompt_cache_diagnostics","prompt_cache_options","tool_usage"}
_RESPONSE_REQUIRED={"id","model","status","output"}
# Unknown response metadata is discarded as data, never interpreted as authority.
# Restrict potentially authority-bearing names even when their values are null.
_RESPONSE_UNSAFE_META=re.compile(_UNSAFE_META.pattern+r"|billing|price|cost|charge|payment|purchase|premium|quota|limit|session|conversation|identity|user|access|capability|persistent|deadline|cache|risk|safety|moderation|transform|refusal|fatal|incomplete|cancel|fail|reasoning|annotation|artifact|result|resource",re.I)
def _rf(stream,phase,detail,ok):
    if stream:stream.phase=phase;stream.detail=detail
    need(ok)
def _response_meta_name(name,stream):
    _rf(stream,"RESPONSE_KEYS","RESPONSE_EXTRA_UNSAFE",
        type(name) is str and bool(_META_NAME.fullmatch(name)) and not _RESPONSE_UNSAFE_META.search(name) and name not in _RESPONSE_KEYS)
def _response_meta_tree(v,stream,budget,depth=0):
    budget[0]+=1
    _rf(stream,"RESPONSE_KEYS","RESPONSE_META_BOUND",budget[0]<=128 and depth<=3)
    if type(v) is dict:
        _rf(stream,"RESPONSE_KEYS","RESPONSE_META_BOUND",len(v)<=16)
        for k,x in v.items():
            _response_meta_name(k,stream);_response_meta_tree(x,stream,budget,depth+1)
    elif type(v) is list:
        _rf(stream,"RESPONSE_KEYS","RESPONSE_META_BOUND",len(v)<=16)
        for x in v:_response_meta_tree(x,stream,budget,depth+1)
    else:_rf(stream,"RESPONSE_KEYS","RESPONSE_META_TYPE",_inert_scalar(v))
def _response_projection(r,stream):
    _rf(stream,"RESPONSE_KEYS","RESPONSE_OBJECT",type(r) is dict)
    _rf(stream,"RESPONSE_KEYS","RESPONSE_REQUIRED",_RESPONSE_REQUIRED<=set(r))
    extra=set(r)-_RESPONSE_KEYS
    _rf(stream,"RESPONSE_KEYS","RESPONSE_META_BOUND",len(r)<=96 and len(extra)<=32)
    budget=[0]
    for name in sorted(extra):
        value=r[name]
        # Some implementations repeat identity in a response envelope. Never
        # accept contradictory aliases; drop a redundant matching value.
        if name in ("response_id","model_id"):
            expected=r["id"] if name=="response_id" else r["model"]
            _rf(stream,"RESPONSE_KEYS","RESPONSE_ID_ALIAS",type(value) is str and value==expected)
        else:
            _response_meta_name(name,stream);_response_meta_tree(value,stream,budget)
    return {k:v for k,v in r.items() if k in _RESPONSE_KEYS}
def _int_bound(v,lo=0,hi=2**31-1):
    return type(v) is int and lo<=v<=hi
def _number_bound(v,lo=0,hi=2**63-1):
    return type(v) in (int,float) and lo<=v<=hi and math.isfinite(v)
def _zero_counts(value,schema):
    # Official hosted-tool usage, if returned, must contain no nonzero count.
    # Missing/nullable counts are not invented; unknown families are rejected.
    if value is None:return True
    if type(value) is not dict or not set(value)<=set(schema):return False
    return all(_zero_counts(v,schema[k]) if type(schema[k]) is dict else (type(v) is int and v==0) or v is None for k,v in value.items())
_ZERO_TOOL_USAGE={"image_gen":{"input_tokens":0,"input_tokens_details":{"image_tokens":0,"text_tokens":0},
    "output_tokens":0,"total_tokens":0,"cached_tokens":0,"cached_tokens_details":{"image_tokens":0,"text_tokens":0},
    "output_tokens_details":{"image_tokens":0,"text_tokens":0}},"web_search":{"num_requests":0}}
_CACHE_REASONS={"model_changed","prompt_cache_key_changed","tools_changed","text_format_changed",
    "reasoning_effort_changed","verbosity_changed","context_compacted","input_changed","service_tier_changed"}
def _cache_diagnostics(v):
    if v is None:return True
    if type(v) is not dict:return False
    k=v.get("type")
    if k in ("cache_hit","comparison_response_not_found","unavailable"):return set(v)=={"type"}
    if k!="cache_miss":return False
    return {"type","reason","cache_missed_tokens"}<=set(v)<={"type","reason","cache_missed_tokens","comparison_reusable_tokens"} and v["reason"] in _CACHE_REASONS and _int_bound(v["cache_missed_tokens"]) and (v.get("comparison_reusable_tokens") is None or _int_bound(v["comparison_reusable_tokens"]))
def _cache_options(v):
    return v is None or type(v) is dict and set(v)<={"mode","ttl","comparison_response_id"} and v.get("mode") in (None,"implicit","explicit") and v.get("ttl") in (None,"30m","12h") and v.get("comparison_response_id") is None
def _response_shape(r,model,rid,prompt,terminal=False,queued=False,stream=None):
    # The official Response object evolves separately from the event envelope.
    # Validate the exact semantic subset; discard bounded inert unknown extras.
    # Nothing here authorizes a tool, storage, different model, or paid tier.
    r=_response_projection(r,stream)
    _rf(stream,"RESPONSE_AUTHORITY","RESPONSE_MODEL",r["model"]==model and r["id"]==rid and r.get("object","response")=="response")
    _rf(stream,"RESPONSE_STATUS","RESPONSE_FATAL",r.get("error") is None and r.get("incomplete_details") is None)
    _rf(stream,"RESPONSE_STATUS","RESPONSE_STATUS_VALUE",r["status"]==("completed" if terminal else "queued" if queued else "in_progress"))
    _rf(stream,"RESPONSE_AUTHORITY","RESPONSE_TOOL",
        r.get("tools") in (None,[]) and r.get("tool_choice") in (None,"none","auto") and
        (r.get("max_tool_calls") is None or type(r["max_tool_calls"]) is int and r["max_tool_calls"]==0) and
        (r.get("parallel_tool_calls") is None or type(r["parallel_tool_calls"]) is bool) and
        _zero_counts(r.get("tool_usage"),_ZERO_TOOL_USAGE) and r.get("include") in (None,[]))
    _rf(stream,"RESPONSE_AUTHORITY","RESPONSE_STORAGE",r.get("store") is None or r.get("store") is False)
    _rf(stream,"RESPONSE_AUTHORITY","RESPONSE_TIER",r.get("service_tier") in (None,"default","auto"))
    _rf(stream,"RESPONSE_AUTHORITY","RESPONSE_PROGRAM",r.get("access_programs") in (None,{"cyber":"standard"}))
    _rf(stream,"RESPONSE_AUTHORITY","RESPONSE_CONTEXT",
        all(r.get(k) is None for k in ("instructions","previous_response_id","conversation","user","safety_identifier","prompt","moderation")) and
        (r.get("background") is None or r.get("background") is False) and r.get("metadata") in (None,{}) and
        r.get("input_transformations") in (None,[]) and r.get("image") in (None,{"context_compression":"enabled"},{"context_compression":"disabled"}))
    _rf(stream,"RESPONSE_AUTHORITY","RESPONSE_CACHE",
        (r.get("prompt_cache_key") is None or type(r["prompt_cache_key"]) is str and _inert_scalar(r["prompt_cache_key"])) and
        r.get("prompt_cache_retention") in (None,"in_memory","24h") and _cache_diagnostics(r.get("prompt_cache_diagnostics")) and _cache_options(r.get("prompt_cache_options")))
    _rf(stream,"RESPONSE_AUTHORITY","RESPONSE_DEFAULT_VALUE",
        (r.get("top_logprobs") is None or type(r["top_logprobs"]) is int and r["top_logprobs"]==0) and
        (r.get("max_output_tokens") is None or _int_bound(r["max_output_tokens"],1)) and
        (r.get("temperature") is None or _number_bound(r["temperature"],0,2)) and
        (r.get("top_p") is None or _number_bound(r["top_p"],0,1)) and
        r.get("truncation") in (None,"auto","disabled") and
        all(r.get(k) is None or _number_bound(r[k]) for k in ("created_at","completed_at")))
    if stream:stream.phase="RESPONSE_INPUT";stream.detail="RESPONSE_INPUT_VALUE"
    if r.get("input") not in (None,[]):
        ii=r["input"];need(type(ii) is list and len(ii)==1 and type(ii[0]) is dict)
        x=ii[0];need(set(x)<={"type","id","role","content","status"} and x.get("role")=="user" and x.get("type") in (None,"message"))
        if type(x.get("content")) is str:need(x["content"]==prompt)
        else:need(x.get("content")==[{"type":"input_text","text":prompt}])
    if stream:stream.phase="RESPONSE_REASONING";stream.detail="RESPONSE_REASONING_VALUE"
    reasoning=r.get("reasoning")
    if reasoning is not None:
        need(type(reasoning) is dict and set(reasoning)<={"effort","summary","generate_summary","context","experimental","mode"} and
             reasoning.get("effort") in (None,"low") and reasoning.get("summary") in (None,"auto","concise","detailed") and
             reasoning.get("generate_summary") in (None,"auto","concise","detailed") and
             reasoning.get("context") in (None,"auto","current_turn","all_turns") and reasoning.get("mode") in (None,"standard") and
             reasoning.get("experimental") in (None,{},{"persistent":None}))
    if "reasoning_effort" in r:need(r["reasoning_effort"] in (None,"low"))
    if stream:stream.phase="RESPONSE_TEXT";stream.detail="RESPONSE_TEXT_VALUE"
    if r.get("text") is not None:
        need(type(r["text"]) is dict and set(r["text"])<={"format","verbosity"} and
             r["text"].get("format") in (None,{"type":"text"}) and r["text"].get("verbosity") in (None,"low","medium","high"))
    if stream:stream.detail="NONE"
    return r

def _usage(x):
    # Usage is optional for reporting; no inferred remote quota or usage.
    if type(x) is not dict:return None
    i,o,t=(x.get(k) for k in ("input_tokens","output_tokens","total_tokens"))
    if not (all(type(v) is int and 0<=v<=2**31-1 for v in (i,o,t)) and i+o==t):return None
    return {"input_tokens":i,"output_tokens":o,"total_tokens":t}

class Stream:
    def __init__(self,model,prompt):
        self.model=model;self.prompt=prompt;self.rid=None;self.seq=None;self.items={};self.done={};self.delta=""
        self.msg=None;self.part_added=False;self.part_done=None;self.text_done=None
        self.completed=False;self.usage=None;self.error_shape="NONE";self.error_code="NONE"
        self.created=False;self.in_progress=False;self.queued=False;self.final=None;self.added=set()
        self.phase="SSE_FRAME";self.event_kind="NONE";self.detail="NONE"
    def parse(self,body):
        for e in _sse(body,self):self.event(e)
        self.phase="MISSING_COMPLETION";need(self.completed and self.final is not None)
        self.phase="NONE"
        return self.final,self.usage
    def register(self,i,ident,kind,added=False):
        if i in self.items:
            need(self.items[i]==(ident,kind))
        else:
            need(ident not in [v[0] for v in self.items.values()]);self.items[i]=(ident,kind)
        if kind=="message":
            need(self.msg in (None,i));self.msg=i
        if added:need(i not in self.added);self.added.add(i)
    def envelope(self,e,k):
        self.detail="ENVELOPE_MISSING";required=_EVENT_REQUIRED.get(k)
        if required is None:self.detail="UNKNOWN_EVENT";raise Hold("SIWC_STREAM_REFUSED")
        need(required<=set(e))
        keep=required|({"logprobs"} if k in ("response.output_text.delta","response.output_text.done") else set())
        for name in set(e)-keep:
            value=e[name]
            self.detail="ENVELOPE_META_TYPE"
            if name=="obfuscation":
                need(type(value) is str and len(value)<=4096 and "\x00" not in value)
                continue
            if name in ("event_id","request_id"):
                need(type(value) is str and 0<len(value)<=256 and _inert_scalar(value))
                continue
            if name=="response_id":
                r=e.get("response");expected=r.get("id") if type(r) is dict else self.rid
                self.detail="ENVELOPE_ID_MISMATCH";need(type(value) is str and expected is not None and value==expected)
                continue
            if name=="id":
                r=e.get("response");item=e.get("item")
                expected=r.get("id") if type(r) is dict else item.get("id") if type(item) is dict else e.get("item_id")
                self.detail="ENVELOPE_ID_MISMATCH";need(type(value) is str and expected is not None and value==expected)
                continue
            if name=="model":
                self.detail="ENVELOPE_ID_MISMATCH";need(value==self.model)
                continue
            self.detail="ENVELOPE_UNSAFE_EXTRA"
            need(name not in _ALL_EVENT_FIELDS and _META_NAME.fullmatch(name) and not _UNSAFE_META.search(name))
            self.detail="ENVELOPE_META_TYPE";need(_inert_scalar(value))
        self.detail="NONE";return {name:e[name] for name in keep if name in e}
    def event(self,e):
        k=e["type"];self.event_kind=k if k in STREAM_EVENTS else "OTHER"
        self.phase="EVENT_SEQUENCE";self.detail="EVENT_AFTER_COMPLETION";need(not self.completed)
        self.detail="SEQUENCE"
        seq=e.get("sequence_number")
        need(type(seq) is int and seq>=0 and (seq in (0,1) if self.seq is None else seq==self.seq+1))
        self.seq=seq;self.phase="EVENT_SHAPE";self.detail="NONE"
        if k in ("response.failed","response.incomplete","error"):
            self.error_shape,self.error_code=_error(e,True);raise Hold("SIWC_STREAM_REFUSED")
        e=self.envelope(e,k)
        if k in ("response.created","response.in_progress","response.queued"):
            self.detail="RESPONSE_ORDER";need(not self.items)
            self.detail="RESPONSE_OBJECT";r=e.get("response");need(type(r) is dict)
            self.detail="RESPONSE_ID";rid=_id(r.get("id"));need(self.rid in (None,rid));self.rid=rid
            self.detail="RESPONSE_ORDER"
            if k=="response.created":need(not self.created);self.created=True
            elif k=="response.in_progress":need(not self.in_progress);self.in_progress=True
            else:need(not self.queued and not self.in_progress);self.queued=True
            self.detail="NONE";r=_response_shape(r,self.model,rid,self.prompt,queued=k=="response.queued",stream=self);self.phase="OUTPUT_ITEM";need(r["output"]==[]);return
        if k=="response.completed":
            self.detail="RESPONSE_OBJECT";r=e.get("response");need(type(r) is dict)
            self.detail="RESPONSE_ID";rid=_id(r.get("id"));need(self.rid in (None,rid));self.rid=rid;self.detail="NONE"
            r=_response_shape(r,self.model,rid,self.prompt,True,stream=self)
            self.phase="OUTPUT_ITEM";out=r.get("output");need(type(out) is list and 1<=len(out)<=128)
            msgs=[]
            for i,x in enumerate(out):
                need(type(x) is dict and x.get("type") in ("message","reasoning"))
                ident=_id(x.get("id"));kind=x["type"];self.register(i,ident,kind)
                if kind=="message":msgs.append((i,_message(x)))
                else:_reasoning_item(x,True)
            self.phase="TERMINAL_RECONCILE";need(len(msgs)==1 and set(self.items)==set(range(len(out))))
            i,text=msgs[0];need(self.msg==i and text.startswith(self.delta))
            if self.text_done is not None:need(self.text_done==text)
            if self.part_done is not None:need(self.part_done==text)
            for j,(_,done_text) in self.done.items():
                if j==i:need(done_text==text)
            self.final=text;self.usage=_usage(r.get("usage"));self.completed=True;return
        # Official text/item events are optional evidence; terminal response is authoritative.
        # If present, every item, delta and duplicate must reconcile with that terminal.
        if k in ("response.output_item.added","response.output_item.done"):
            self.phase="OUTPUT_ITEM";need(set(e)=={"type","sequence_number","output_index","item"})
            x=e.get("item");need(type(x) is dict and x.get("type") in ("message","reasoning"))
            i=_idx(e.get("output_index"));ident=_id(x.get("id"));kind=x["type"]
            if kind=="reasoning":_reasoning_item(x,k.endswith(".done"))
            else:need({"type","id","role","content"}<=set(x)<={"type","id","role","status","content","phase"})
            need(i not in self.done);self.register(i,ident,kind,k.endswith(".added"))
            if k.endswith(".added"):
                if kind=="message":need(x.get("role")=="assistant" and x.get("content")==[] and x.get("status") in (None,"in_progress"))
                return
            if kind=="message":
                text=_message(x);need(text.startswith(self.delta))
                if self.text_done is not None:need(self.text_done==text)
                if self.part_done is not None:need(self.part_done==text)
                self.done[i]=(ident,text)
            else:self.done[i]=(ident,None)
            return
        self.phase="OUTPUT_TEXT";i=_idx(e.get("output_index"));ident=_id(e.get("item_id"));need(i not in self.done)
        if k in ("response.reasoning_summary_part.added","response.reasoning_summary_part.done",
                 "response.reasoning_summary_text.delta","response.reasoning_summary_text.done",
                 "response.reasoning_text.delta","response.reasoning_text.done"):
            self.register(i,ident,"reasoning")
            keys={"type","sequence_number","output_index","item_id"}
            if k.startswith("response.reasoning_summary"):
                _idx(e.get("summary_index"));keys.add("summary_index")
            else:_idx(e.get("content_index"));keys.add("content_index")
            if k.endswith("_part.added") or k.endswith("_part.done"):
                keys.add("part");z=e.get("part");need(type(z) is dict and set(z)=={"type","text"} and z.get("type")=="summary_text" and type(z.get("text")) is str)
            else:
                key="delta" if k.endswith(".delta") else "text";keys.add(key);need(type(e.get(key)) is str)
            need(set(e)==keys);return
        need(k in ("response.content_part.added","response.content_part.done","response.output_text.delta","response.output_text.done"))
        self.register(i,ident,"message");need(_idx(e.get("content_index"))==0)
        keys={"type","sequence_number","output_index","item_id","content_index"}
        if k=="response.content_part.added":
            need(set(e)==keys|{"part"} and not self.part_added and self.part_done is None and _plain(e.get("part"))=="");self.part_added=True;return
        need(self.part_done is None)
        if k=="response.output_text.delta":
            need(set(e)-{"logprobs"}==keys|{"delta"} and e.get("logprobs") in (None,[]))
            d=e.get("delta");need(self.text_done is None and type(d) is str)
            self.delta+=d;need(len(self.delta.encode())<=MAX_TEXT_BYTES and "\x00" not in self.delta);return
        if k=="response.output_text.done":
            need(set(e)-{"logprobs"}==keys|{"text"} and e.get("logprobs") in (None,[]))
            t=e.get("text");need(self.text_done is None and type(t) is str and t.startswith(self.delta));self.text_done=_text(t);return
        if k=="response.content_part.done":
            need(set(e)==keys|{"part"});t=_plain(e.get("part"));need(t.startswith(self.delta) and self.text_done in (None,t))
            self.part_done=_text(t);return
        raise Hold("SIWC_STREAM_REFUSED")

def run_text(session,admission,model,prompt,request_id,*,transport=None,pre_catalog=None,pre_send=None,timeout_seconds=120):
    """One attempt only after caller's durable owner claim; transport=None is OFF."""
    start=time.monotonic();raw=b"";post=False;admitted=False;catalog=False;reply=None;stream=None
    reason="SIWC_ADMISSION_REFUSED";shape="NONE";code="NONE";result=None;safe_id="invalid-request";phase="NONE";wire=None
    try:
        safe_id=_safe_request_id(request_id)
        need(type(model) is str and bool(_MODEL.fullmatch(model)) and type(prompt) is str,
             "SIWC_ADMISSION_REFUSED")
        raw=prompt.encode();need(0<len(raw)<=MAX_PROMPT_BYTES and "\x00" not in prompt,
             "SIWC_ADMISSION_REFUSED")
        need(transport is not None and callable(pre_catalog) and callable(pre_send) and type(timeout_seconds) in (int,float) and
             math.isfinite(timeout_seconds) and 0<timeout_seconds<=_MAX_TIMEOUT,"SIWC_ADMISSION_REFUSED")
        deadline=start+timeout_seconds;_admitted(session,admission,model,_digest(raw),time.time())
        # Separate read-only guard validates ACTIVE generation before GET and
        # holds the store lock until catalog settlement. It releases before
        # pre_send so STOP/signout/refresh can take effect.
        with pre_catalog(session,admission,safe_id,deadline):
            _admitted(session,admission,model,_digest(raw),time.time())
            need(time.monotonic()<deadline,"SIWC_TRANSPORT_REFUSED")
            reason="SIWC_TRANSPORT_REFUSED"
            reply=_reply(transport.request("GET","/v1/models",session.access_token,None,deadline))
        need(time.monotonic()<=deadline,"SIWC_TRANSPORT_REFUSED")
        if reply.status!=200:
            shape,code=_error(reply.body);raise Hold("SIWC_HTTP_REFUSED")
        need(reply.content_type.split(";")[0].strip().lower()=="application/json","SIWC_CATALOG_REFUSED")
        _catalog(reply.body,model);catalog=True
        reason="SIWC_ADMISSION_REFUSED"
        _admitted(session,admission,model,_digest(raw),time.time())
        need(time.monotonic()<deadline,"SIWC_TRANSPORT_REFUSED")
        body=json.dumps({"model":model,"input":[{"role":"user","content":prompt}],
                         "store":False,"stream":True,"tools":[],"tool_choice":"none",
                         "reasoning":{"effort":"low"}},ensure_ascii=False,separators=(",",":")).encode()
        need(len(body)<=131072,"SIWC_ADMISSION_REFUSED")
        # This context is the trusted integration's durable dispatch fence.
        # It must revalidate ACTIVE store generation and core STOP/claim after
        # catalog, make exactly one durable SENDING transition, and keep the
        # exclusion lock through POST settlement. No arbitrary boolean permit.
        with pre_send(session,admission,safe_id,deadline) as permit:
            admitted=True  # The context may already have durably marked SENDING.
            need(type(permit) is SendPermit,"SIWC_ADMISSION_REFUSED")
            permit.consume(session,admission,safe_id)
            _admitted(session,admission,model,_digest(raw),time.time())
            need(time.monotonic()<deadline,"SIWC_TRANSPORT_REFUSED")
            reason="SIWC_TRANSPORT_REFUSED";post=True;reply=None
            reply=_reply(transport.request("POST","/v1/responses",session.access_token,body,deadline))
            need(time.monotonic()<=deadline,"SIWC_TRANSPORT_REFUSED")
            if reply.status!=200:
                shape,code=_error(reply.body);raise Hold("SIWC_HTTP_REFUSED")
            phase="CONTENT_TYPE";wire=_wire_class(reply.content_type,reply.body)
            # The official SDK selects SSE by the requested streaming mode before
            # its non-stream MIME check. Accept only an unmistakable SSE body with
            # standard or known generic media labels; full strict parser remains
            # authoritative. JSON/HTML bodies, unknown media, and empty data HOLD.
            need(wire["media"] in {"SSE","MISSING","JSON","BINARY","TEXT"} and
                 wire["framing"]=="SSE","SIWC_STREAM_REFUSED")
            reason="SIWC_STREAM_REFUSED";stream=Stream(model,prompt);result,usage=stream.parse(reply.body)
            need(time.monotonic()<=deadline,"SIWC_TRANSPORT_REFUSED")
            # Neither output nor diagnostics may contain the actual bearer token.
            stream.phase="TOKEN_ECHO";need(session.access_token not in result,"SIWC_STREAM_REFUSED");stream.phase="NONE"
        reason="SIWC_TEXT_COMPLETED"
    except Hold as e:reason=str(e);result=None
    except Exception:reason=reason if reason in REASONS else "SIWC_TRANSPORT_REFUSED";result=None
    if stream and stream.error_shape!="NONE":shape,code=stream.error_shape,stream.error_code
    state=VERIFIED_OUTPUT if result is not None else HOLD_UNKNOWN_SEND if admitted or post else HOLD_LOCAL_CONFIG
    r=_receipt(safe_id,raw,"siwc_direct",state,reason,launched=post,output=result,
               stdout=reply.body if post and reply is not None else None,
               elapsed_ms=int((time.monotonic()-start)*1000))
    r.receipt["siwc_diagnostic"]={"catalog_checked":catalog,"send_admitted":admitted,"post_attempted":post,
        "completed":result is not None,"http_status":reply.status if reply is not None else None,
        "request_id_sha":reply.request_id_sha if reply is not None else None,
        "error_shape":shape,"error_code":code,
        "usage":stream.usage if result is not None and stream is not None else None,
        "transport_closed":transport.last_closed if type(transport) is FixedHTTPS else None}
    if wire is not None:r.receipt["siwc_diagnostic"]["stream_wire"]=wire
    if reason=="SIWC_STREAM_REFUSED":
        r.receipt["siwc_diagnostic"]["stream_failure"]={"phase":stream.phase if stream is not None else phase,"event":stream.event_kind if stream is not None else "NONE","detail":stream.detail if stream is not None else "NONE"}
    return r
