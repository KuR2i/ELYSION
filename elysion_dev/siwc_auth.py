"""Official local OSS SIWC OAuth; optional, OFF until explicit owner action.

This module never initiates work, opens a browser or reads credentials on import.
Auth is separate from inference, and no existing provider token is accepted.
The current protected-file implementation supports owner-controlled local POSIX
filesystems only, including a local WSL Linux home; Windows native is refused.
"""
from __future__ import annotations
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import stat
import signal
import threading
from contextlib import contextmanager
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

ISSUER="https://auth.openai.com"
RESOURCE="https://api.openai.com/v1"
AUTH=ISSUER+"/api/accounts/authorize"
TOKEN=ISSUER+"/api/accounts/oauth/token"
JWKS=ISSUER+"/.well-known/jwks.json"
DISCOVERY=ISSUER+"/.well-known/openid-configuration"
REVOKE=ISSUER+"/api/accounts/oauth/revoke"
SCOPES=frozenset(("openid","profile","email","offline_access","resource.invoke","chatgpt.tokens.use.direct"))
CLIENT=re.compile(r"oaiapp_[A-Za-z0-9_-]{1,200}\Z")
BINDING=re.compile(r"[0-9a-f]{64}\Z")
MAX_DATA=256*1024
class AuthHold(ValueError):
    def __init__(self,code="AUTH_HOLD"):
        super().__init__(code)

def need(x,code="AUTH_HOLD"):
    if not x:raise AuthHold(code)

def unique(pairs):
    d={}
    for k,v in pairs:need(k not in d,"DUPLICATE_FIELD");d[k]=v
    return d

def decode(data):
    need(type(data) is bytes and 0<len(data)<=MAX_DATA,"DATA_BOUND")
    try:return json.loads(data,object_pairs_hook=unique,parse_constant=lambda _: (_ for _ in ()).throw(AuthHold()))
    except Exception:raise AuthHold("JSON_REFUSED") from None

@contextmanager
def absolute_deadline(seconds):
    """Foreground POSIX main-thread wall deadline, including blocking socket reads.
    Do not override another task's signal timer. No live Windows path.
    """
    need(os.name=="posix" and threading.current_thread() is threading.main_thread()
         and hasattr(signal,"setitimer"),"ABSOLUTE_DEADLINE_UNAVAILABLE")
    need(signal.getitimer(signal.ITIMER_REAL)==(0.0,0.0),"ABSOLUTE_DEADLINE_BUSY")
    need(hasattr(signal,"pthread_sigmask") and signal.SIGALRM not in signal.pthread_sigmask(signal.SIG_BLOCK,[]),"ABSOLUTE_DEADLINE_BLOCKED")
    previous=signal.getsignal(signal.SIGALRM)
    def timeout(*_):raise AuthHold("ABSOLUTE_DEADLINE_EXPIRED")
    signal.signal(signal.SIGALRM,timeout)
    signal.setitimer(signal.ITIMER_REAL,max(.001,seconds))
    try:yield
    finally:
        signal.setitimer(signal.ITIMER_REAL,0)
        signal.signal(signal.SIGALRM,previous)

def canonical(x):return json.dumps(x,sort_keys=True,separators=(",",":"),ensure_ascii=True).encode()
def valid_client(x):return type(x) is str and bool(CLIENT.fullmatch(x))
def safe_string(x,limit=8192):return type(x) is str and 0<len(x)<=limit and not any(ord(c)<32 or ord(c)==127 for c in x)
def scopes(x):
    need(type(x) is str and 0<len(x)<=2048,"SCOPE_REFUSED")
    result=frozenset(x.split());need(SCOPES==result,"SCOPE_REFUSED");return sorted(result)
def binding(client,sub):
    need(valid_client(client) and safe_string(sub,512),"IDENTITY_REFUSED")
    return hashlib.sha256(canonical([ISSUER,client,sub])).hexdigest()

