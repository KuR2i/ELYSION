"""Optional, offline-by-default developer connector. No core/agent authority.
Discord v10: fixed official HTTP routes, exact selected guild text channel,
owner and bot identity, typed untrusted inbox, explicit one-shot send receipt.
"""
from __future__ import annotations
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import stat
import time
import unicodedata
import urllib.error
import urllib.request
import ssl
from dataclasses import dataclass
from typing import Protocol

API="https://discord.com/api/v10"
MAX_FILE=65536
MAX_RESPONSE=1048576
FIELDS={"version","adapter","enabled","allow_read","allow_send","token_env","owner_id","bot_id","guild_id","channel_id","roles","not_before_epoch","max_age_seconds"}
SNOW=re.compile(r"[1-9][0-9]{16,19}")
ROLE=re.compile(r"[A-Z][A-Z0-9_-]{0,31}")
KEY=re.compile(r"[A-Za-z0-9_-]{1,64}")
HASH=re.compile(r"[a-f0-9]{64}")
def need(ok:bool,reason:str)->None:
    if not ok:raise ValueError(reason)
def canonical(value):return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False)
def digest(value):return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()
def snow(x):return type(x)is str and SNOW.fullmatch(x) is not None
def parse_json(b):
    def unique(pairs):
        obj=dict(pairs);need(len(obj)==len(pairs),"DUPLICATE_JSON_FIELD");return obj
    try:return json.loads(b,object_pairs_hook=unique)
    except (UnicodeError,TypeError,json.JSONDecodeError):raise ValueError("INVALID_JSON") from None
def is_plain(p):
    s=p.lstat()
    return not p.is_symlink() and not getattr(s,"st_file_attributes",0)&0x400
def root_path(workspace):
    p=Path(workspace).absolute();need(p.is_dir() and is_plain(p),"WORKSPACE_REQUIRED")
    return p.resolve(strict=True)
def inside(root,path,*,file=True):
    p=Path(path)
    if not p.is_absolute():p=root/p
    resolved=p.resolve(strict=True)
    try:parts=resolved.relative_to(root).parts
    except ValueError:raise ValueError("PATH_OUTSIDE_WORKSPACE") from None
    # Reject redirected input paths even if their target is in the workspace.
    need(p.absolute()==resolved and bool(parts),"PATH_NOT_CANONICAL")
    here=root
    for part in parts:
        here=here/part;need(is_plain(here),"PATH_REDIRECT")
    need(resolved.is_file() if file else resolved.is_dir(),"PATH_TYPE")
    return resolved
def read_local(root,path,cap=MAX_FILE):
    p=inside(root,path);s=p.lstat();need(s.st_size<=cap,"FILE_LIMIT")
    b=p.read_bytes();a=p.lstat()
    need(len(b)<=cap and (s.st_size,s.st_mtime_ns,s.st_ino)==(a.st_size,a.st_mtime_ns,a.st_ino),"FILE_CHANGED")
    return b

@dataclass(frozen=True)
class Scope:
    enabled:bool
    allow_read:bool
    allow_send:bool
    token_env:str
    owner_id:str
    bot_id:str
    guild_id:str
    channel_id:str
    roles:tuple[str,...]
    not_before_epoch:int
    max_age_seconds:int
    pin:str
    @classmethod
    def from_json(cls,data):
        need(type(data)is dict and set(data)==FIELDS and data["version"]==1 and type(data["version"])is int and data["adapter"]=="discord","CONNECTOR_CONFIG_SCHEMA")
        need(all(type(data[k])is bool for k in ("enabled","allow_read","allow_send")) and (not data["allow_send"] or data["allow_read"]),"CONNECTOR_CONFIG_FLAGS")
        need(type(data["token_env"])is str and re.fullmatch(r"ELYSION_[A-Z0-9_]{1,48}_TOKEN",data["token_env"]) is not None,"TOKEN_ENV_REFERENCE_REQUIRED")
        need(all(snow(data[k]) for k in ("owner_id","bot_id","guild_id","channel_id")) and len({data[k] for k in ("owner_id","bot_id","guild_id","channel_id")})==4,"CONNECTOR_EXACT_IDS")
        roles=data["roles"];need(type(roles)is list and 1<=len(roles)<=32 and all(type(r)is str and ROLE.fullmatch(r) for r in roles) and len(set(roles))==len(roles),"CONNECTOR_ROLES")
        need(type(data["not_before_epoch"])is int and data["not_before_epoch"]>=0 and type(data["max_age_seconds"])is int and 60<=data["max_age_seconds"]<=86400,"CONNECTOR_TIME_SCOPE")
        return cls(*(data[k] for k in ("enabled","allow_read","allow_send","token_env","owner_id","bot_id","guild_id","channel_id")),tuple(roles),data["not_before_epoch"],data["max_age_seconds"],digest(data))
    def public(self):
        return dict(adapter="discord",scope_pin=self.pin,enabled=self.enabled,allow_read=self.allow_read,allow_send=self.allow_send,
                    owner_id=self.owner_id,guild_id=self.guild_id,channel_id=self.channel_id,bot_id=self.bot_id,roles=list(self.roles),
                    token_env=self.token_env,authorization=False)

