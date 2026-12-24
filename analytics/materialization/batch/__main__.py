import argparse
import json
import os
from pathlib import Path
from . import THREAD_VARS, identity, paths, selection, run


def main():
    p=argparse.ArgumentParser(description='Competition-parallel materialization (Linux) and portable receipt verification')
    sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('identity')
    a=sub.add_parser('paths'); a.add_argument('--data-dir',type=Path,default=Path('data')); a.add_argument('--apply',action='store_true')
    for name in ('preview','run'):
        a=sub.add_parser(name); a.add_argument('--data-dir',type=Path,default=Path('data')); a.add_argument('--plan',type=Path,required=True)
        scope=a.add_mutually_exclusive_group(required=True); scope.add_argument('--competition',type=int,action='append'); scope.add_argument('--all-eligible',action='store_true')
        if name=='run':
            a.add_argument('--jobs',nargs='+'); a.add_argument('--allow-selective',action='store_true')
            a.add_argument('--report-dir',type=Path,required=True); a.add_argument('--workers',type=int,default=1); a.add_argument('--retry-failed',action='store_true')
    args=p.parse_args()
    try:
        if args.command=='identity': print(identity()); return 0
        if args.command=='paths':
            result=paths(args.data_dir,apply=args.apply); print(json.dumps(result,indent=2)); return int(bool(result['errors']))
        kwargs=dict(competitions=args.competition,all_eligible=args.all_eligible)
        if args.command=='preview':
            result=selection(args.data_dir,args.plan,**kwargs); print(json.dumps(result,indent=2)); return 0
        # Must run before importing numpy/pandas/pyarrow through the executor.
        for name in THREAD_VARS: os.environ[name]='1'
        from importlib.util import find_spec
        if find_spec('pyarrow') is None: raise ImportError('PyArrow is required')
        result=run(args.data_dir,args.plan,args.report_dir,workers=args.workers,retry_failed=args.retry_failed,keys=args.jobs,allow_selective=args.allow_selective,**kwargs)
        print('BATCH | '+json.dumps({'job_counts':result['job_counts'],'review_competitions':result['review_competitions'],'wall_seconds':result['wall_seconds']}))
        return int(not result['complete'] or bool(result['review_competitions']))
    except (ValueError,OSError,ImportError,KeyError,TypeError) as exc:
        p.error(str(exc))


if __name__=='__main__':
    raise SystemExit(main())
