import argparse
import json
from pathlib import Path
from . import make_plan, write_json, run


def main():
    p=argparse.ArgumentParser(description='Bounded materialization benchmark; no --all or --force')
    s=p.add_subparsers(dest='command',required=True)
    a=s.add_parser('plan'); a.add_argument('--data-dir',type=Path,default=Path('data'))
    a.add_argument('--competition',type=int,action='append'); a.add_argument('--output',type=Path,required=True)
    b=s.add_parser('run'); b.add_argument('--data-dir',type=Path,default=Path('data'))
    b.add_argument('--plan',type=Path,required=True); b.add_argument('--report-dir',type=Path,required=True)
    b.add_argument('--retry-failed',action='store_true')
    args=p.parse_args()
    try:
        if args.command=='plan':
            obj=make_plan(args.data_dir,args.competition)
            if args.output.exists(): raise ValueError('Plan output already exists; choose a new path')
            write_json(args.output,obj)
            print('INVENTORY | '+json.dumps(obj['summary']))
            index={r['competition_id']:r for r in obj['inventory']}
            for pilot in obj['pilots']:
                row=index[pilot['competition_id']]
                print(f"{row['competition_id']} {row['stratum']} | completed={row['completed_games']} | box_pairs={row['paired_box_files']} | snapshot={row['snapshot_games']} | possession_rows={row['possession_rows']} | prior_attempts={row['attempts']}")
            print('PLAN | '+str(args.output)+' | no analytics executed')
        else:
            report=run(args.data_dir,args.plan,args.report_dir,retry_failed=args.retry_failed)
            print('REPORT | '+str(args.report_dir/'benchmark.json'))
            return int(not report['complete'] or any(r['exit_code'] for r in report['results']))
    except (ValueError,OSError,ImportError,KeyError,TypeError) as exc:
        p.error(str(exc))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