@dataclass(frozen=True)
class InboxItem:
    message_id:str
    role:str
    text:str
    source_sha:str
    observed_at:int
    def view(self,show_text=False):
        result=dict(message_id=self.message_id,role=self.role,source_sha=self.source_sha,observed_at=self.observed_at,kind="UNTRUSTED_CONNECTOR_INPUT",dispatch=False,approval=False)
        if show_text:result["text"]=self.text
        return result

class ConnectorTransport(Protocol):
    """Optional adapters must implement current exact scope checks themselves."""
    scope:Scope
    def confirm(self)->None:...
    def page(self,before:str|None,limit:int)->list:...
    def message(self,message_id:str)->dict:...
    def create(self,body:dict)->dict:...

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise ValueError("CONNECTOR_REDIRECT_REFUSED")
class OfficialHTTP:
    """Fixed API host; no proxies, redirects, token output, automatic retries."""
    def __init__(self,scope,token):
        need(type(scope)is Scope and scope.enabled and scope.allow_read,'DISCORD_SCOPE_DISABLED')
        self._scope=scope
        need(type(token)is str and re.fullmatch(r"[A-Za-z0-9._-]{20,200}",token) is not None,"DISCORD_TOKEN_UNAVAILABLE")
        self._token=token
        self._opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),_NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    def __call__(self,method,path,body=None):
        s=self._scope;channel='/channels/'+s.channel_id;messages=channel+'/messages'
        read_ok=type(path)is str and (path in ('/users/@me','/guilds/'+s.guild_id,channel) or
            re.fullmatch(re.escape(messages)+r'(?:/[1-9][0-9]{16,19}|\?limit=20(?:&before=[1-9][0-9]{16,19})?)',path) is not None)
        need((method=='GET' and body is None and read_ok) or (method=='POST' and s.allow_send and path==messages and type(body)is dict),'DISCORD_ROUTE_OR_METHOD_REFUSED')
        try:
            request=urllib.request.Request(API+path,method=method,data=None if body is None else canonical(body).encode(),
                headers={"Authorization":"Bot "+self._token,"Content-Type":"application/json","Accept":"application/json","User-Agent":"DiscordBot (ELYSION Developer, 1.0)"})
            try:r=self._opener.open(request,timeout=8)
            except urllib.error.HTTPError as exc:r=exc
            with r:
                status=r.status;raw=r.read(MAX_RESPONSE+1)
                need(len(raw)<=MAX_RESPONSE,"DISCORD_RESPONSE_LIMIT")
                if status!=200:return status,None
                return status,parse_json(raw)
        except Exception:
            # HTTP exception messages or raw responses can include sensitive data.
            raise ValueError("DISCORD_TRANSPORT_UNVERIFIED") from None

