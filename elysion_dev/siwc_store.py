"""Protected local POSIX SIWC record store; credentials never enter workspaces.

Windows-native and managed/cloud storage are not supported. Runtime caller must
affirm a user-controlled local filesystem (e.g. local WSL Linux home).
This is OS-owner isolation, not protection against another process of that user.
"""
from __future__ import annotations
import hashlib
import hmac
import os
import re
import stat
import time
import uuid
from pathlib import Path
from contextlib import contextmanager
from .siwc_auth import AuthHold,need,canonical,decode,binding,valid_client,SCOPES,ISSUER,RESOURCE,session_from_response,MAX_DATA,BINDING,_verified_record,safe_string,jwt_claims,scopes

def _stat(path, *, directory=False, private=False, ancestor=False):
    s=path.lstat()
    need(not stat.S_ISLNK(s.st_mode) and (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode)),"STORE_PATH_REFUSED")
    if private:
        need(s.st_uid==os.getuid() and stat.S_IMODE(s.st_mode)==(0o700 if directory else 0o600),"STORE_PERMISSIONS")
    if ancestor:need(s.st_uid in (0,os.getuid()) and (not s.st_mode&0o022 or s.st_uid==0 and s.st_mode&stat.S_ISVTX),"STORE_ANCESTOR_REFUSED")
    if not directory:need(s.st_nlink==1,"STORE_LINK_REFUSED")
    return s