@dataclass
class Attempt:
    host_id:str
    port:int
    existing_client:str|None=None
    existing_subject:str|None=field(default=None,repr=False)
    state:str=field(default_factory=lambda:secrets.token_urlsafe(32),repr=False)
    nonce:str=field(default_factory=lambda:secrets.token_urlsafe(32),repr=False)
    verifier:str=field(default_factory=lambda:secrets.token_urlsafe(48),repr=False)
    deadline:float=field(default_factory=lambda:time.monotonic()+180,repr=False)
    consumed:bool=False
    exchange_started:bool=False
    form_sha:str|None=field(default=None,repr=False)
    @property
    def redirect(self):
        need(type(self.port) is int and 1024<=self.port<=65535,"CALLBACK_PORT_REFUSED")
        return f"http://127.0.0.1:{self.port}/auth/callback"
    def url(self):
        need(type(self.host_id) is str and self.host_id.startswith("urn:uuid:") and str(uuid.UUID(self.host_id[9:]))==self.host_id[9:],"HOST_ID_REFUSED")
        need(self.existing_client is None or valid_client(self.existing_client),"CLIENT_REFUSED")
        p=dict(client_id=self.existing_client or "dynamic_agent_client",ext_agent_host_id=self.host_id,
               response_type="code",redirect_uri=self.redirect,scope=" ".join(sorted(SCOPES)),resource=RESOURCE,
               state=self.state,nonce=self.nonce,code_challenge_method="S256",
               code_challenge=base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).decode().rstrip("="))
        if self.existing_client is None:p["agent_name_hint"]="ELYSION"
        return AUTH+"?"+urlencode(p)
    def consume(self,target,host):
        # Called once by single-threaded loopback listener. Invalid callbacks burn attempt.
        need(not self.consumed and time.monotonic()<self.deadline,"CALLBACK_STALE")
        self.consumed=True
        need(host==f"127.0.0.1:{self.port}" and type(target) is str and len(target)<=16384,"CALLBACK_ORIGIN_REFUSED")
        u=urlsplit(target)
        need(not u.scheme and not u.netloc and not u.fragment and u.path=="/auth/callback","CALLBACK_PATH_REFUSED")
        p=unique(parse_qsl(u.query,keep_blank_values=True,strict_parsing=True,max_num_fields=12))
        need(safe_string(p.get("state")) and hmac.compare_digest(p["state"],self.state),"STATE_MISMATCH")
        need(p.get("iss",ISSUER)==ISSUER,"ISSUER_MISMATCH")
        need("error" not in p,"AUTHORIZATION_DECLINED")
        need(set(p)<={"state","code","client_id","scope","iss"} and safe_string(p.get("code")),"CALLBACK_SHAPE")
        client=p.get("client_id",self.existing_client)
        need(valid_client(client) and self.existing_client in (None,client),"CLIENT_REFUSED")
        form=dict(grant_type="authorization_code",client_id=client,code=p["code"],code_verifier=self.verifier,
                    redirect_uri=self.redirect,resource=RESOURCE)
        self.form_sha=hashlib.sha256(canonical(form)).hexdigest();return form