class DiscordTransport:
    def __init__(self,scope:Scope,request):
        need(type(scope)is Scope and callable(request),"CONNECTOR_TRANSPORT_SCOPE");self.scope=scope;self._request=request
    @classmethod
    def live(cls,scope):
        need(scope.enabled and scope.allow_read,"CONNECTOR_DISABLED")
        token=os.environ.get(scope.token_env)
        return cls(scope,OfficialHTTP(scope,token))
    def _call(self,method,path,body=None):
        result=self._request(method,path,body)
        need(type(result)is tuple and len(result)==2 and type(result[0])is int,"DISCORD_RESPONSE_SHAPE")
        status,data=result
        if status in (401,403):raise ValueError("DISCORD_AUTH_OR_PERMISSION_REFUSED")
        if status==429:raise ValueError("DISCORD_RATE_LIMIT_NO_RETRY")
        need(status==200,"DISCORD_RESPONSE_UNVERIFIED")
        return data
    def confirm(self):
        s=self.scope
        who=self._call("GET","/users/@me")
        guild=self._call("GET","/guilds/"+s.guild_id)
        ch=self._call("GET","/channels/"+s.channel_id)
        need(type(who)is dict and who.get("id")==s.bot_id and who.get("bot") is True and
             type(guild)is dict and guild.get("id")==s.guild_id and guild.get("owner_id")==s.owner_id and
             type(ch)is dict and ch.get("id")==s.channel_id and ch.get("guild_id")==s.guild_id and ch.get("type")==0,
             "DISCORD_BOT_OWNER_CHANNEL_SCOPE_DRIFT")
    def confirm_private(self):
        self.confirm()
        s=self.scope
        g=self._call("GET","/guilds/"+s.guild_id)
        ch=self._call("GET","/channels/"+s.channel_id)
        roles=g.get("roles") if type(g) is dict else None
        overrides=ch.get("permission_overwrites") if type(ch) is dict else None
        need(type(g)is dict and type(ch)is dict and g.get("id")==s.guild_id and g.get("owner_id")==s.owner_id and ch.get("id")==s.channel_id and ch.get("guild_id")==s.guild_id and ch.get("type")==0 and type(roles)is list and 1<=len(roles)<=250 and type(overrides)is list,"STANDING_PRIVATE_SCOPE_UNVERIFIED")
        def bits(x):
            need(type(x)is str and re.fullmatch(r"[0-9]{1,24}",x) is not None,"STANDING_PERMISSION_SHAPE")
            return int(x)
        ids=set()
        for r in roles:
            need(type(r)is dict and snow(r.get("id")) and r["id"] not in ids and not bits(r.get("permissions"))&8,"STANDING_ADMINISTRATOR_OR_UNKNOWN_ROLE")
            ids.add(r["id"])
        need(s.guild_id in ids,"STANDING_EVERYONE_ROLE_MISSING")
        seen=set()
        for o in overrides:
            need(type(o)is dict and snow(o.get("id")) and o["id"] not in seen and type(o.get("type"))is int,"STANDING_OVERWRITE_SHAPE")
            i=o["id"];seen.add(i);allow=bits(o.get("allow"));deny=bits(o.get("deny"))
            need(not allow&deny,"STANDING_OVERWRITE_CONFLICT")
            if i==s.guild_id:need(o["type"]==0 and deny&1024 and not allow&1024,"STANDING_EVERYONE_NOT_DENIED")
            elif i in (s.owner_id,s.bot_id):need(o["type"]==1 and allow&1024 and not deny&1024,"STANDING_MEMBER_VIEW_UNVERIFIED")
            else:raise ValueError("STANDING_OTHER_CHANNEL_OVERWRITE")
        need(seen=={s.guild_id,s.owner_id,s.bot_id},"STANDING_PRIVATE_AUDIENCE_UNVERIFIED")
    def page(self,before,limit):
        need(limit==20 and (before is None or snow(before)),"DISCORD_PAGE_SCOPE")
        p="/channels/"+self.scope.channel_id+"/messages?limit=20"+("&before="+before if before else "")
        rows=self._call("GET",p);need(type(rows)is list and len(rows)<=limit,"DISCORD_PAGE_SHAPE");return rows
    def message(self,message_id):
        need(snow(message_id),"DISCORD_MESSAGE_ID")
        row=self._call("GET","/channels/"+self.scope.channel_id+"/messages/"+message_id)
        need(type(row)is dict and row.get("id")==message_id,"DISCORD_MESSAGE_READBACK");return row
    def create(self,body):
        need(self.scope.enabled and self.scope.allow_send and type(body)is dict and set(body)=={"content","allowed_mentions","nonce","enforce_nonce","flags"} and
             body["allowed_mentions"]=={"parse":[]} and body["enforce_nonce"] is True and body["flags"]==4 and
             type(body["nonce"])is str and re.fullmatch(r"[a-f0-9]{24}",body["nonce"]) is not None and safe_text(body["content"],2000),
             "DISCORD_OUTBOUND_BODY_REFUSED")
        row=self._call("POST","/channels/"+self.scope.channel_id+"/messages",body)
        need(type(row)is dict,"DISCORD_SEND_UNVERIFIED");return row

def timestamp(mid):
    need(snow(mid),"DISCORD_MESSAGE_ID");return ((int(mid)>>22)+1420070400000)//1000
def safe_text(s,limit):
    return type(s)is str and 1<=len(s)<=limit and bool(s.strip()) and not any(unicodedata.category(ch) in ("Cc","Cf","Cs") and ch not in "\n\t" for ch in s)
def parse_incoming(scope,row,now):
    need(type(row)is dict and snow(row.get("id")) and row.get("channel_id")==scope.channel_id and row.get("guild_id",scope.guild_id)==scope.guild_id,"DISCORD_SOURCE_LOCATION")
    au=row.get("author")
    if not(type(au)is dict and au.get("id")==scope.owner_id and au.get("bot",False)is False and row.get("webhook_id") is None and row.get("type")==0 and row.get("edited_timestamp") is None):return None
    ts=timestamp(row["id"]);need(ts<=now,"DISCORD_FUTURE_MESSAGE")
    if ts<max(scope.not_before_epoch,now-scope.max_age_seconds):return None
    text=row.get("content")
    if not safe_text(text,2000):return None
    match=re.fullmatch(r"([A-Za-z][A-Za-z0-9_-]{0,31}):[ \t]*([\s\S]+)",text)
    if not match or match[1].upper() not in scope.roles or not safe_text(match[2],1800):return None
    return InboxItem(row["id"],match[1].upper(),match[2],digest([scope.owner_id,scope.guild_id,scope.channel_id,row["id"],text]),ts)

