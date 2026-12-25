"""Independent regression review A/B cases, synthetic provider + temporary SQLite only."""
import sys,tempfile,json,hashlib
from pathlib import Path
from types import SimpleNamespace
root=Path(sys.argv[1]).resolve();sys.path.insert(0,str(root))
from elysion_dev import core
assert Path(core.__file__).resolve()==root/'elysion_dev'/'core.py'
keys=('turn_sent','isolation_confirmed','same_account','included_plus','thread_started','turn_started','turn_completed','process_closed','remote_control_disabled','model_catalog_matched')
def protocol():return dict.fromkeys(keys,True)
def run(case,provider='codex',plain=False,mutate=None):
 with tempfile.TemporaryDirectory(prefix='elysion-regression-ab-') as td:
  w=Path(td).resolve();core.init(w);core.mode(w,'RUNNING');j=core.plan(w,'fixture','Synthetic receipt only');calls=[]
  class Fake:
   def run(self,prompt,*,cwd,request_id):
    calls.append(request_id);core.mode(w,'STOPPED');text='Synthetic output'
    r=dict(request_id=request_id,prompt_sha=core.digest(prompt),output_sha=core.digest(text))
    if not plain:
     r.update(kind='ELYSION_PROVIDER_TEXT_RECEIPT_V1',provider=provider,state='VERIFIED_OUTPUT',reason='STRUCTURED_TEXT_TURN_COMPLETED' if provider=='codex' else 'APP_SERVER_TEXT_TURN_COMPLETED',launched=True,elapsed_ms=30,exit_code=0,stream_sha='1'*64)
     if provider=='codex_app_server':r['protocol_diagnostic']=protocol()
    return SimpleNamespace(state='VERIFIED_OUTPUT',text=text,receipt=r)
  first=core.provider_work(w,'fixture',j['producer'],expected_revision=0,provider=Fake());assert first['state']=='VERIFIED_STOPPED' and len(calls)==1
  with core._db(w,writing=True) as c:
   raw=c.execute('SELECT receipt FROM provider_claims').fetchone()[0];r=json.loads(raw)
   bound=r.get('adapter_provider')
   if mutate:mutate(r);c.execute('UPDATE provider_claims SET receipt=?',(core.wire(r),))
  core.mode(w,'RUNNING')
  try:
   result=core.provider_reconcile(w,'fixture',j['producer'],1);out=result['state'];assert result['adapter_calls']==0
  except core.WorkError as exc:
   out='HOLD_LOCAL_RECONCILE';assert str(exc) in ('provider diagnostic drift','provider receipt drift')
  with core._db(w) as c:
   claim=c.execute('SELECT state FROM provider_claims').fetchone()[0];job=c.execute('SELECT state FROM jobs').fetchone()[0];artifacts=c.execute('SELECT count(*) FROM revisions').fetchone()[0]
  assert artifacts==1 and len(calls)==1
  assert (claim,job)==(('VERIFIED','REVIEW') if out=='REVIEW' else ('VERIFIED_STOPPED','QUEUED'))
  return dict(case=case,actual_provider=provider,stored_route=bound,initial='VERIFIED_STOPPED',result=out,claim=claim,job=job,adapter_initial_calls=1,adapter_additional_calls=0)
def app_swap(r):r['adapter_diagnostic'].update(reason='APP_SERVER_TEXT_TURN_COMPLETED',protocol_diagnostic=protocol())
def reason_swap(r):r['adapter_diagnostic']['reason']='APP_SERVER_TEXT_TURN_COMPLETED'
def omit(r):r.pop('adapter_diagnostic')
def unbound(r):r.pop('adapter_provider',None)
def launch_int(r):r['adapter_diagnostic']['launched']=1
def elapsed_bool(r):r['adapter_diagnostic']['elapsed_ms']=True
def nested_int(r):r['adapter_diagnostic']['protocol_diagnostic']['turn_sent']=1
rows=[run('bound-normal-codex'),run('bound-normal-app-server','codex_app_server'),run('wrong-route-specific-type',mutate=app_swap),run('wrong-route-reason',mutate=reason_swap),run('typed-diagnostic-omitted',mutate=omit),run('legacy-no-diagnostic',plain=True),run('legacy-typed-unbound',mutate=unbound),run('bool-field-int',mutate=launch_int),run('int-field-bool',mutate=elapsed_bool),run('nested-bool-int','codex_app_server',mutate=nested_int)]
print(json.dumps(dict(core_sha=hashlib.sha256(Path(core.__file__).read_bytes()).hexdigest(),rows=rows,no_model=True),sort_keys=True,separators=(',',':')))
