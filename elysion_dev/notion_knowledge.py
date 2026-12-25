"""Optional, owner-invoked Notion page text snapshot. No background fetch or model tool.

Official Markdown GET: https://developers.notion.com/reference/retrieve-page-markdown
"""
import hashlib,http.client,json,os,re,time,uuid
from pathlib import Path
from . import core,knowledge,lttf_context as lttf

HOST="api.notion.com"
API_VERSION="2026-12-01"
TOKEN_ENV="ELYSION_NOTION_READ_TOKEN"
MAX_RESPONSE=262144

def need(ok,msg):core.need(ok,msg)

def _id(value):
    need(type(value)is str and re.fullmatch(r"[0-9a-fA-F]{32}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",value),"Notion page ID required")
    return str(uuid.UUID(value))

def _official_get(path,token):
    # Fixed HTTPS origin; http.client does not follow redirects. No proxy/env
    # fallback, no arbitrary URL, no retries, no response/error body logging.
    conn=http.client.HTTPSConnection(HOST,443,timeout=10)
    try:
        conn.request("GET",path,headers={"Authorization":"Bearer "+token,"Notion-Version":API_VERSION,"Accept":"application/json"})
        response=conn.getresponse()
        if response.status!=200:return response.status,None,b""
        return response.status,response.getheader("Content-Type"),response.read(MAX_RESPONSE+1)
    except (OSError,http.client.HTTPException,ValueError):
        raise core.WorkError("Notion read unavailable") from None
    finally:conn.close()

_URL=re.compile(r"(?i)\b(?:https?://|notion://|s3://|mailto:)[^\s<>\"'\]\)]+")
class NotionPageAdapter:
    """Trusted explicit import adapter returning existing Vault record JSON."""
    def __init__(self,*,page_id,record_id,title,roles,version,previous_pin,valid_days,token,transport=None):
        self.page_id=_id(page_id);self.record_id=record_id;self.title=title;self.roles=roles
        self.version=version;self.previous_pin=previous_pin;self.valid_days=valid_days
        need(type(token)is str and 0<len(token)<=2048 and token.isascii() and all(33<=ord(c)<=126 for c in token),"Notion read token not configured")
        self._token=token;self._get=_official_get if transport is None else transport
    def read(self):
        path="/v1/pages/"+self.page_id+"/markdown?include_transcript=false&markdown_version=v2"
        try:status,media,raw=self._get(path,self._token)
        except Exception:raise core.WorkError("Notion read unavailable") from None
        need(status==200 and type(media)is str and media.split(";",1)[0].strip().lower()=="application/json" and type(raw)is bytes and 0<len(raw)<=MAX_RESPONSE,"Notion read not verified")
        try:r=knowledge._load(raw)
        except (ValueError,UnicodeError):raise core.WorkError("Notion response invalid") from None
        need(type(r)is dict and r.get("object")=="page_markdown" and _id(r.get("id"))==self.page_id and r.get("truncated") is False and r.get("unknown_block_ids")==[] and type(r.get("markdown"))is str,"Notion page incomplete or mismatched; no further fetch")
        text=r["markdown"]
        # Never copy the authorization secret even if an upstream body reflects it.
        need(self._token not in text and "\x00" not in text,"Notion page text refused")
        text=_URL.sub("[link omitted]",text)
        need(bool(text.strip()) and len(text.encode("utf-8"))<=32768,"Notion text snapshot exceeds local record bound")
        now=int(time.time());end=now+self.valid_days*86400
        data=dict(id=self.record_id,version=self.version,previous_pin=self.previous_pin,title=self.title,body=text,
                  source_ref="notion-page:"+self.page_id+":markdown-v2-link-omitted:response-sha256:"+hashlib.sha256(raw).hexdigest(),
                  roles=self.roles,layer="source",state="active",certainty="explicit",valid_from=now,valid_to=end,review_due=end)
        return json.dumps(data,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()

def import_page(workspace,*,page_id,key,title,roles,valid_days=365,previous_pin=None,token,transport=None):
    page_id=_id(page_id)
    need(type(key)is str and knowledge.ID_RE.fullmatch(key) and not key.startswith("skill-") and type(title)is str and 0<len(title.encode())<=512 and "\x00" not in title,"invalid Notion local record")
    need(type(valid_days)is int and 1<=valid_days<=3650,"invalid snapshot validity")
    scope=lttf._roles(workspace,roles);old=None;pins={}
    if (Path(workspace)/"company-brain"/"vault").exists():
        docs,pins,_,_=knowledge.KnowledgeVault(workspace)._scan();old=docs.get(key)
    if old is not None:
        need(old["source_ref"].startswith("external-snapshot:notion-page:"+page_id+":") and old["layer"]=="source","Notion snapshot record belongs to another source")
        if previous_pin is None:previous_pin=pins[key]
        need(previous_pin==pins[key],"Notion snapshot record version changed")
    else:need(previous_pin is None,"Notion snapshot previous pin unavailable")
    adapter=NotionPageAdapter(page_id=page_id,record_id=key,title=title,roles=scope,version=1 if old is None else old["version"]+1,
                              previous_pin=previous_pin,valid_days=valid_days,token=token,transport=transport)
    return lttf.ingest_external(workspace,adapter,None,scope)

def _cli(a):
    # Token only read when owner explicitly invokes this import command.
    return import_page(a.workspace,page_id=a.page_id,key=a.key,title=a.title,roles=a.roles.split(","),
                       valid_days=a.valid_days,previous_pin=a.previous_pin,token=os.environ.get(TOKEN_ENV))

def register(subparsers):
    p=subparsers.add_parser("notion-page",help="explicit read-only snapshot of one shared Notion page")
    p.add_argument("--page-id",required=True);p.add_argument("--key",required=True);p.add_argument("--title",required=True)
    p.add_argument("--roles",required=True);p.add_argument("--valid-days",type=int,default=365);p.add_argument("--previous-pin")
    p.set_defaults(extension_handler=_cli)