class LocalCallback:
    """Single-request loopback listener, no URL/request logging, bounded deadline."""
    def __init__(self,host_id,existing_client=None,existing_subject=None):
        parent=self
        class Handler(BaseHTTPRequestHandler):
            def setup(self):
                super().setup();self.connection.settimeout(2)
            def log_message(self,*_):pass
            def log_error(self,*_):pass
            def do_GET(self):
                try:
                    need(self.client_address[0]=="127.0.0.1","CALLBACK_ORIGIN_REFUSED")
                    hosts=self.headers.get_all("Host",failobj=[])
                    need(len(hosts)==1,"CALLBACK_ORIGIN_REFUSED")
                    parent.form=parent.attempt.consume(self.path,hosts[0]);status=200
                except Exception:parent.error=True;status=400
                self.send_response(status);self.send_header("Content-Type","text/plain; charset=utf-8")
                self.send_header("Cache-Control","no-store");self.send_header("Referrer-Policy","no-referrer")
                self.send_header("Content-Security-Policy","default-src 'none'");self.end_headers()
                try:self.wfile.write(b"ELYSION authorization callback received. Return to your local terminal.")
                except OSError:pass
            def do_POST(self):parent.error=True;self.send_error(405)
        class QuietServer(HTTPServer):
            def handle_error(self,*_):parent.error=True
        self.server=QuietServer(("127.0.0.1",0),Handler);self.server.timeout=.5
        self.attempt=Attempt(host_id,self.server.server_port,existing_client,existing_subject)
        self.form=None;self.error=False;self.closed=False
    def wait(self):
        try:
            with absolute_deadline(max(0,self.attempt.deadline-time.monotonic())):
                while self.form is None and not self.error and time.monotonic()<self.attempt.deadline:
                    self.server.handle_request()
                need(self.form is not None and not self.error and time.monotonic()<self.attempt.deadline,"CALLBACK_UNVERIFIED")
                return self.form
        finally:self.close()
    def close(self):
        if not self.closed:self.server.server_close();self.closed=True
    def __enter__(self):return self
    def __exit__(self,*_):self.close()

class AuthHTTP:
    """Fixed official TLS destinations only; no ambient proxy/auth, retries or redirects."""
    def __init__(self,*,local_owner_authorized=False,transport=None):
        import httpx
        need(type(transport) is httpx.MockTransport or transport is None and local_owner_authorized is True,"AUTH_DISABLED")
        self._transport=transport
    def _call(self,method,url,form=None):
        import httpx
        need((method,url) in {("GET",DISCOVERY),("GET",JWKS),("POST",TOKEN),("POST",REVOKE)},"ENDPOINT_REFUSED")
        deadline=time.monotonic()+20
        try:
            with absolute_deadline(20), httpx.Client(transport=self._transport,trust_env=False,follow_redirects=False,timeout=5) as c:
                with c.stream(method,url,data=form,headers={"Accept":"application/json","Accept-Encoding":"identity"}) as r:
                    raw=bytearray()
                    need(r.headers.get("content-encoding","identity")=="identity","AUTH_ENCODING_REFUSED")
                    for chunk in r.iter_raw():
                        need(time.monotonic()<deadline and len(raw)+len(chunk)<=MAX_DATA,"AUTH_RESPONSE_BOUND")
                        raw.extend(chunk)
                    need(time.monotonic()<deadline,"AUTH_TIMEOUT")
                    if r.status_code!=200:
                        # Deliberately do not retain raw provider body or credentials.
                        code=None
                        try:code=decode(bytes(raw)).get("error")
                        except Exception:pass
                        if code in ("invalid_grant","invalid_refresh_token","token_expired","refresh_token_expired","refresh_token_invalidated","refresh_token_reused"):
                            raise AuthHold("TERMINAL_SESSION_INVALID")
                        raise AuthHold("AUTH_HTTP_REFUSED")
                    return bytes(raw)
        except AuthHold:raise
        except Exception:raise AuthHold("AUTH_TRANSPORT_UNKNOWN") from None
    def metadata(self):
        d=decode(self._call("GET",DISCOVERY))
        need(d.get("issuer")==ISSUER and d.get("authorization_endpoint")==AUTH and d.get("token_endpoint")==TOKEN and d.get("jwks_uri")==JWKS and d.get("revocation_endpoint")==REVOKE,"DISCOVERY_REFUSED")
        need("RS256" in d.get("id_token_signing_alg_values_supported",[]) and "S256" in d.get("code_challenge_methods_supported",[]),"DISCOVERY_REFUSED")
        return d
    def keys(self):
        self.metadata();return decode(self._call("GET",JWKS))
    def exchange(self,form):
        need(type(form) is dict and valid_client(form.get("client_id")) and form.get("resource")==RESOURCE,"GRANT_SHAPE_REFUSED")
        if form.get("grant_type")=="authorization_code":
            need(set(form)=={"grant_type","client_id","code","code_verifier","redirect_uri","resource"} and safe_string(form.get("code"))
                 and type(form.get("code_verifier")) is str and bool(re.fullmatch(r"[A-Za-z0-9._~-]{43,128}",form["code_verifier"])),"GRANT_SHAPE_REFUSED")
            u=urlsplit(form["redirect_uri"]);need(u.scheme=="http" and u.hostname=="127.0.0.1" and u.port is not None and 1024<=u.port<=65535 and u.netloc==f"127.0.0.1:{u.port}" and u.path=="/auth/callback" and not u.query and not u.fragment,"GRANT_SHAPE_REFUSED")
        elif form.get("grant_type")=="refresh_token":
            need(set(form)=={"grant_type","client_id","refresh_token","resource"} and safe_string(form.get("refresh_token"),65536),"GRANT_SHAPE_REFUSED")
        else:raise AuthHold("GRANT_SHAPE_REFUSED")
        return decode(self._call("POST",TOKEN,form))
    def revoke(self,client,refresh):
        need(valid_client(client) and safe_string(refresh,65536),"REVOKE_SHAPE_REFUSED")
        self.metadata();need(self._call("POST",REVOKE,dict(client_id=client,token=refresh,token_type_hint="refresh_token"))==b"","REVOKE_UNVERIFIED")

