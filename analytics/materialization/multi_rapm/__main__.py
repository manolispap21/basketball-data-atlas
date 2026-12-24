import argparse
import json
from pathlib import Path
from . import register, load, verify
from ..executor import writer_lock


def main():
    p=argparse.ArgumentParser(description='Register and verify portable Multi-RAPM index')
    p.add_argument('command',choices=('register','verify'))
    p.add_argument('--data-dir',type=Path,default=Path('data'))
    p.add_argument('--run',action='append',type=Path,default=[])
    p.add_argument('--expected-count',type=int)
    a=p.parse_args()
    try:
        if a.command=='register': r=register(a.data_dir,a.run,expected_count=a.expected_count)
        else:
            if a.run: raise ValueError('verify does not take --run')
            with writer_lock(a.data_dir):
                r=load(a.data_dir)
                for e in r['entries']: verify(a.data_dir,e)
        if a.expected_count is not None and len(r['entries'])!=a.expected_count: raise ValueError('UNEXPECTED_COHORT_COUNT')
        print('MULTI RAPM | '+json.dumps(dict(cohorts=len(r['entries']),games=sum(e['games'] for e in r['entries']),possessions=sum(e['possessions'] for e in r['entries']),source_freshness='NOT_CHECKED')))
    except (OSError,ValueError,KeyError,TypeError) as exc: p.error(str(exc))

if __name__=='__main__': main()
