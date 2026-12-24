"""Measure bounded dashboard reads. No materialization or data writes."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
from statistics import median
from time import perf_counter

from dashboard.config import DEFAULT_DATA_DIR
from dashboard.services.queries import PageQuery, QueryService


def cases(comp):
    p = PageQuery('players_box', 'player_competition_stats', (comp,),
                  ('competition_id','organisation_id','player_id','points_per_game','games_played'),
                  (('points_per_game','desc'),('organisation_id','asc'),('player_id','asc')),
                  (('games_played','>=',3),))
    return {
        'players': (p, replace(p, offset=50)),
        'team': (PageQuery('teams_box','team_competition_stats',(comp,),
                           ('organisation_id','team_name','games_played','wins','points_per_game'),
                           (('points_per_game','desc'),('organisation_id','asc'),)),),
        'lineups': (PageQuery('lineups','lineup_competition_stats',(comp,),
                             ('organisation_id','size','players','seconds','full_net_rating'),
                             (('seconds','desc'),('organisation_id','asc'),('size','asc'),('players','asc')),
                             (('size','=',5),)),),
    }


def measure(service, requests, repeats, grouped):
    runs = []
    for i in range(repeats):
        start = perf_counter()
        batches = [service.batch(requests)] if grouped else [service.batch((q,)) for q in requests]
        pages = [p for b in batches for p in b.pages]
        runs.append(dict(wall_ms=round((perf_counter()-start)*1000,2),
                         queue_ms=round(sum(b.queue_ms for b in batches),2),
                         session_open_ms=round(sum(b.session_open_ms for b in batches),2),
                         query_ms=[round(p.query_ms,2) for p in pages],
                         serialization_ms=[round(p.serialization_ms,2) for p in pages],
                         rows=[len(p.rows) for p in pages], has_more=[p.has_more for p in pages],
                         coverage=[p.summary for p in pages], freshness=[p.source_freshness for p in pages]))
    return {'runs':runs,'median_wall_ms':round(median(r['wall_ms'] for r in runs),2)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir',type=Path,default=DEFAULT_DATA_DIR)
    parser.add_argument('--competition',type=int,default=208853)
    parser.add_argument('--repeats',type=int,default=3,choices=range(1,11))
    parser.add_argument('--output',type=Path,default=Path('reports/dashboard_query_benchmark.json'))
    args=parser.parse_args(argv)
    if args.competition <= 0: parser.error('Positive competition ID required')
    service=QueryService(args.data_dir)
    results={}
    for name, requests in cases(args.competition).items():
        for mode in ('independent','grouped') if len(requests)>1 else ('independent',):
            label=f'{name}_{mode}'
            try:
                results[label]=measure(service,requests,args.repeats,mode=='grouped')
                item=results[label]
                print(f'{label}: median {item["median_wall_ms"]} ms | rows {item["runs"][0]["rows"]} | coverage {item["runs"][0]["coverage"]}',flush=True)
            except Exception as exc:
                results[label]={'error':f'{type(exc).__name__}: {exc}'}
                print(f'{label}: ERROR {exc}',flush=True)
    report={'competition_id':args.competition,'repeats':args.repeats,'note':'First runs are first observed, not guaranteed cold disk cache. Query time includes verification, footer checks and SQL. No cross-request result cache.','cases':results}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2,allow_nan=False),encoding='utf-8')
    print('Report:',args.output.resolve())
    return int(any('error' in r for r in results.values()))


if __name__=='__main__':
    raise SystemExit(main())
