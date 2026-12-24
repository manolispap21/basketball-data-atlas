import argparse
import json
from pathlib import Path
from . import SearchSession


def main():
    p=argparse.ArgumentParser(description='Read-only FIBA entity search and scouting')
    p.add_argument('--data-dir',type=Path,default=Path('data'))
    sub=p.add_subparsers(dest='command',required=True)
    for key in ('players','teams','competitions','career','similarity','profile'):
        a=sub.add_parser(key)
        a.add_argument('--limit',type=int,default=10 if key in ('similarity','profile') else 50)
        if key in ('players','teams','competitions'):
            a.add_argument('--text',default='')
        if key in ('players','teams','career','similarity'):
            a.add_argument('--competition',type=int,action='append')
        if key in ('players','teams'): a.add_argument('--id',type=int)
        if key=='career': a.add_argument('--player',type=int,required=True)
        if key=='competitions': a.add_argument('--filter',nargs=2,action='append',default=[],metavar=('FIELD','VALUE'))
        if key in ('similarity','profile'):
            a.add_argument('--target',type=int,required=True,help='Target competition ID')
            a.add_argument('--player',type=int,required=True)
        if key=='similarity':
            a.add_argument('--coverage',action='store_true',help='Print per-competition exclusion details'); a.add_argument('--all-compatible',action='store_true'); a.add_argument('--mode',choices=('role','production'),default='role')
            a.add_argument('--position',choices=('family','exact','any'),default='family'); a.add_argument('--min-coverage',type=float,default=.8)
        if key=='profile':
            a.add_argument('--scope',choices=('COMPETITION','POSITION_FAMILY','POSITION_EXACT'),default='COMPETITION')
            a.add_argument('--multi-rapm',type=Path); a.add_argument('--json',action='store_true')
    a=p.parse_args()
    try:
        with SearchSession(a.data_dir).open() as s:
            if a.command=='similarity':
                frame,_,info=s.similarity(a.target,a.player,competitions=a.competition,all_compatible=a.all_compatible,mode=a.mode,position=a.position,top=a.limit,min_coverage=a.min_coverage)
                from collections import Counter
                summary={k:info[k] for k in ('target_name','mode','position_filter','counts','source_freshness')}
                summary['candidate_competitions']=len(info['candidate_competitions'])
                summary['skipped']=dict(Counter(info['skipped_competitions'].values()))
                print('SIMILARITY | '+json.dumps(summary,ensure_ascii=True))
                if a.coverage: print(json.dumps(info,ensure_ascii=True))
                print(frame.to_string(index=False)); return
            if a.command=='profile':
                report=s.scouting(a.target,a.player,scope=a.scope,top=a.limit,multi_path=a.multi_rapm)
                if a.json: print(json.dumps(report,ensure_ascii=True,allow_nan=False)); return
                player=report['player']; print('PROFILE | '+json.dumps({'competition_id':a.target,'player_id':a.player,'name':str(player.get('first_name'))+' '+str(player.get('last_name')),'base_status':player['base_status'],'source_freshness':report['source_freshness']},ensure_ascii=True))
                for name,section in report['sections'].items(): print(f"{name}: {section['status']} | {len(section['rows'])} rows")
                print('Radar: '+str(sum(r['status']=='ELIGIBLE' for r in report['radar']))+'/'+str(len(report['radar']))); return
            if a.command=='competitions': result=s.competitions(a.text,filters=dict(a.filter),limit=a.limit)
            elif a.command=='career': result=s.career(a.player,competitions=a.competition,limit=a.limit)
            else: result=s.entities(a.command,a.text,competitions=a.competition,entity_id=a.id,limit=a.limit)
            print('SEARCH | '+json.dumps({'returned_rows':len(result.frame),'coverage':result.summary,'catalog_created_utc':result.catalog_created_utc,'source_freshness':result.source_freshness},ensure_ascii=True))
            frame=result.frame
            if a.command=='competitions': frame=frame[[c for c in ('competition_id','name','season','gender','age','zone','category','scheduled_games','completed_games','snapshot_status') if c in frame]]
            print(frame.to_string(index=False))
    except (OSError,ValueError,TypeError,KeyError,ImportError) as exc: p.error(str(exc))


if __name__=='__main__': main()
