import copy
import csv
import json
from pathlib import Path
import tempfile
import sqlite3
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from openpyxl import Workbook
from krs_workflow.assessment import assess
from krs_workflow.engine import Engine, retry_after
from krs_workflow.exporter import export_run, csv_value, verify_evidence
from krs_workflow.importer import create_run, import_into, normalize_krs
from krs_workflow.models import RunConfig
from krs_workflow.operations import reparse, recover_failed
from krs_workflow.parser import parse_source, parse_period, AUDIT_KEY
from krs_workflow.resources import NoResourceGuard, ResourcePause
from krs_workflow.smoke import SimClock, SimTransport, fixture, smoke_test
from krs_workflow.storage import Store
from krs_workflow.transport import Response


class Crash(BaseException): pass


def response(data): return Response(200,json.dumps(data,ensure_ascii=False).encode())


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name); self.stores=[]
        self.import_guard=patch("krs_workflow.importer.ResourceGuard",lambda *a,**kw:NoResourceGuard())
        self.import_guard.start()
    def tearDown(self):
        for s in self.stores:
            try: s.close()
            except Exception: pass
        self.tmp.cleanup()
        self.import_guard.stop()
    def new(self,text="KRS\n1\n",name="run",suffix="csv"):
        f=self.root/f"{name}.{suffix}"; f.write_text(text,encoding="utf-8")
        s=create_run(f,self.root/name,RunConfig(max_run_disk_mib=256,min_free_disk_mib=0))
        self.stores.append(s); return s
    def engine(self,s,handler=None,clock=None,hook=None,budget=1000):
        clock=clock or SimClock(); t=SimTransport(handler,clock)
        e=Engine(s,t,clock,NoResourceGuard(),hook); e.run(budget,wait=True)
        return t,clock
    def assessment(self,s,krs="0000000001"):
        return json.loads(s.db.execute("SELECT assessment FROM companies WHERE krs=?",(krs,)).fetchone()[0])
    def export(self,s,**kwargs): return export_run(s,guard=NoResourceGuard(),**kwargs)

    def test_KRS_001_happy_path(self):
        s=self.new()
        self.engine(s,lambda k,t,n:response(fixture(k,t,("2023","2024"),True)))
        a=self.assessment(s)
        self.assertEqual((a["status"],a["verdict"],len(a["mentions"])),("RESOLVED","MENTION_CONFIRMED",4))
        self.assertTrue(all(len(m["sources"])==2 for m in a["mentions"]))
        self.export(s); self.assertEqual(s.get("status"),"COMPLETED")

    def test_KRS_002_bad_first_does_not_starve(self):
        s=self.new("KRS\n1\n2\n")
        t,_=self.engine(s,lambda k,kind,n:Response(500,b"failed") if k.endswith("1") else response(fixture(k,kind)))
        self.assertTrue(any(k.endswith("2") for k,_,_ in t.calls[:4]))
        self.assertEqual(self.assessment(s,"0000000002")["status"],"RESOLVED")
        self.assertTrue(all(r[0]<=5 for r in s.db.execute("SELECT attempts FROM tasks")))

    def test_KRS_003_invalid_duplicate_empty(self):
        s=self.new("KRS\n1\nbad\n1\n")
        self.engine(s); target=self.export(s)
        self.assertEqual(s.get("status"),"COMPLETED_WITH_EXCEPTIONS")
        self.assertEqual(s.counts()["N_rows"],3)
        self.assertEqual(len(json.loads((target/"wejscie_statusy.json").read_text())),3)
        empty=self.new("KRS\n",name="empty"); self.assertEqual(empty.get("reason")["code"],"EMPTY_INPUT")
        bad=self.new("KRS\nbad\n",name="bad"); self.engine(bad); self.export(bad)
        self.assertEqual(bad.get("status"),"COMPLETED_WITH_EXCEPTIONS")
        self.assertEqual(bad.counts()["attempts"],0)

    def test_KRS_004_ambiguity(self):
        s=self.new("KRS;nr KRS\n1;2\n")
        self.assertEqual(s.get("status"),"NEEDS_INPUT"); self.assertEqual(s.counts()["attempts"],0)
        import_into(s,column=1); self.assertEqual(s.counts()["N_valid_unique"],1)

    def test_KRS_005_identity_conflict(self):
        s=self.new(); self.engine(s,lambda k,t,n:response(fixture("0000000999",t)))
        a=self.assessment(s); self.assertEqual(a["status"],"CONFLICTING_EVIDENCE"); self.assertEqual(a["mentions"],[])

    def test_KRS_006_access_and_breaker(self):
        s=self.new(); self.engine(s,lambda k,t,n:Response(403,b"denied"))
        self.assertEqual(s.get("status"),"NEEDS_INPUT"); self.assertEqual(s.counts()["attempts"],1)
        self.engine(s); self.assertEqual(s.counts()["attempts"],1)
        b=self.new("KRS\n1\n2\n3\n4\n",name="breaker")
        t,_=self.engine(b,lambda k,kind,n:Response(500,b"failure"))
        self.assertEqual(b.get("reason")["code"],"CIRCUIT_BREAKER_EXHAUSTED")
        self.assertEqual(len(t.calls),8)
        self.assertTrue(all(t.calls[i][2]-t.calls[i-1][2]>=900 for i in range(5,8)))

    def test_KRS_007_retry_after_restart(self):
        s=self.new(); clock=SimClock(); initial=clock.now()
        t=SimTransport(lambda k,t,n:Response(429,b"slow",{"Retry-After":"120"}),clock)
        Engine(s,t,clock,NoResourceGuard()).run(10)
        self.assertEqual(s.counts()["attempts"],1)
        s.close(); s=Store(self.root/"run"); self.stores.append(s)
        t2=SimTransport(clock=clock); Engine(s,t2,clock,NoResourceGuard()).run(10)
        self.assertEqual(t2.calls,[])
        clock.sleep(120); Engine(s,t2,clock,NoResourceGuard()).run(10,wait=True)
        self.assertGreaterEqual(min(c[2] for c in t2.calls),initial+120)

    def test_KRS_008_no_current(self):
        s=self.new(); self.engine(s,lambda k,t,n:Response(204,b"") if t=="current" else response(fixture(k,t)))
        a=self.assessment(s); self.assertEqual(a["verdict"],"MENTION_CONFIRMED"); self.assertEqual(a["completeness"],"PARTIAL")

    def test_KRS_009_schema_variants(self):
        p=fixture("0000000001","current",())
        self.assertTrue(parse_source(json.dumps(p).encode(),"0000000001","current").complete)
        for broken in [None,[],"wrong"]:
            p["odpis"]["dane"]["dzial3"]=broken
            out=parse_source(json.dumps(p).encode(),"0000000001","current")
            self.assertFalse(out.complete); self.assertFalse(out.mentions)
        self.assertFalse(parse_source(b"bad json","0000000001","current").complete)

    def test_KRS_010_periods(self):
        self.assertEqual(parse_period("2024-01-01 - 2024-12-31, zatwierdzono 2025").status,"AMBIGUOUS")
        self.assertEqual(parse_period("31.02.2024 - 31.12.2024").status,"AMBIGUOUS")
        self.assertEqual(parse_period("ZA 2024 ROK").year,2024)
        self.assertEqual(parse_period("01 STYCZNIA 2000R. - 31 GRUDNIA 2000R.").end,"2000-12-31")
        s=self.new(); self.engine(s,lambda k,t,n:response(fixture(k,t,("okres nieczytelny",))))
        self.assertEqual(self.assessment(s)["verdict"],"MENTION_CONFIRMED")
        self.assertIsNone(self.assessment(s)["mentions"][0]["period"]["year"])

    def test_KRS_011_restart_raw_and_transaction(self):
        for stage in ["after_raw","before_transaction"]:
            s=self.new(name=stage)
            def crash(actual):
                if actual==stage: raise Crash()
            with self.assertRaises(Crash): self.engine(s,hook=crash)
            clock=SimClock(); t=SimTransport(clock=clock)
            Engine(s,t,clock,NoResourceGuard()).run(20,wait=True)
            self.assertEqual(len(self.assessment(s)["mentions"]),1)
            self.assertEqual(s.pending(),0)
            self.assertEqual(s.counts()["attempts"],3 if stage=="after_raw" else 2)
        s=self.new(name="export"); self.engine(s)
        with self.assertRaises(Crash): self.export(s,crash_hook=lambda stage: (_ for _ in ()).throw(Crash()))
        first=self.export(s); second=self.export(s)
        self.assertEqual(first,second); self.assertEqual(s.get("status"),"COMPLETED")

    def test_KRS_012_refresh_reparse(self):
        s=self.new(); self.engine(s); original=self.export(s)
        oldid=s.get("run_id")
        newer=reparse(s.root,self.root/"reparse",guard_factory=lambda *a:NoResourceGuard()); self.stores.append(newer)
        self.assertNotEqual(newer.get("run_id"),oldid)
        self.assertEqual(self.assessment(s)["mentions"],self.assessment(newer)["mentions"])
        self.assertTrue(original.exists()); self.export(newer)

    def test_KRS_013_formats_normalization(self):
        for invalid in [0,-1,"1.0","1e3",True,"12345678901"]:
            with self.assertRaises(ValueError): normalize_krs(invalid)
        self.assertEqual(normalize_krs(123.0),"0000000123")
        f=self.root/"a.xlsx"; wb=Workbook(); ws=wb.active; ws.append(["KRS"])
        for v in [1,"0000000001","=1+1",None,2]: ws.append([v])
        wb.save(f); wb.close()
        s=create_run(f,self.root/"xlsx",RunConfig(max_run_disk_mib=256,min_free_disk_mib=0)); self.stores.append(s)
        self.assertEqual(s.counts()["N_rows"],5); self.assertEqual(s.counts()["N_valid_unique"],2)
        t=self.new("1\n\n2\n",name="txt",suffix="txt"); self.assertEqual(t.counts()["N_rows"],3)

    def test_KRS_014_grain(self):
        s=self.new(); self.engine(s,lambda k,t,n:response(fixture(k,t,("2024",),True)))
        target=self.export(s)
        self.assertEqual(len(json.loads((target/"firmy_statusy.json").read_text())),1)
        self.assertEqual(len(json.loads((target/"opinie_okresy.json").read_text())),2)

    def test_KRS_015_variable_scale(self):
        s=self.new("KRS\n"+"\n".join(str(i) for i in range(1,38))+"\n")
        self.engine(s); target=self.export(s)
        self.assertEqual(s.counts()["N_valid_unique"],37)
        self.assertEqual(s.counts()["attempts"],74)
        self.assertEqual(json.loads((target/"podsumowanie.json").read_text())["table_counts"]["firmy_statusy"],37)

    def test_KRS_016_budget(self):
        s=self.new(); clock=SimClock(); t=SimTransport(clock=clock)
        Engine(s,t,clock,NoResourceGuard()).run(1)
        self.assertEqual(s.get("status"),"PAUSED"); self.assertEqual(s.counts()["attempts"],1)
        Engine(s,t,clock,NoResourceGuard()).run(1)
        self.assertEqual(s.pending(),0); self.assertEqual(len(t.calls),2)

    def test_KRS_017_disk_and_raw_integrity(self):
        s=self.new()
        with patch.object(s,"archive",side_effect=OSError("disk full")):
            with self.assertRaises(OSError): self.engine(s)
        self.assertEqual(s.get("status"),"FAILED"); self.assertIsNone(s.db.execute("SELECT assessment FROM companies").fetchone()[0])
        good=self.new(name="good"); self.engine(good)
        next((good.root/"raw").rglob("*.bin")).write_bytes(b"corrupt")
        with self.assertRaises(ValueError): self.export(good)
        self.assertEqual(good.get("status"),"FAILED")

    def test_KRS_018_injection(self):
        s=self.new()
        def data(k,t,n):
            p=fixture(k,t); p["odpis"]["dane"]["dzial1"]["danePodmiotu"]["nazwa"]="=HYPERLINK(\"https://evil.invalid\")"
            return response(p)
        t,_=self.engine(s,data); target=self.export(s)
        with (target/"firmy_statusy.csv").open(encoding="utf-8-sig") as f:
            name=next(csv.DictReader(f,delimiter=";"))["nazwa"]
        self.assertTrue(name.startswith("'=")); self.assertEqual(len(t.calls),2)
        self.assertTrue(csv_value("  +cmd").startswith("'"))

    def test_KRS_019_history_and_negative(self):
        for mode in ["negative","historic","extra"]:
            s=self.new(name=mode)
            def data(k,t,n):
                periods=() if mode=="negative" or mode=="historic" and t=="current" else ("2024",)
                if mode=="extra" and t=="full": periods=("2020","2024")
                return response(fixture(k,t,periods))
            self.engine(s,data); a=self.assessment(s)
            self.assertEqual(a["verdict"],"NO_MENTION_IN_CHECKED_SOURCE" if mode=="negative" else "MENTION_CONFIRMED")
            if mode=="extra": self.assertEqual(len(a["mentions"]),2)

    def test_KRS_020_partial_positive(self):
        s=self.new()
        def data(k,t,n):
            p=fixture(k,t); p["odpis"]["dane"]["dzial3"]["sprawozdaniaGrupyKapitalowej"]=None
            return response(p)
        self.engine(s,data); a=self.assessment(s)
        self.assertEqual((a["verdict"],a["completeness"]),("MENTION_CONFIRMED","PARTIAL"))

    def test_real_fixtures(self):
        base=Path(__file__).parent/"fixtures"
        expected={"0000004048":0,"0000006865":43,"0000023302":44,"0000011358":1,"0000012515":16}
        files=list(base.glob("*Odpis*.json")); self.assertEqual(len(files),8)
        for f in files:
            p=parse_source(f.read_bytes(),f.name[:10],"full" if "Pelny" in f.name else "current")
            self.assertTrue(p.complete,f.name); self.assertEqual(len(p.mentions),expected[f.name[:10]])
            if f.name[:10] in {"0000011358","0000012515"}:
                self.assertTrue(all(m.entry_state=="historyczny" for m in p.mentions))

    def test_partial_export_retains_positive(self):
        s=self.new(); self.engine(s,budget=1)
        target=self.export(s)
        firms=json.loads((target/"firmy_z_opinia.json").read_text())
        self.assertEqual(len(firms),1); self.assertEqual(firms[0]["kompletnosc"],"PARTIAL")

    def test_input_conflicts_are_visible(self):
        s=self.new("KRS;Nazwa;NIP\n1;Alpha;111\n1;Beta;222\n")
        self.engine(s)
        issues=self.assessment(s)["issues"]
        self.assertIn("INPUT_SOURCE_CONFLICT:nazwa",issues); self.assertIn("INPUT_SOURCE_CONFLICT:nip",issues)

    def test_worksheet_ambiguity_and_formula(self):
        f=self.root/"a.xlsx"; wb=Workbook()
        for ws in [wb.active,wb.create_sheet("drugi")]: ws.append(["KRS"]); ws.append([1])
        wb.save(f); wb.close()
        s=create_run(f,self.root/"tabs",RunConfig(max_run_disk_mib=256,min_free_disk_mib=0)); self.stores.append(s)
        self.assertEqual(s.get("status"),"NEEDS_INPUT")
        import_into(s,sheet="drugi"); self.assertEqual(s.get("status"),"READY")

    def test_resource_pause_and_measurement_failure(self):
        from krs_workflow.resources import ResourceUnavailable
        for error in [ResourcePause("DISK_RESERVE"),ResourceUnavailable("RESOURCE_MEASUREMENT_FAILED")]:
            s=self.new(name=type(error).__name__)
            with patch("krs_workflow.engine.ResourceGuard",side_effect=error):
                Engine(s,SimTransport(),SimClock()).run()
            self.assertEqual(s.get("status"),"NEEDS_INPUT" if isinstance(error,ResourceUnavailable) else "PAUSED")
            self.assertEqual(s.counts()["attempts"],0)

    def test_year_filter_does_not_drop_input_balance(self):
        s=self.new(); self.engine(s,lambda k,t,n:response(fixture(k,t,("2023","2024"))))
        target=self.export(s,year=2024)
        self.assertEqual(len(json.loads((target/"firmy_statusy.json").read_text())),1)
        periods=json.loads((target/"opinie_okresy.json").read_text()); self.assertEqual([m["rok"] for m in periods],[2024])

    def test_transport_bounds_and_no_redirects(self):
        from krs_workflow.transport import HttpTransport
        class Remote:
            status_code=200
            headers={}
            def __enter__(self): return self
            def __exit__(self,*a): pass
            def iter_content(self,*a): return iter([b'x'*800,b'x'*800])
        t=HttpTransport(RunConfig(max_run_disk_mib=256,max_response_bytes=1024))
        with patch.object(t.session,"get",return_value=Remote()) as get:
            r=t.fetch("0000000001","current","P",NoResourceGuard())
            self.assertEqual(r.error,"RESPONSE_TOO_LARGE"); self.assertEqual(len(r.body),800)
            self.assertFalse(get.call_args.kwargs["allow_redirects"])
        t.close()

    def test_actual_resource_thresholds(self):
        from krs_workflow.resources import ResourceGuard
        config=RunConfig(max_run_disk_mib=1,max_response_bytes=1024,max_rss_mib=64,min_free_disk_mib=1)
        with patch("krs_workflow.resources.psutil.virtual_memory",return_value=SimpleNamespace(available=2**30)), patch("krs_workflow.resources.psutil.Process") as process:
            process.return_value.memory_info.return_value.rss=64*1024*1024
            process.return_value.children.return_value=[]
            with self.assertRaisesRegex(ResourcePause,"RSS_LIMIT"): ResourceGuard(self.root,config)
            process.return_value.memory_info.return_value.rss=1024
            with patch("krs_workflow.resources.shutil.disk_usage",return_value=SimpleNamespace(free=1024)):
                with self.assertRaisesRegex(ResourcePause,"DISK_RESERVE"): ResourceGuard(self.root,config)
            (self.root/"large").write_bytes(b'x'*(2*1024*1024))
            with self.assertRaisesRegex(ResourcePause,"RUN_DISK_BUDGET"): ResourceGuard(self.root,config)

    def test_locked_database_cannot_claim_success(self):
        s=self.new(); s.db.execute("PRAGMA busy_timeout=10")
        other=sqlite3.connect(s.root/"state.sqlite"); other.execute("BEGIN IMMEDIATE")
        try:
            with self.assertRaises(sqlite3.OperationalError): self.engine(s)
        finally: other.rollback(); other.close()
        self.assertNotIn(s.get("status"),["COMPLETED","COMPLETED_WITH_EXCEPTIONS"])
        self.assertEqual(s.counts()["attempts"],0)


if __name__=="__main__": unittest.main()
