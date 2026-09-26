"""Parametric, network-free capacity check against the actual pipeline."""
import argparse
import json
from pathlib import Path
import time
from .engine import Engine
from .exporter import export_run
from .importer import create_run
from .models import RunConfig
from .resources import ResourceGuard
from .smoke import SimClock, SimTransport
from .storage import Store, atomic_json
from .console import configure_output


class PlannedInterruption(BaseException): pass


def benchmark(output, records, disk_budget_mib, max_rss_mib=1024):
    if records < 1 or records > 9999999999: raise ValueError("Niepoprawne N_test")
    root=Path(output).resolve(); root.mkdir(parents=True,exist_ok=False)
    config=RunConfig(max_run_disk_mib=disk_budget_mib,max_rss_mib=max_rss_mib)
    atomic_json(root/"benchmark-plan.json",{"N_test":records,"expected_rows":records,"expected_endpoints":2*records,
                "expected_attempts":2*records+1,"fixture":"One unique current and full response per KRS, one exact period; interrupted after first RAW",
                "config":config.model_dump(),"network":False})
    input_path=root/"wejscie.csv"
    with input_path.open("w",encoding="utf-8") as f:
        f.write("KRS\n")
        for i in range(1,records+1): f.write(f"{i:010d}\n")
    started=time.monotonic(); s=create_run(input_path,root/"run",config)
    import_seconds=time.monotonic()-started
    clock=SimClock(); transport=SimTransport(clock=clock,collect=False)
    def interrupt(stage):
        if stage=="after_raw": raise PlannedInterruption()
    try:
        try: Engine(s,transport,clock,crash_hook=interrupt).run(2*records+1,wait=True)
        except PlannedInterruption: pass
        s.close(); s=Store(root/"run")
        started=time.monotonic()
        state=Engine(s,transport,clock).run(2*records+1,wait=True)
        processing_seconds=time.monotonic()-started
        if state!="READY": raise AssertionError(f"Processing state {state}: {s.get('reason')}")
        started=time.monotonic(); release=export_run(s); export_seconds=time.monotonic()-started
        summary=json.loads((release/"podsumowanie.json").read_text(encoding="utf-8"))
        counts=s.counts()
        if counts["attempts"]!=2*records+1 or counts["pending_tasks"] or counts["N_rows"]!=records:
            raise AssertionError("Benchmark count mismatch")
        result={"status":"PASS","N_test":records,"input_rows":records,"attempts":counts["attempts"],
                "peak_rss_bytes":s.get("peak_rss_bytes"),"recovery_seconds":s.get("last_recovery_seconds"),
                "import_seconds":import_seconds,"processing_seconds":processing_seconds,"export_seconds":export_seconds,
                "run_bytes":sum(p.stat().st_size for p in s.root.rglob('*') if p.is_file()),
                "raw_bytes":sum(p.stat().st_size for p in (s.root/'raw').rglob('*.bin')),
                "environment":s.get("environment"),"profile":config.model_dump(),"summary":str(release.relative_to(root)/"podsumowanie.json")}
        if result["peak_rss_bytes"]>=max_rss_mib*1024*1024 or result["run_bytes"]>disk_budget_mib*1024*1024:
            raise AssertionError("Resource budget exceeded")
        atomic_json(root/"benchmark-result.json",result)
        return result
    finally: s.close()


def main():
    configure_output()
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",required=True,type=Path); p.add_argument("--records",required=True,type=int)
    p.add_argument("--disk-budget-mib",required=True,type=int); p.add_argument("--max-rss-mib",type=int,default=1024)
    args=p.parse_args()
    print(json.dumps(benchmark(args.output,args.records,args.disk_budget_mib,args.max_rss_mib),ensure_ascii=False,indent=2))


if __name__=="__main__": main()
