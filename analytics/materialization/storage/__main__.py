"""Offline storage inspection, selective reads and explicit version management."""
import argparse
import json
from pathlib import Path
import sqlite3
from . import inventory, publication, read_table, prune


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data-dir',type=Path,default=Path('data'))
    sub=p.add_subparsers(dest='command',required=True)
    for name in ('inventory','prune'):
        s=sub.add_parser(name); s.add_argument('--competition',type=int,action='append')
        s.add_argument('--keep-previous',type=int,default=1); s.add_argument('--json',action='store_true')
        if name=='prune': s.add_argument('--apply',action='store_true',help='OFFLINE ONLY: delete planned unreferenced versions')
    for name in ('show','table'):
        s=sub.add_parser(name);s.add_argument('--competition',required=True,type=int);s.add_argument('--job',required=True)
        s.add_argument('--allow-previous',action='store_true')
        if name=='table':
            s.add_argument('--table',required=True);s.add_argument('--allow-unavailable',action='store_true');s.add_argument('--limit',type=int,default=5)
    a=p.parse_args()
    try:
        if a.command=='show':
            print(json.dumps(publication(a.data_dir,a.competition,a.job,allow_previous=a.allow_previous).summary(),indent=2,ensure_ascii=True));return 0
        if a.command=='table':
            if a.limit<0: raise ValueError('Limit must be nonnegative')
            frame,pub=read_table(a.data_dir,a.competition,a.job,a.table,allow_previous=a.allow_previous,allow_unavailable=a.allow_unavailable)
            print(f'{a.competition} {a.job} {a.table}: {len(frame)} rows | {pub.receipt["status"]} | source freshness NOT_CHECKED')
            if not pub.latest_attempt_matches: print('WARNING: Previous publication, latest attempt differs')
            print(frame.head(a.limit).to_string(index=False));return 0
        report=(prune(a.data_dir,a.competition,keep_previous=a.keep_previous,apply=a.apply) if a.command=='prune'
                else inventory(a.data_dir,a.competition,keep_previous=a.keep_previous))
        if a.json: print(json.dumps(report,indent=2,ensure_ascii=True))
        else:
            for j in report['jobs']:
                print(f'{j["competition_id"]:9} {j["job"]:23} {str(j["attempt_status"]):12} publication={j["publication_status"]} rows={j["rows"]}'+(f' ERROR: {j["error"]}' if j['error'] else ''))
            for v in report['versions']:
                if v['status'] not in ('CURRENT','UNREFERENCED') or v['prune_candidate']:
                    print(f'{v["status"]}: {v["path"]}'+(' | PRUNE_CANDIDATE' if v['prune_candidate'] else ''))
            for warning in report['warnings']: print('UNKNOWN PATH:',warning)
            print('STORAGE | '+json.dumps(report['summary'])+' | source freshness NOT_CHECKED')
            if a.command=='prune':print('DELETED: '+str(len(report['deleted'])) if a.apply else 'PRUNE DRY RUN | no files deleted')
        return int(any(j['error'] for j in report['jobs']))
    except (OSError,ValueError,sqlite3.Error,ImportError) as exc: p.error(str(exc))


if __name__=='__main__': raise SystemExit(main())
