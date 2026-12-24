import argparse
import json
from pathlib import Path
from . import build, load, catalog_path


def main():
    p=argparse.ArgumentParser(description='Global analytics catalog; no recomputation')
    p.add_argument('command',choices=('build','show'))
    p.add_argument('--data-dir',type=Path,default=Path('data'))
    p.add_argument('--competition',type=int,action='append')
    p.add_argument('--write',action='store_true',help='Publish full catalog atomically')
    p.add_argument('--json',action='store_true')
    a=p.parse_args()
    try:
        if a.command=='show':
            if a.write or a.competition: raise ValueError('show reads the saved global snapshot; no scope/write options')
            report=load(a.data_dir)
        else: report=build(a.data_dir,a.competition,write=a.write)
    except (OSError,ValueError) as exc: p.error(str(exc))
    if a.json: print(json.dumps(report,ensure_ascii=True,indent=2,allow_nan=False)); return
    if a.competition:
        for c in report['competitions']:
            print(c['competition_id'],c.get('name',''),c['schedule_status'],c['snapshot_status'])
        for j in report['jobs']:
            print(f"{j['competition_id']:9} {j['job']:23} {j['availability']:20} {j.get('publication_reason','')}")
    print('CATALOG | '+json.dumps(report['summary'],ensure_ascii=True)+' | source freshness NOT_CHECKED')
    if a.write: print('Published:',catalog_path(a.data_dir))
    elif a.command=='show': print('Saved snapshot:',report['created_utc'])
    else: print('PREVIEW | no catalog published')
    for e in report['errors'][:10]: print('INDEX ERROR:',e)


if __name__=='__main__': main()
