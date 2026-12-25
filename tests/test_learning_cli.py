"""Developer local experience CLI, synthetic data only."""
import contextlib,json,subprocess,sys,tempfile,time,sqlite3,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
class LearningTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.ws=Path(self.temp.name);self.addCleanup(self.temp.cleanup)
        self.cli("init");self.cli("start")
        self.expires=int(time.time())+3600
    def cli(self,*args,ok=True):
        r=subprocess.run([sys.executable,"-B","-m","elysion_dev","--workspace",str(self.ws),*map(str,args)],cwd=ROOT,capture_output=True,text=True,timeout=30)
        self.assertEqual(r.returncode,0 if ok else 2,r.stdout+r.stderr)
        return json.loads(r.stdout)
    def artifact(self,key,expires=None,version="source-v1"):
        content=dict(kind="EXPERIENCE_V1",scope="local-research",environment="fixture",source_version=version,
                     valid_until=self.expires if expires is None else expires,conditions=["Use approved local data only"],
                     counterexamples=["Unverified source must remain uncertain"],steps=["check-source","compare-result"])
        path=self.ws/(key+".json");path.write_text(json.dumps(content),encoding="utf8");return path
    def plan(self,key,path):
        j=self.cli("plan",key,"Synthetic work","--kind","research","--context","local")
        out=self.cli("work",key,"--actor",j["producer"],"--expected-revision",0,"--artifact-file",path)
        return j,out
    def review(self,key,j,out,decision="PASS"):
        return self.cli("review",key,"--actor",j["reviewer"],"--revision",out["revision"],"--sha",out["artifact_sha"],"--decision",decision,"--reason","Independent local review")
    def make(self,key,expires=None,version="source-v1"):
        j,out=self.plan(key,self.artifact(key,expires,version))
        self.cli("experience","record",key,ok=False)
        r=self.review(key,j,out)
        self.assertEqual(self.cli("experience","record",key)["state"],"DUPLICATE")
        return r["experience"]
    def test_valid_duplicate_propose_mismatch_expiry_reindex(self):
        a=self.make("a");b=self.make("b",self.expires+1)
        self.assertEqual(a["state"],"RECORDED_CANDIDATE");self.assertTrue(a["structured"]);self.assertEqual(self.cli("experience","record","a")["state"],"DUPLICATE")
        p=self.cli("experience","propose",a["id"],b["id"])
        self.assertTrue(p["review_required"]);self.assertFalse(p["execution_authority"]);self.assertFalse(p["promotion"])
        self.assertEqual(len(p["fields"]["structured_steps"]["evidence"]),2)
        c=self.make("c",self.expires+2,"source-v2")
        self.cli("experience","propose",a["id"],c["id"],ok=False)
        e=self.make("expiry",int(time.time())-1)
        self.cli("experience","propose",a["id"],e["id"],ok=False)
        self.assertTrue(any(x["expired"] and x["id"]==e["id"] for x in self.cli("experience","list")["rows"]))
        db=self.ws/".elysion"/"core.sqlite3"
        with contextlib.closing(sqlite3.connect(db)) as d:d.execute("DELETE FROM learning_index_v1");d.commit()
        self.cli("experience","list",ok=False)
        self.assertEqual(self.cli("experience","reindex")["count"],4)
        self.assertEqual(len(self.cli("experience","list")["rows"]),4)
        with contextlib.closing(sqlite3.connect(db)) as d:d.execute("UPDATE revisions SET artifact='tamper' WHERE key='a'");d.commit()
        self.cli("experience","reindex",ok=False)
        with contextlib.closing(sqlite3.connect(db)) as d:self.assertEqual(d.execute("SELECT count(*) FROM learning_index_v1").fetchone(),(4,))
    def test_failure_and_historical_revision(self):
        j,out=self.plan("rev",self.artifact("rev"))
        self.review("rev",j,out,"REVISE")
        a=self.cli("experience","record","rev","--revision",1);self.assertEqual(a["outcome"],"AUDIT_REVISE")
        path=self.artifact("rev2",self.expires+2)
        out2=self.cli("work","rev","--actor",j["producer"],"--expected-revision",1,"--artifact-file",path)
        self.review("rev",j,out2)
        b=self.cli("experience","record","rev","--revision",2);self.assertEqual(b["outcome"],"AUDIT_PASS")
        self.assertEqual(self.cli("experience","record","rev","--revision",1)["state"],"DUPLICATE")
        self.cli("experience","propose",a["id"],b["id"],ok=False)
        self.assertEqual(self.cli("experience","reindex")["count"],2)
if __name__=="__main__":unittest.main()
