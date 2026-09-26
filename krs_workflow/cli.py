import argparse
import json
from pathlib import Path
import sys
from .engine import Engine
from .exporter import export_run
from .importer import create_run, import_into
from .models import RunConfig
from .operations import reparse, recover_failed, plan
from .storage import Store
from .resources import ResourcePause, ResourceUnavailable
from .console import configure_output


def selection(args):
    return {"sheet":args.sheet,"column":args.column_index if args.column_index is not None else args.column,
            "header_row":args.header_row,"delimiter":args.delimiter}


def add_selection(p):
    p.add_argument("--sheet")
    p.add_argument("--header-row",type=int,default=1)
    group=p.add_mutually_exclusive_group()
    group.add_argument("--column"); group.add_argument("--column-index",type=int)
    p.add_argument("--delimiter",choices=[";",",","\t","|"])


def main(argv=None):
    configure_output()
    p=argparse.ArgumentParser(description="Weryfikacja wzmianek KRS — projekt 1.1, bez limitu liczby rekordów")
    sub=p.add_subparsers(dest="command",required=True)
    init=sub.add_parser("init",help="Zarchiwizuj wejście, rozlicz wiersze i zaplanuj oba odpisy")
    init.add_argument("input",type=Path); init.add_argument("run_dir",type=Path)
    init.add_argument("--disk-budget-mib",type=int,required=True)
    init.add_argument("--max-rss-mib",type=int,default=1024)
    init.add_argument("--disk-reserve-mib",type=int,default=2048)
    add_selection(init)
    imp=sub.add_parser("import",help="Ponów niejednoznaczny import ze wskazaniem kolumny/karty")
    imp.add_argument("run_dir",type=Path); add_selection(imp)
    run=sub.add_parser("run",help="Pobierz dane w budżecie sesji, wznawiając zapisany stan")
    run.add_argument("run_dir",type=Path); run.add_argument("--budget",type=int,default=1000)
    run.add_argument("--wait",action="store_true",help="Czekaj na terminy retry; Ctrl+C pozostawia checkpoint")
    run.add_argument("--continue-after-input",action="store_true",help="Jawnie wznów po rozwiązaniu przyczyny NEEDS_INPUT")
    exp=sub.add_parser("export",help="Zapisz pełne statusy, wzmianki, wyjątki i JSON")
    exp.add_argument("run_dir",type=Path); exp.add_argument("--year",type=int)
    for command in ["status","plan","recover"]:
        sub.add_parser(command).add_argument("run_dir",type=Path)
    rp=sub.add_parser("reparse",help="Nowy przebieg interpretacji istniejącego RAW, bez sieci")
    rp.add_argument("run_dir",type=Path); rp.add_argument("target_dir",type=Path)
    smoke=sub.add_parser("smoke",help="Test instalacji bez sieci na komputerze wykonawczym")
    smoke.add_argument("output",type=Path)
    args=p.parse_args(argv)
    store=None
    try:
        if args.command=="smoke":
            from .smoke import smoke_test
            print(json.dumps(smoke_test(args.output),ensure_ascii=False,indent=2)); return 0
        if args.command=="init":
            config=RunConfig(max_run_disk_mib=args.disk_budget_mib,max_rss_mib=args.max_rss_mib,min_free_disk_mib=args.disk_reserve_mib)
            store=create_run(args.input,args.run_dir,config,**selection(args))
        elif args.command=="reparse": store=reparse(args.run_dir,args.target_dir)
        else: store=Store(args.run_dir)
        if args.command=="import":
            from filelock import FileLock
            with FileLock(str(store.root/".run.lock"),timeout=0): import_into(store,**selection(args))
        elif args.command=="run":
            Engine(store).run(args.budget,args.wait,args.continue_after_input)
        elif args.command=="export":
            print(str(export_run(store,args.year))); return 0
        elif args.command=="recover": recover_failed(store)
        output=plan(store) if args.command=="plan" else {"run_dir":str(store.root),"status":store.get("status"),"reason":store.get("reason"),**store.counts()}
        print(json.dumps(output,ensure_ascii=False,indent=2))
        return 2 if store.get("status") in {"FAILED","NEEDS_INPUT"} else 0
    except KeyboardInterrupt:
        print("Przerwano. Zapisane próby i RAW zostaną rozliczone przy wznowieniu.",file=sys.stderr)
        return 130
    except (ResourcePause, ResourceUnavailable) as e:
        print(json.dumps({'status':'NEEDS_INPUT' if isinstance(e, ResourceUnavailable) else 'PAUSED',
                          'reason':str(e), 'action':'Usuń przyczynę i ponów polecenie; źródłowy przebieg pozostaje zachowany.'}, ensure_ascii=False))
        return 2
    except Exception as e:
        print(f"{type(e).__name__}: {e}",file=sys.stderr); return 1
    finally:
        if store: store.close()


if __name__=="__main__": raise SystemExit(main())
