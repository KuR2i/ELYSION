import tempfile,unittest,os,stat,threading
from pathlib import Path
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from elysion_dev import core
class SidecarTests(unittest.TestCase):
 def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.w=Path(self.tmp.name);core.init(self.w);self.side=self.w/'.elysion'/'core.sqlite3-journal'
 def test_known_transient_disappears(self):
  self.side.write_bytes(b'');orig=Path.lstat;seen=[]
  def race(p,*a,**kw):
   if p==self.side and not seen:p.unlink();seen.append(True);raise FileNotFoundError('synthetic disappearance')
   return orig(p,*a,**kw)
  with patch.object(Path,'lstat',race):self.assertEqual(core.status(self.w)['mode'],'STOPPED')
  self.assertEqual(seen,[True])
 def test_missing_required_leaf_and_ancestor_denied(self):
  with self.assertRaises(FileNotFoundError):core._safe(self.side,directory=False)
  with self.assertRaises(FileNotFoundError):core._safe(self.w/'missing'/'child',directory=False,missing_leaf_ok=True)
 def test_permission_error_is_not_missing(self):
  orig=Path.lstat
  def denied(p,*a,**kw):
   if p==self.side:raise PermissionError('denied')
   return orig(p,*a,**kw)
  with patch.object(Path,'lstat',denied),self.assertRaises(PermissionError):core.status(self.w)
 def test_hardlink_refused(self):
  target=self.w/'other';target.write_bytes(b'x');os.link(target,self.side)
  with self.assertRaises(core.WorkError):core.status(self.w)
 def test_simulated_reparse_refused(self):
  orig=Path.lstat
  class Fake:
   st_mode=stat.S_IFREG|0o600;st_nlink=1;st_file_attributes=1024
  def reparse(p,*a,**kw):return Fake() if p==self.side else orig(p,*a,**kw)
  with patch.object(Path,'lstat',reparse),self.assertRaises(core.WorkError):core.status(self.w)
 def test_parallel_same_key(self):
  core.mode(self.w,'RUNNING');j=core.plan(self.w,'once','Synthetic parallel','general','');gate=threading.Barrier(2)
  def work():gate.wait(timeout=5);return core.work(self.w,'once',j['producer'],expected_revision=0)
  with ThreadPoolExecutor(max_workers=2) as e:
   a=e.submit(work);b=e.submit(work);rows=[a.result(timeout=15),b.result(timeout=15)]
  self.assertEqual(sorted(x['duplicate'] for x in rows),[False,True]);self.assertEqual({x['revision'] for x in rows},{1})
if __name__=='__main__':unittest.main()