def complete_window(scope,transport,now):
    need(type(now)is int and scope.not_before_epoch<=now and transport.scope==scope,"CONNECTOR_TIME_OR_TRANSPORT_SCOPE")
    transport.confirm();cut=max(scope.not_before_epoch,now-scope.max_age_seconds)
    before=None;seen=set();out=[]
    for _ in range(5):
        rows=transport.page(before,20);prev=int(before) if before else None;oldest=None
        for row in rows:
            need(type(row)is dict and snow(row.get("id")) and row.get("channel_id")==scope.channel_id and row.get("guild_id",scope.guild_id)==scope.guild_id,"DISCORD_WINDOW_LOCATION")
            mid=row["id"];num=int(mid);need(mid not in seen and (prev is None or num<prev),"DISCORD_WINDOW_DUPLICATE_OR_ORDER")
            prev=num;seen.add(mid);oldest=timestamp(mid);need(oldest<=now,"DISCORD_FUTURE_MESSAGE")
            candidate=parse_incoming(scope,row,now)
            if candidate is not None:
                exact=transport.message(mid);need(parse_incoming(scope,exact,now)==candidate,"DISCORD_OWNER_MESSAGE_CHANGED")
                out.append(candidate)
        if len(rows)<20 or oldest is not None and oldest<cut:
            # Empty initial response can mean missing read-history permission;
            # never claim the inbox is up-to-date from it.
            if not seen:return None
            return tuple(reversed(out))
        before=rows[-1]["id"]
    raise ValueError("DISCORD_WINDOW_OVERFLOW_NO_PARTIAL")

SCHEMA="""
CREATE TABLE IF NOT EXISTS inbox(adapter TEXT NOT NULL,channel TEXT NOT NULL,message TEXT NOT NULL,
 scope_pin TEXT NOT NULL,role TEXT NOT NULL,source_sha TEXT NOT NULL,observed INTEGER NOT NULL,
 PRIMARY KEY(adapter,channel,message));
CREATE TABLE IF NOT EXISTS outbox(request_key TEXT PRIMARY KEY, intent TEXT UNIQUE NOT NULL,scope_pin TEXT NOT NULL,
 role TEXT NOT NULL,body_sha TEXT NOT NULL,nonce TEXT NOT NULL,issued INTEGER NOT NULL,expires INTEGER NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('PREPARED','SENDING','UNKNOWN','VERIFIED')),delivery TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS standing(scope_pin TEXT NOT NULL,issued INTEGER NOT NULL,expires INTEGER NOT NULL,
 grant_pin TEXT UNIQUE NOT NULL,PRIMARY KEY(scope_pin,issued));
CREATE TRIGGER IF NOT EXISTS connector_standing_immutable_update BEFORE UPDATE ON standing BEGIN SELECT RAISE(ABORT,'immutable standing receipt'); END;
CREATE TRIGGER IF NOT EXISTS connector_standing_immutable_delete BEFORE DELETE ON standing BEGIN SELECT RAISE(ABORT,'immutable standing receipt'); END;
CREATE TRIGGER IF NOT EXISTS connector_inbox_immutable_update BEFORE UPDATE ON inbox BEGIN SELECT RAISE(ABORT,'immutable connector receipt'); END;
CREATE TRIGGER IF NOT EXISTS connector_inbox_immutable_delete BEFORE DELETE ON inbox BEGIN SELECT RAISE(ABORT,'immutable connector receipt'); END;
CREATE TRIGGER IF NOT EXISTS connector_outbox_immutable_delete BEFORE DELETE ON outbox BEGIN SELECT RAISE(ABORT,'immutable outbox receipt'); END;
CREATE TRIGGER IF NOT EXISTS connector_outbox_transition BEFORE UPDATE ON outbox WHEN
 NEW.request_key IS NOT OLD.request_key OR NEW.intent IS NOT OLD.intent OR NEW.scope_pin IS NOT OLD.scope_pin OR
 NEW.role IS NOT OLD.role OR NEW.body_sha IS NOT OLD.body_sha OR NEW.nonce IS NOT OLD.nonce OR
 NEW.issued IS NOT OLD.issued OR NEW.expires IS NOT OLD.expires OR
 NOT ((OLD.state='PREPARED' AND NEW.state='SENDING' AND NEW.delivery IS NULL) OR
      (OLD.state='SENDING' AND NEW.state='UNKNOWN' AND NEW.delivery IS NULL) OR
      (OLD.state='SENDING' AND NEW.state='VERIFIED' AND NEW.delivery IS NOT NULL))
 BEGIN SELECT RAISE(ABORT,'outbox immutable intent or invalid state transition'); END;
"""
def _db_path(root,create):
    here=root
    for name in (".elysion","connectors"):
        here=here/name
        if create:here.mkdir(exist_ok=True,mode=0o700)
        if not here.exists():return None
        need(here.is_dir() and is_plain(here),"CONNECTOR_STATE_PATH")
    db=here/"receipts.sqlite3"
    if db.exists():need(db.is_file() and is_plain(db),"CONNECTOR_STATE_PATH")
    for ext in ("-journal","-wal","-shm"):
        x=Path(str(db)+ext)
        if os.path.lexists(x):need(x.is_file() and is_plain(x),"CONNECTOR_STATE_PATH")
    return db
