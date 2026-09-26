"""Network-free installation check using the same import, engine and export path."""
import csv
import json
from pathlib import Path
from openpyxl import Workbook
from .engine import Engine
from .exporter import export_run
from .importer import create_run
from .models import RunConfig
from .parser import AUDIT_KEY
from .transport import Response


class SimClock:
    def __init__(self, now=1800000000.0): self.value=now
    def now(self): return self.value
    def sleep(self, seconds): self.value += seconds


def fixture(krs, kind, periods=("2024-01-01 - 2024-12-31",), consolidated=False):
    items=[{"zaOkresOdDo":p} if kind=="current" else {"pozycja":[{"zaOkresOdDo":p,"nrWpisuWprow":"1"}]} for p in periods]
    section={"wzmiankiOZlozonychDokumentach":{AUDIT_KEY:items}}
    if consolidated: section["sprawozdaniaGrupyKapitalowej"]={AUDIT_KEY:items}
    return {"odpis":{"rodzaj":"Aktualny" if kind=="current" else "Pełny",
                     "naglowekA" if kind=="current" else "naglowekP":{"numerKRS":krs,"rejestr":"RejP","stanZDnia":"2026-09-26"},
                     "dane":{"dzial1":{"danePodmiotu":{"nazwa":"Podmiot testowy","identyfikatory":{}}},"dzial3":section}}}


class SimTransport:
    def __init__(self, handler=None, clock=None, collect=True):
        self.handler=handler; self.clock=clock; self.calls=[]; self.count=0; self.collect=collect
    def fetch(self,krs,kind,registry,guard):
        self.count+=1
        if self.collect: self.calls.append((krs,kind,self.clock.now() if self.clock else None))
        if self.handler: return self.handler(krs,kind,self.count)
        return Response(200,json.dumps(fixture(krs,kind),ensure_ascii=False).encode())


def smoke_test(output):
    output=Path(output).resolve(); output.mkdir(parents=True,exist_ok=False)
    result={}
    for fmt in ["csv","txt","xlsx"]:
        path=output/f"wejście.{fmt}"
        values=["0000000001","0000000001","błędny","0000000002"]
        if fmt=="xlsx":
            wb=Workbook(); ws=wb.active; ws.title="Firmy Łódź"; ws.append(["KRS"])
            for v in values: ws.append([v])
            wb.save(path); wb.close()
        else: path.write_text(("KRS\n" if fmt=="csv" else "")+"\n".join(values)+"\n",encoding="utf-8")
        s=create_run(path,output/f"przebieg {fmt} Łódź",RunConfig(max_run_disk_mib=512,min_free_disk_mib=256))
        try:
            clock=SimClock(); transport=SimTransport(clock=clock)
            Engine(s,transport,clock).run(budget=1)
            s.close()
            from .storage import Store
            s=Store(output/f"przebieg {fmt} Łódź")
            Engine(s,transport,clock).run(budget=10,wait=True)
            target=export_run(s)
            summary=json.loads((target/"podsumowanie.json").read_text(encoding="utf-8"))
            if summary["N_rows"]!=4 or summary["N_valid_unique"]!=2 or summary["status"]!="COMPLETED_WITH_EXCEPTIONS":
                raise AssertionError("Smoke test balance failed")
            result[fmt]={"status":"PASS","summary":str(target.relative_to(output)/"podsumowanie.json")}
        finally: s.close()
    (output/"smoke-result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    return result
