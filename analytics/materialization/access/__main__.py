import argparse
import json
from pathlib import Path
from . import AccessSession, AccessError


def _value(s):
    try: return json.loads(s)
    except ValueError: return s


def main():
    p=argparse.ArgumentParser(description='Read verified materialized analytics via DuckDB')
    p.add_argument('--data-dir',type=Path,default=Path('data'))
    p.add_argument('--job',required=True);p.add_argument('--table',required=True)
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument('--competition',type=int,action='append');g.add_argument('--all',action='store_true')
    p.add_argument('--columns',nargs='+',required=True,help='Select columns explicitly to keep console output compact')
    p.add_argument('--filter',nargs=3,action='append',default=[],metavar=('COLUMN','OP','VALUE'))
    p.add_argument('--order-by',nargs=2,action='append',default=[],metavar=('COLUMN','DIRECTION'))
    p.add_argument('--limit',type=int,default=10);p.add_argument('--offset',type=int,default=0)
    p.add_argument('--diagnostics',action='store_true');p.add_argument('--require-all',action='store_true')
    p.add_argument('--coverage',action='store_true',help='Print coverage per competition')
    a=p.parse_args()
    try:
        with AccessSession(a.data_dir).open() as session:
            r=session.query(a.job,a.table,competitions=a.competition,columns=a.columns,
                filters=[(c,op,_value(v)) for c,op,v in a.filter],order_by=a.order_by,
                limit=a.limit,offset=a.offset,diagnostics=a.diagnostics,require_all=a.require_all)
    except (OSError,ValueError,ImportError) as exc: p.error(str(exc))
    print('QUERY | '+json.dumps({'job':r.job,'table':r.table,'returned_rows':len(r.frame),
          'coverage':r.summary,'source_freshness':r.source_freshness},ensure_ascii=True))
    if a.coverage:
        for item in r.coverage: print(json.dumps(item,ensure_ascii=True))
    if not r.frame.empty: print(r.frame.to_string(index=False))
    else: print('No returned rows; inspect coverage (not equivalent to zero-valued statistics).')


if __name__=='__main__': main()