def jwt_claims(token,keys,audience,required):
    import jwt
    try:
        need(safe_string(token,65536) and type(keys) is dict and type(keys.get("keys")) is list and 0<len(keys["keys"])<=100,"JWT_SHAPE")
        head=jwt.get_unverified_header(token)
        need(head.get("alg")=="RS256" and safe_string(head.get("kid"),512) and not set(head)&{"jku","jwk","x5u","crit"},"JWT_HEADER")
        matches=[k for k in keys["keys"] if type(k) is dict and k.get("kid")==head["kid"]]
        need(len(matches)==1 and matches[0].get("kty")=="RSA" and matches[0].get("use","sig")=="sig" and matches[0].get("alg","RS256")=="RS256","JWKS_REFUSED")
        key=jwt.PyJWK.from_dict(matches[0],algorithm="RS256").key
        need(getattr(key,"key_size",0)>=2048,"JWKS_REFUSED")
        d=jwt.decode(token,key,algorithms=["RS256"],issuer=ISSUER,audience=audience,options={"require":required})
        need(safe_string(d.get("sub"),512) and type(d.get("exp")) is int,"JWT_CLAIMS")
        aud=d.get("aud")
        need(d.get("iss")==ISSUER and (aud==audience or type(aud) is list and bool(aud) and all(safe_string(x,512) for x in aud) and audience in aud),"JWT_AUDIENCE")
        if audience==RESOURCE:need(aud==RESOURCE,"JWT_ACCESS_AUDIENCE")
        if "azp" in d or type(aud) is list and len(aud)>1:
            need(d.get("azp")== (d.get("client_id") if audience==RESOURCE else audience),"JWT_AUDIENCE")
        for field in ("iat","nbf","exp"):
            if field in d:need(type(d[field]) is int and 0<d[field]<=d["exp"],"JWT_TIME")
        if audience==RESOURCE:need(safe_string(d.get("jti"),512),"JWT_JTI")
        return d
    except Exception:raise AuthHold("JWT_VALIDATION_REFUSED") from None

_SESSION_PROOF=object()
class _VerifiedSession:
    __slots__=("_record",)
    def __init__(self,proof,record):
        need(proof is _SESSION_PROOF,"UNVALIDATED_SESSION")
        self._record=record
    def __repr__(self):return "<validated SIWC session: redacted>"
    def _for_store(self,proof):
        need(proof is _SESSION_PROOF,"UNVALIDATED_SESSION");return dict(self._record)

def _verified_record(proof):
    need(type(proof) is _VerifiedSession,"UNVALIDATED_SESSION")
    return proof._for_store(_SESSION_PROOF)