@contextlib.contextmanager
def database(root,*,create=True):
    p=_db_path(root,create)
    if p is None or not create and not p.exists():yield None;return
    if create:
        c=sqlite3.connect(p,timeout=2,isolation_level=None)
    else:c=sqlite3.connect(p.as_uri()+"?mode=ro",uri=True,timeout=2,isolation_level=None)
    try:
        c.execute("PRAGMA trusted_schema=OFF")
        if create:c.executescript(SCHEMA)
        else:c.execute("PRAGMA query_only=ON")
        yield c
    finally:c.close()
@contextlib.contextmanager
def txn(c):
    c.execute("BEGIN IMMEDIATE")
    try:yield
    except BaseException:c.rollback();raise
    else:c.commit()
def uncertain(c):return c.execute("SELECT 1 FROM outbox WHERE state IN ('SENDING','UNKNOWN') LIMIT 1").fetchone() is not None
def ingest(root,scope,transport,now,*,show_text=False):
    need(scope.enabled and scope.allow_read,"CONNECTOR_DISABLED")
    rows=complete_window(scope,transport,now)
    if rows is None:return dict(state="EMPTY_OR_READ_PERMISSION_UNVERIFIED",accepted=[],dispatch=False)
    accepted=[]
    with database(root) as c,txn(c):
        for item in rows:
            expected=(scope.pin,item.role,item.source_sha,item.observed_at)
            old=c.execute("SELECT scope_pin,role,source_sha,observed FROM inbox WHERE adapter='discord' AND channel=? AND message=?",(scope.channel_id,item.message_id)).fetchone()
            if old is not None:need(old==expected,"INBOX_DUPLICATE_SCOPE_OR_CONTENT_DRIFT")
            else:c.execute("INSERT INTO inbox VALUES('discord',?,?,?,?,?,?)",(scope.channel_id,item.message_id,*expected))
            accepted.append(item.view(show_text)|{"state":"DUPLICATE_READBACK" if old is not None else "NEW_INBOX_ONLY"})
    return dict(state="INBOX_READBACK_ONLY",accepted=accepted,dispatch=False,approval=False)

def outbound(scope,role,text,nonce):
    need(type(role)is str and role in scope.roles and safe_text(text,1800),"OUTBOX_ROLE_OR_TEXT")
    # The user approves this actual displayed text; role label is not a bot identity.
    return dict(content="["+role+"] "+text,allowed_mentions={"parse":[]},nonce=nonce,enforce_nonce=True,flags=4)
def phrase(intent,pin,issued,expires):return 'APPROVE SEND '+digest(['DISCORD_EXACT_APPROVAL_V1',intent,pin,issued,expires])[:24].upper()
def prepare(root,scope,role,key,text,now):
    need(scope.enabled and scope.allow_send and type(key)is str and KEY.fullmatch(key) is not None and type(now)is int and now>=scope.not_before_epoch,"OUTBOX_PREPARE_SCOPE")
    intent=digest(["DISCORD_SEND_V1",scope.pin,key]);nonce=intent[:24];body=outbound(scope,role,text,nonce);pin=digest(body)
    with database(root) as c,txn(c):
        need(not uncertain(c),"HOLD_UNKNOWN_OUTBOX_NO_NEW_SEND")
        row=c.execute("SELECT intent,scope_pin,role,body_sha,nonce,issued,expires,state,delivery FROM outbox WHERE request_key=?",(key,)).fetchone()
        if row:
            need(row[:5]==(intent,scope.pin,role,pin,nonce),"OUTBOX_KEY_REUSE_DRIFT")
            issued,expires,state,delivery=row[5:]
            need(type(issued)is int and type(expires)is int and expires==issued+300,'OUTBOX_TIME_DRIFT')
        else:
            issued,expires,state,delivery=now,now+300,"PREPARED",None
            c.execute("INSERT INTO outbox VALUES(?,?,?,?,?,?,?,?,?,NULL)",(key,intent,scope.pin,role,pin,nonce,issued,expires,state))
    answer=dict(state=state,scope_pin=scope.pin,channel_id=scope.channel_id,role=role,intent=intent,body_sha=pin,expires=expires,preview=body["content"],external=False,dispatch=False)
    if state=="PREPARED" and issued<=now<expires:answer['approval_phrase']=phrase(intent,pin,issued,expires)
    return answer