class Store:
    def __init__(self,root,workspace,*,local_owner_controlled=False,mount_check=None):
        need(os.name=="posix" and local_owner_controlled is True,"STORE_PLATFORM_OR_CONTROL_UNVERIFIED")
        self.root=Path(root);self.workspace=Path(workspace);self._mount_check=mount_check
        need(self.root.is_absolute() and self.workspace.is_absolute() and self.root.resolve(strict=False)==self.root and self.workspace.resolve(strict=True)==self.workspace,"STORE_PATH_REFUSED")
        need(self.root!=self.workspace and self.workspace not in self.root.parents and self.root not in self.workspace.parents,"STORE_WORKSPACE_REFUSED")
        for p in self.root.parents:
            _stat(p,directory=True,ancestor=True)
        # Existing local directory is mandatory; credential store never chooses a cloud path.
        _stat(self.root,directory=True,private=True)
        self.lockfile=self.root/"session.lock"
    def _check(self):
        if self._mount_check is not None:self._mount_check()
        _stat(self.root,directory=True,private=True)
        for p in self.root.parents:_stat(p,directory=True,ancestor=True)
    @contextmanager
    def locked(self):
        import fcntl
        self._check()
        fd=os.open(self.lockfile,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try:
            s=os.fstat(fd);need(stat.S_ISREG(s.st_mode) and s.st_uid==os.getuid() and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1,"STORE_LOCK_REFUSED")
            until=time.monotonic()+5
            while True:
                try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);break
                except BlockingIOError:
                    need(time.monotonic()<until,"STORE_LOCK_TIMEOUT");time.sleep(.05)
            try:yield
            finally:fcntl.flock(fd,fcntl.LOCK_UN)
        finally:os.close(fd)
    def _read(self,name):
        self._check();p=self.root/name
        try:fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
        except FileNotFoundError:return None
        try:
            s=os.fstat(fd);need(stat.S_ISREG(s.st_mode) and s.st_uid==os.getuid() and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1 and 0<s.st_size<=MAX_DATA,"STORE_RECORD_REFUSED")
            with os.fdopen(fd,"rb",closefd=False) as f:return decode(f.read(MAX_DATA+1))
        finally:os.close(fd)
    def _write(self,name,record):
        self._check();path=self.root/name
        try:_stat(path,private=True)
        except FileNotFoundError:pass
        data=canonical(record);need(len(data)<=MAX_DATA,"STORE_RECORD_BOUND")
        tmp=self.root/(".atomic-"+uuid.uuid4().hex)
        fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        try:
            with os.fdopen(fd,"wb") as f:
                f.write(data);f.flush();os.fsync(f.fileno())
            os.replace(tmp,path)
            d=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
            try:os.fsync(d)
            finally:os.close(d)
            _stat(path,private=True)
        finally:
            try:tmp.unlink()
            except FileNotFoundError:pass
    def host_id(self):
        with self.locked():
            s=self._read("host.json")
            if s is None:
                s={"host_id":"urn:uuid:"+str(uuid.uuid4())};self._write("host.json",s)
            need(set(s)=={"host_id"} and type(s["host_id"]) is str and s["host_id"].startswith("urn:uuid:"),"HOST_ID_REFUSED")
            return s["host_id"]
    def _name(self,account):
        need(type(account) is str and bool(BINDING.fullmatch(account)),"IDENTITY_REFUSED");return account+".json"
    def _validate(self,r,account):
        need(type(r) is dict and r.get("issuer")==ISSUER and r.get("account_binding")==account and binding(r.get("client_id"),r.get("subject"))==account,"STORE_IDENTITY_REFUSED")
        common={"issuer","client_id","subject","host_id","account_binding","state","generation"}
        need(type(r.get("generation")) is int and 1<=r["generation"]<=2**31-1,"STORE_GENERATION_REFUSED")
        need(r.get("state") in ("ACTIVE","REFRESH_UNKNOWN","REVOKE_UNKNOWN","SIGNED_OUT","SESSION_INVALID"),"STORE_STATE_REFUSED")
        h=self._read("host.json")
        need(type(h) is dict and set(h)=={"host_id"} and r.get("host_id")==h["host_id"],"STORE_HOST_REFUSED")
        if r["state"]=="ACTIVE":
            need(set(r)==common|{"id_token","access_token","refresh_token","scopes","expires_at","earliest_refresh_at","saved_at"},"STORE_SCHEMA_REFUSED")
            need(all(safe_string(r.get(k),65536) for k in ("id_token","access_token","refresh_token")),"STORE_SCHEMA_REFUSED")
            need(type(r["scopes"]) is list and r["scopes"]==sorted(SCOPES),"STORE_SCOPE_REFUSED")
            need(type(r["saved_at"]) is int and 0<r["saved_at"]<=int(time.time())+5 and type(r["expires_at"]) is int and 0<r["expires_at"]<=r["saved_at"]+3600,"STORE_EXPIRY_REFUSED")
            need(r["earliest_refresh_at"] is None or type(r["earliest_refresh_at"]) is int and 0<=r["earliest_refresh_at"]<=r["expires_at"],"STORE_EXPIRY_REFUSED")
        else:need(set(r)==common,"STORE_SCHEMA_REFUSED")
        return r
    def _identity(self,account):
        with self.locked():
            r=self._validate(self._read(self._name(account)),account)
            return {k:r[k] for k in ("state","client_id","subject","host_id","account_binding")}
    def status(self,account):
        return self._identity(account)["state"]
    def commit_login(self,proof,*,expected_account=None):
        r=_verified_record(proof)
        account=r.get("account_binding");name=self._name(account)
        need(r["state"]=="ACTIVE" and (expected_account is None or expected_account==account),"LOGIN_BINDING_REFUSED")
        with self.locked():
            self._validate(r,account)
            existing=self._read(name)
            if existing is not None:
                self._validate(existing,account)
                need(expected_account==account and r["host_id"]==existing["host_id"],"LOGIN_BINDING_REFUSED")
                r["generation"]=existing["generation"]+1
                self._validate(r,account)
            self._write(name,r)
        return account
    def _clear(self,r,state):
        return {k:r[k] for k in ("issuer","client_id","subject","host_id","account_binding","generation")}|{"state":state}
    def _session_record(self,account,*,http=None):
        """Explicit foreground refresh only if provided authenticated transport.
        Unknown refresh state persists before any effect; no automatic replay.
        """
        name=self._name(account)
        with self.locked():
            r=self._validate(self._read(name),account);need(r["state"]=="ACTIVE","SESSION_HELD")
            need(SCOPES<=set(r.get("scopes",[])),"SCOPE_REFUSED")
            if type(r.get("expires_at")) is int and r["expires_at"]>int(time.time())+60:return r
            need(http is not None,"REFRESH_REQUIRED")
            need(r.get("earliest_refresh_at") is None or int(time.time())>=r["earliest_refresh_at"],"REFRESH_TOO_EARLY")
            keys=http.keys() # Safe read-only before token effect.
            self._write(name,self._clear(r,"REFRESH_UNKNOWN"))
            try:
                result=http.exchange(dict(grant_type="refresh_token",client_id=r["client_id"],refresh_token=r["refresh_token"],resource=RESOURCE))
                new=_verified_record(session_from_response(result,keys,r["client_id"],r["host_id"],prior=r))
                self._validate(new,account)
            except AuthHold as e:
                if str(e)=="TERMINAL_SESSION_INVALID":self._write(name,self._clear(r,"SESSION_INVALID"))
                raise
            self._write(name,new);return new
    def revoke(self,account,http):
        name=self._name(account)
        with self.locked():
            r=self._validate(self._read(name),account)
            need(r["state"]=="ACTIVE","SESSION_HELD")
            # Persist local denial and clear local tokens before attempting remote revoke.
            self._write(name,self._clear(r,"REVOKE_UNKNOWN"))
            try:http.revoke(r["client_id"],r["refresh_token"])
            except Exception:raise AuthHold("LOCAL_SIGNOUT_REMOTE_REVOCATION_UNCONFIRMED") from None
            self._write(name,self._clear(r,"SIGNED_OUT"))
            return "SIGNED_OUT"
    def reserve_admission(self,record):
        """Persist the exact local foreground attestation once; no external proof implied."""
        keys={"account_binding","model","prompt_sha","workspace_key_sha","runtime_sha","issued_at","expires_at",
              "owner_attested","included_only","credit_use_off","auto_purchase_off","app_weekly_cap_percent","reserve_percent","reserve_verified","generation"}
        need(type(record) is dict and set(record)==keys,"ADMISSION_SHAPE")
        need(all(type(record.get(k)) is str and BINDING.fullmatch(record[k]) for k in ("account_binding","prompt_sha","workspace_key_sha","runtime_sha")),"ADMISSION_SHAPE")
        need(type(record["model"]) is str and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:-]{0,127}",record["model"])),"ADMISSION_SHAPE")
        need(all(record[k] is True for k in ("owner_attested","included_only","credit_use_off","auto_purchase_off","reserve_verified")),"ADMISSION_REFUSED")
        now=int(time.time());i,e=record["issued_at"],record["expires_at"]
        need(type(i) is int and type(e) is int and i<=now<e<=i+120 and type(record["app_weekly_cap_percent"]) is int and 0<record["app_weekly_cap_percent"]<=90 and type(record["reserve_percent"]) is int and 10<=record["reserve_percent"]<=100,"ADMISSION_REFUSED")
        name="admission-"+record["workspace_key_sha"]+".json"
        with self.locked():
            r=self._validate(self._read(self._name(record["account_binding"])),record["account_binding"])
            need(r["state"]=="ACTIVE" and r["expires_at"]>e and type(record["generation"]) is int and r["generation"]==record["generation"],"ADMISSION_SESSION_REFUSED")
            need(self._read(name) is None,"ADMISSION_ALREADY_CONSUMED")
            self._write(name,record|{"state":"CONSUMED_BEFORE_CORE_CLAIM","evidence":"OWNER_ATTESTATION_NOT_REMOTE_METER"})
    def refresh(self,account,http):
        self._session_record(account,http=http);return "SESSION_CURRENT"
    def get_session_view(self,account,*,http,renew_if_needed=False):
        from .siwc_responses import SessionView
        # Only an explicitly authorized foreground caller can renew. The default
        # remains read/validate only; no polling, reauthorization or retry loop.
        need(type(renew_if_needed) is bool,"RENEWAL_SCOPE_REFUSED")
        r=self._session_record(account,http=http if renew_if_needed else None)
        # A short replacement cannot silently trigger another refresh or model.
        need(r["expires_at"]>int(time.time())+60,"REFRESH_REQUIRED")
        ac=jwt_claims(r["access_token"],http.keys(),RESOURCE,["iss","aud","sub","exp","iat","nbf","client_id","scope","jti"])
        need(ac["sub"]==r["subject"] and ac["client_id"]==r["client_id"] and scopes(ac["scope"])==r["scopes"] and r["expires_at"]<=ac["exp"],"STORED_ACCESS_DRIFT")
        return SessionView(access_token=r["access_token"],account_binding=r["account_binding"],expires_at=r["expires_at"],direct_scope_granted=True,generation=r["generation"])


    @contextmanager
    def sending_session(self,session,record):
        """Serialize signout/refresh against exact ACTIVE credential generation and POST.
        The caller must atomically acquire the core send admission while this is held.
        """
        name="admission-"+record["workspace_key_sha"]+".json"
        with self.locked():
            r=self._validate(self._read(self._name(session.account_binding)),session.account_binding)
            need(r["state"]=="ACTIVE" and r["generation"]==session.generation and r["expires_at"]==session.expires_at and r["expires_at"]>int(time.time())+10 and hmac.compare_digest(r["access_token"],session.access_token),"SESSION_GENERATION_DRIFT")
            expected=record|{"state":"CONSUMED_BEFORE_CORE_CLAIM","evidence":"OWNER_ATTESTATION_NOT_REMOTE_METER"}
            need(self._read(name)==expected and int(time.time())<record["expires_at"],"ADMISSION_DRIFT")
            yield