def _at_hash(claims,access):
    if "at_hash" in claims:
        actual=base64.urlsafe_b64encode(hashlib.sha256(access.encode("ascii")).digest()[:16]).decode().rstrip("=")
        need(safe_string(claims["at_hash"],256) and hmac.compare_digest(actual,claims["at_hash"]),"ACCESS_HASH_MISMATCH")

def session_from_response(result,keys,client,host_id,*,nonce=None,prior=None):
    need(type(result) is dict and valid_client(client),"TOKEN_SHAPE")
    granted=scopes(result.get("scope"));need(result.get("token_type")=="Bearer","TOKEN_TYPE_REFUSED")
    expires=result.get("expires_in");need(type(expires) is int and 0<expires<=3600,"TOKEN_EXPIRY")
    access=result.get("access_token");refresh=result.get("refresh_token")
    need(safe_string(access,65536) and safe_string(refresh,65536),"TOKEN_SHAPE")
    # Official access-token claims document; encrypted auth metadata remains opaque.
    ac=jwt_claims(access,keys,RESOURCE,["iss","aud","sub","exp","iat","nbf","client_id","scope","jti"])
    need(ac.get("client_id")==client and set(granted)<=set(scopes(ac.get("scope"))),"ACCESS_BINDING")
    deadline=min(int(time.time())+expires,ac["exp"])
    need(deadline>int(time.time())+15,"TOKEN_EXPIRY")
    earliest=result.get("earliest_refresh_at")
    need(earliest is None or type(earliest) is int and 0<=earliest<=deadline,"REFRESH_TIME_REFUSED")
    identity=result.get("id_token")
    if nonce is not None:
        idc=jwt_claims(identity,keys,client,["iss","aud","sub","exp","nonce"])
        need(safe_string(idc.get("nonce")) and hmac.compare_digest(idc["nonce"],nonce),"NONCE_MISMATCH")
        need(idc["sub"]==ac["sub"],"IDENTITY_REFUSED");_at_hash(idc,access)
    else:
        need(prior is not None,"REFRESH_BINDING")
        if identity:
            idc=jwt_claims(identity,keys,client,["iss","aud","sub","exp"])
            need(idc["sub"]==ac["sub"],"IDENTITY_REFUSED");_at_hash(idc,access)
        else:identity=prior["id_token"]
    if prior is not None:
        need(prior["client_id"]==client and prior["subject"]==ac["sub"] and prior["host_id"]==host_id and refresh!=prior.get("refresh_token"),"REFRESH_BINDING")
    return _VerifiedSession(_SESSION_PROOF,dict(state="ACTIVE",issuer=ISSUER,client_id=client,subject=ac["sub"],host_id=host_id,
                account_binding=binding(client,ac["sub"]),id_token=identity,access_token=access,refresh_token=refresh,
                scopes=granted,expires_at=deadline,earliest_refresh_at=earliest,saved_at=int(time.time()),generation=1 if prior is None else prior["generation"]+1))


def complete_login(attempt,form,http,store,*,expected_account=None):
    """One explicitly initiated exchange; return only the validated local binding."""
    need(type(attempt) is Attempt and attempt.consumed and not attempt.exchange_started and time.monotonic()<attempt.deadline,"EXCHANGE_REFUSED")
    need(attempt.form_sha==hashlib.sha256(canonical(form)).hexdigest(),"EXCHANGE_BINDING_REFUSED")
    need(store.host_id()==attempt.host_id,"HOST_ID_REFUSED")
    attempt.exchange_started=True
    keys=http.keys()
    need(time.monotonic()<attempt.deadline,"EXCHANGE_DEADLINE")
    result=http.exchange(form)
    proof=session_from_response(result,keys,form["client_id"],attempt.host_id,nonce=attempt.nonce)
    r=_verified_record(proof)
    need(attempt.existing_subject in (None,r["subject"]),"IDENTITY_REFUSED")
    return store.commit_login(proof,expected_account=expected_account)