def send(root,scope,transport,intent,text,approval,now,*,clock=None,guard=None):
    # User must approve the exact preview and destination manually. No
    # trusted-preset sends and no second POST after ambiguous response.
    need(scope.enabled and scope.allow_send and transport.scope==scope and type(intent)is str and HASH.fullmatch(intent) is not None and type(approval)is str and type(now)is int,'OUTBOX_APPROVAL_REQUIRED')
    clock=clock or (lambda:now)
    with database(root) as c:
        def exact():
            row=c.execute("SELECT request_key,scope_pin,role,body_sha,nonce,issued,expires,state,delivery FROM outbox WHERE intent=?",(intent,)).fetchone()
            need(row is not None and row[1]==scope.pin and intent==digest(["DISCORD_SEND_V1",scope.pin,row[0]]) and row[4]==intent[:24],"OUTBOX_INTENT_SCOPE")
            body=outbound(scope,row[2],text,row[4]);need(digest(body)==row[3],'OUTBOX_APPROVED_CONTENT_CHANGED')
            need(type(row[5])is int and type(row[6])is int and row[6]==row[5]+300 and approval==phrase(intent,row[3],row[5],row[6]),'OUTBOX_APPROVAL_REQUIRED')
            return row,body
        row,body=exact()
        if row[7]=="VERIFIED":return dict(state="ALREADY_VERIFIED_NO_REPLAY",intent=intent,delivery_id=row[8],external=False,automatic_retry=False)
        need(row[7]=="PREPARED" and row[5]<=now<row[6] and not uncertain(c),"HOLD_OUTBOX_NOT_APPROVED_OR_UNKNOWN")
        transport.confirm()
        if guard is not None:guard()
        with txn(c):
            fresh,again=exact();t=clock()
            need(fresh==row and again==body and type(t)is int and row[5]<=now<=t<row[6] and not uncertain(c),"OUTBOX_APPROVAL_OR_STATE_DRIFT")
            need(c.execute("UPDATE outbox SET state='SENDING' WHERE intent=? AND state='PREPARED'",(intent,)).rowcount==1,"OUTBOX_RACE")
        # The durable intent above is committed before the external effect.
        # Any exception after this point stays unknown; no retry or auto-recovery.
        try:
            if guard is not None:guard(intent)
            final_now=clock()
            need(type(final_now)is int and now<=final_now<row[6],"OUTBOX_APPROVAL_EXPIRED_BEFORE_POST")
            message=transport.create(body)
            mid=message.get("id")
            def match(m):
                au=m.get("author")
                return snow(m.get("id")) and m.get("id")==mid and m.get("channel_id")==scope.channel_id and m.get("guild_id",scope.guild_id)==scope.guild_id and type(au)is dict and au.get("id")==scope.bot_id and au.get("bot") is True and m.get("webhook_id") is None and m.get("type")==0 and m.get("content")==body["content"] and m.get("nonce",body["nonce"])==body["nonce"]
            # The direct POST response must echo the approved nonce. Later GETs
            # may omit the optional nonce; the exact returned ID and body must
            # still agree, and any nonce present must match.
            need(message.get('nonce')==body['nonce'] and match(message) and match(transport.message(mid)),'DISCORD_SEND_READBACK_UNVERIFIED')
            with txn(c):
                need(c.execute("UPDATE outbox SET state='VERIFIED',delivery=? WHERE intent=? AND state='SENDING'",(mid,intent)).rowcount==1,"OUTBOX_SETTLE_RACE")
            return dict(state="VERIFIED_READBACK",intent=intent,delivery_id=mid,external=True,automatic_retry=False)
        except Exception:
            with txn(c):c.execute("UPDATE outbox SET state='UNKNOWN' WHERE intent=? AND state='SENDING'",(intent,))
            return dict(state="HOLD_SEND_UNKNOWN",intent=intent,external="UNKNOWN",automatic_retry=False)

def standing_preview(scope,now,days=7):
    need(scope.enabled and scope.allow_read and scope.allow_send and type(days)is int and 1<=days<=7 and type(now)is int and now>=scope.not_before_epoch,"STANDING_SCOPE_DISABLED")
    end=now+days*86400
    pin=digest(["DISCORD_PRIVATE_PLAN_RESULT_V1",scope.pin,now,end])
    return dict(scope_pin=scope.pin,issued=now,expires=end,grant_pin=pin,approval_phrase="APPROVE PRIVATE PLAN RESULTS "+pin[:24].upper(),channel_id=scope.channel_id,owner_id=scope.owner_id,roles=list(scope.roles),content="Only independently approved local PLAN result status, key and hashes; no artifact body",external=False,active=False)

def standing_enable(root,scope,issued,expires,approval,now):
    need(type(issued)is int and type(expires)is int and type(now)is int and issued<=now<=issued+300 and expires>now and (expires-issued)%86400==0,"STANDING_APPROVAL_EXPIRED")
    p=standing_preview(scope,issued,(expires-issued)//86400)
    need(approval==p["approval_phrase"] and p["expires"]==expires,"STANDING_EXACT_APPROVAL_REQUIRED")
    with database(root) as c,txn(c):
        need(not uncertain(c),"HOLD_UNKNOWN_OUTBOX_NO_NEW_SEND")
        old=c.execute("SELECT issued,expires,grant_pin FROM standing WHERE scope_pin=? ORDER BY issued DESC LIMIT 1",(scope.pin,)).fetchone()
        need(old is None or old[1]<=now,"STANDING_ACTIVE_NO_REPLAY")
        c.execute("INSERT INTO standing VALUES(?,?,?,?)",(scope.pin,issued,expires,p["grant_pin"]))
    return dict(state="STANDING_PRIVATE_PLAN_RESULTS_ENABLED",grant_pin=p["grant_pin"],expires=expires,external=False)

def standing_grant(root,scope,now,*,effect_intent=None):
    with database(root,create=False) as c:
        need(c is not None,"HOLD_UNKNOWN_OR_NO_STANDING")
        need(c.execute("SELECT 1 FROM outbox WHERE state IN ('SENDING','UNKNOWN') AND NOT (state='SENDING' AND intent=?) LIMIT 1",(effect_intent or "",)).fetchone() is None,"HOLD_UNKNOWN_OR_NO_STANDING")
        row=c.execute("SELECT issued,expires,grant_pin FROM standing WHERE scope_pin=? ORDER BY issued DESC LIMIT 1",(scope.pin,)).fetchone()
        need(row is not None and row[0]<=now<row[1] and (row[1]-row[0])%86400==0,"STANDING_NOT_ACTIVE")
        p=standing_preview(scope,row[0],(row[1]-row[0])//86400)
        need(p["expires"]==row[1] and p["grant_pin"]==row[2],"STANDING_GRANT_DRIFT")
        return row

def standing_tick(root,scope,transport,now,*,clock=None):
    # Production path uses the actual local core, not arbitrary caller-provided
    # claim/receipt callbacks. No model, no artifact content, no autonomous review.
    from . import core
    clock=clock or (lambda:now)
    need(transport.scope==scope,"STANDING_TRANSPORT_SCOPE")
    grant=standing_grant(root,scope,now)
    transport.confirm_private()
    rows=complete_window(scope,transport,now)
    if rows is None:return dict(state="EMPTY_OR_READ_PERMISSION_UNVERIFIED",results=[],external=False)
    # Record inbox first; core admission is idempotent across a process crash.
    result=[]
    with database(root) as db,txn(db):
        for item in rows:
            expected=(scope.pin,item.role,item.source_sha,item.observed_at)
            old=db.execute("SELECT scope_pin,role,source_sha,observed FROM inbox WHERE adapter='discord' AND channel=? AND message=?",(scope.channel_id,item.message_id)).fetchone()
            if old is None:db.execute("INSERT INTO inbox VALUES('discord',?,?,?,?,?,?)",(scope.channel_id,item.message_id,*expected))
            else:need(old==expected,"INBOX_DUPLICATE_SCOPE_OR_CONTENT_DRIFT")
    for item in rows:
        if not re.fullmatch(r"PLAN (research|design|operations|general) ([^\r\n\x00-\x1f]{1,120})",item.text):continue
        need(standing_grant(root,scope,clock())==grant,"STANDING_GRANT_CHANGED")
        args=dict(scope_pin=scope.pin,channel_id=scope.channel_id,message_id=item.message_id,source_sha=item.source_sha,role=item.role,text=item.text,draft=True)
        j=core.connector_admit(root,**args)
        need(type(j)is dict and set(j)=={"key","state","revision","artifact_sha","receipt_sha"} and type(j["key"])is str and KEY.fullmatch(j["key"]) and type(j["revision"])is int,"STANDING_CORE_RESULT_UNVERIFIED")
        if j["state"]!="DONE":
            result.append(dict(message_id=item.message_id,key=j["key"],state=j["state"],external=False));continue
        def check(effect_intent=None):
            need(standing_grant(root,scope,clock(),effect_intent=effect_intent)==grant,"STANDING_GRANT_CHANGED")
            transport.confirm_private()
            exact=transport.message(item.message_id)
            need(parse_incoming(scope,exact,clock())==item,"STANDING_SOURCE_CHANGED")
            read=core.connector_admit(root,**(args|{"draft":False}))
            r=core.approved_receipt(root,j["key"])
            need(read==j and r["key"]==j["key"] and r["revision"]==j["revision"] and r["artifact_sha"]==j["artifact_sha"] and r["receipt_sha"]==j["receipt_sha"] and r["producer"]!=r["reviewer"] and r["decision"]=="PASS" and all(type(j[k])is str and HASH.fullmatch(j[k]) for k in ("artifact_sha","receipt_sha")),"STANDING_AUDITED_RESULT_DRIFT")
            end=clock()
            need(standing_grant(root,scope,end,effect_intent=effect_intent)==grant and parse_incoming(scope,exact,end)==item and end<=clock()<grant[1],"STANDING_EXPIRED_BEFORE_POST")
        check()
        key="phone-result-"+digest([scope.channel_id,item.message_id])[:40]
        txt="Local independent review PASS. Request "+item.message_id+"; job "+j["key"]+"; revision "+str(j["revision"])+"; artifact SHA "+j["artifact_sha"]+"; review receipt SHA "+j["receipt_sha"]+". Artifact contents remain local."
        t=clock()
        p=prepare(root,scope,item.role,key,txt,t)
        # Existing manual route does not obtain or expose this internal approval.
        # Standing checks before send and at the effect boundary restrict this
        # to the independently audited, exact correlated result.
        with database(root,create=False) as db:
            rr=db.execute("SELECT issued,expires FROM outbox WHERE intent=?",(p["intent"],)).fetchone()
        out=send(root,scope,transport,p["intent"],txt,phrase(p["intent"],p["body_sha"],*rr),t,clock=clock,guard=check)
        result.append(dict(message_id=item.message_id,key=j["key"],state=out["state"],delivery_id=out.get("delivery_id"),external=out["external"]))
        if out["state"]=="HOLD_SEND_UNKNOWN":break
    return dict(state="HOLD_SEND_UNKNOWN" if any(x["external"]=="UNKNOWN" for x in result) else "STANDING_TICK",results=result,external="UNKNOWN" if any(x["external"]=="UNKNOWN" for x in result) else any(x["external"] is True for x in result))

def status(root):
    with database(root,create=False) as c:
        if c is None:return dict(state="NO_CONNECTOR_RECEIPTS",external=False)
        counts=dict(c.execute("SELECT state,COUNT(*) FROM outbox GROUP BY state"))
        items=[dict(intent=i,state=s,body_sha=p) for i,s,p in c.execute("SELECT intent,state,body_sha FROM outbox ORDER BY issued DESC LIMIT 25")]
        n=c.execute("SELECT COUNT(*) FROM inbox").fetchone()[0]
    return dict(state="HOLD_UNKNOWN" if counts.get("SENDING",0) or counts.get("UNKNOWN",0) else "LOCAL_RECEIPTS_ONLY",inbox_count=n,outbox_counts=counts,intents=items,external=False,automatic_retry=False)
def handler(args):
    try:
        root=root_path(args.workspace)
        if args.connector_action=="status":return status(root)
        scope=Scope.from_json(parse_json(read_local(root,args.config)))
        if args.connector_action=="validate":return scope.public()
        if args.connector_action=="standing-preview":return standing_preview(scope,int(time.time()),args.days)
        if args.connector_action=="standing-enable":
            need(sys.stdin.isatty() and sys.stdout.isatty(),"LOCAL_CONSOLE_APPROVAL_REQUIRED")
            return standing_enable(root,scope,args.issued,args.expires,args.approve,int(time.time()))
        if args.connector_action=="prepare":return prepare(root,scope,args.role,args.key,read_local(root,args.text_file,8000).decode("utf-8"),int(time.time()))
        need(getattr(args,'live',False) is True,'EXPLICIT_LIVE_REQUIRED')
        if args.connector_action=='send':need(sys.stdin.isatty() and sys.stdout.isatty(),'LOCAL_CONSOLE_APPROVAL_REQUIRED')
        transport=DiscordTransport.live(scope);now=int(time.time())
        if args.connector_action=="tick":return standing_tick(root,scope,transport,now,clock=lambda:int(time.time()))
        if args.connector_action=="ingest":return ingest(root,scope,transport,now,show_text=args.show_text)
        if args.connector_action=="send":
            # Re-read exact named local file and approval; no token printed.
            return send(root,scope,transport,args.intent,read_local(root,args.text_file,8000).decode("utf-8"),args.approve,now,clock=lambda:int(time.time()))
        raise ValueError("CONNECTOR_ACTION")
    except (OSError,UnicodeError,sqlite3.Error,KeyError,TypeError):raise ValueError("CONNECTOR_LOCAL_STATE_UNVERIFIED") from None
def register(subparsers):
    parser=subparsers.add_parser("connectors",help="optional disabled-by-default connectors; only bounded local PLAN intake")
    actions=parser.add_subparsers(dest="connector_action",required=True)
    for name in ("validate","ingest","prepare","send","status","standing-preview","standing-enable","tick"):
        a=actions.add_parser(name);a.set_defaults(extension_handler=handler)
        if name!="status":a.add_argument("--config",required=True,help="workspace-local connector JSON")
        if name in ("ingest","send","tick"):a.add_argument("--live",action="store_true",help="explicit official Discord access")
        if name=="ingest":a.add_argument("--show-text",action="store_true",help="show admitted owner text locally")
        if name=="prepare":a.add_argument("--role",required=True);a.add_argument("--key",required=True)
        if name in ("prepare","send"):a.add_argument("--text-file",required=True)
        if name=="send":a.add_argument("--intent",required=True);a.add_argument("--approve",required=True)
        if name=="standing-preview":a.add_argument("--days",type=int,default=7)
        if name=="standing-enable":a.add_argument("--issued",type=int,required=True);a.add_argument("--expires",type=int,required=True);a.add_argument("--approve",required=True)
