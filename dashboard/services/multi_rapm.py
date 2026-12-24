"""Read registered retrospective multi-competition RAPM without fitting or fact scans."""
from collections import Counter
from math import isclose
from datetime import date
import json
from analytics.materialization import multi_rapm as registry
from analytics.rapm_multi import WINDOWS
from .queries import QueryInputError
from .single_rapm import number, integer

WINDOW_NAMES = tuple(x[0] for x in WINDOWS)
METRICS = {'rapm_net':'Net RAPM','rapm_off':'Offensive RAPM','rapm_def':'Defensive RAPM'}
MAX_BYTES = 64 * 1024 * 1024
MAX_ROWS = 100000
TOP = (25,50,100,200)
SUMMARY = ('window','alpha','train_games','train_possessions','train_first_date','train_last_date','players','components','largest_component_players','intercept_pp100','bootstrap_repeats','weighted_train_possessions','effective_weighted_possessions','selected_by_validation')
PLAYER = ('player_id','off_possessions','def_possessions','games','component_id','component_players','rapm_off','rapm_def','rapm_net','window','alpha','as_of_exclusive','sample_flag','selected_by_validation')


def require(ok,message):
    if not ok: raise QueryInputError(message)


def token(meta): return json.dumps(registry.cohort_key(meta),ensure_ascii=False,separators=(',',':'))


def choices(service):
    def read(session):
        if not registry.index_path(session.data).is_file(): return []
        entries=registry.load(session.data)['entries']
        return [dict(label=' · '.join(registry.cohort_key(e['cohort'])),value=token(e['cohort'])) for e in entries]
    return service._run(read)[0]


def window_choices(service,cohort):
    key,_=filters(cohort,'PRIMARY','rapm_net',0,0,-1,50,None)
    def read(session):
        entry=next((e for e in registry.load(session.data)['entries'] if registry.cohort_key(e['cohort'])==key),None)
        require(entry is not None,'Cohort not registered.')
        root=registry.safe_root(session.data,entry['run'])
        path=root/'final/final_model_summary.csv'
        require(path.stat().st_size<=1024*1024 and registry.sha(path)==entry['table_hashes']['final/final_model_summary.csv'],'Invalid model summary index reference.')
        import pandas as pd
        windows=pd.read_csv(path,encoding='utf-8-sig',usecols=['window'])['window'].tolist()
        require(len(windows)==len(set(windows)) and all(w in WINDOW_NAMES for w in windows) and entry['primary_window'] in windows,'Invalid published windows.')
        return [dict(label='Validation-selected (primary: '+entry['primary_window']+')',value='PRIMARY')]+[dict(label=w,value=w) for w in windows]
    return service._run(read)[0]


def filters(cohort,window,metric,games,poss,component,top,player):
    require(isinstance(cohort,str) and 0<len(cohort)<=1000,'Select a registered cohort.')
    try: key=json.loads(cohort)
    except ValueError as exc: raise QueryInputError('Invalid cohort selection.') from exc
    require(isinstance(key,list) and len(key)==len(registry.KEYS) and all(isinstance(v,str) and v.strip() for v in key),'Invalid cohort selection.')
    require(window in ('PRIMARY',*WINDOW_NAMES) and metric in METRICS,'Invalid window or metric.')
    require(all(integer(x) and x<=10**12 for x in (games,poss)) and integer(component,-1) and component<=10**9,'Invalid sample filters.')
    require(type(top) is int and top in TOP,'Invalid result limit.')
    if player in (None,''): player=0
    elif isinstance(player,str) and player.isascii() and player.isdecimal() and len(player)<=18: player=int(player)
    require(type(player) is int and 0<=player<10**18,'Invalid FIBA player ID.')
    return tuple(key),player


def validate(entry,summaries,rows):
    require(0<len(summaries)<=len(WINDOW_NAMES) and len(rows)<=MAX_ROWS,'Unexpected model table size.')
    primary=entry['primary_window']; cutoff=entry['as_of_exclusive']; date.fromisoformat(cutoff)
    by={}; grouped={}
    for m in summaries:
        w=m.get('window')
        require(w in WINDOW_NAMES and w not in by and all(k in m for k in SUMMARY),'Invalid model summary schema/window.')
        require(type(m['selected_by_validation']) is bool and m['selected_by_validation']==(w==primary),'Invalid validation-selected window.')
        require(all(integer(m[k],1) for k in ('train_games','train_possessions','players','components','largest_component_players')) and integer(m['bootstrap_repeats']),'Invalid model sample.')
        require(m['train_games']>=5 and m['train_games']<=entry['games'] and m['train_possessions']<=entry['possessions'] and m['largest_component_players']<=m['players'],'Inconsistent training counts.')
        require(m['bootstrap_repeats']==(entry['bootstrap_repeats'] if w==primary else 0),'Invalid bootstrap count.')
        require(all(number(m[k]) for k in ('alpha','intercept_pp100','weighted_train_possessions','effective_weighted_possessions')) and m['alpha']>0 and 0<m['weighted_train_possessions']<=m['train_possessions']+1e-6 and 0<m['effective_weighted_possessions']<=m['train_possessions']+1e-6,'Invalid model weights.')
        require(date.fromisoformat(m['train_first_date'])<=date.fromisoformat(m['train_last_date'])<date.fromisoformat(cutoff),'Invalid training dates.')
        by[w]=m;grouped[w]=[]
    require(primary in by,'Missing validation-selected window.')
    seen=set()
    for r in rows:
        w=r.get('window'); require(w in by and all(k in r for k in PLAYER),'Invalid player rating schema/window.')
        m=by[w]; pid=r['player_id']; o=r['off_possessions']; d=r['def_possessions']; c=r['component_id']
        require(type(pid) is int and pid>0 and integer(c) and integer(r['component_players'],1) and integer(r['games'],1) and integer(o) and integer(d),'Invalid player exposure.')
        require((w,pid) not in seen and o+d>0 and max(o,d)<=m['train_possessions'] and r['games']<=m['train_games'] and r['alpha']==m['alpha'] and r['as_of_exclusive']==cutoff and type(r['selected_by_validation']) is bool and r['selected_by_validation']==(w==primary),'Inconsistent player sample.')
        require(r['sample_flag']==('EXPOSURE_HEURISTIC' if min(o,d)>=100 else 'LOW_EXPOSURE'),'Invalid exposure flag.')
        for k,valid in [('rapm_off',o>0),('rapm_def',d>0),('rapm_net',o>0 and d>0)]:
            require(number(r[k]) if valid else r[k] is None,'Invalid role coefficient.')
        if r['rapm_net'] is not None: require(isclose(r['rapm_off']+r['rapm_def'],r['rapm_net'],abs_tol=1e-7),'Net effect mismatch.')
        seen.add((w,pid));grouped[w].append(r)
    for w,m in by.items():
        rr=grouped[w]; counts=Counter(r['component_id'] for r in rr)
        require(len(rr)==m['players'] and len(counts)==m['components'] and max(counts.values(),default=0)==m['largest_component_players'] and all(counts[r['component_id']]==r['component_players'] for r in rr),'Component/count mismatch.')
        require(sum(r['off_possessions'] for r in rr)==sum(r['def_possessions'] for r in rr)==5*m['train_possessions'],'Exposure totals mismatch.')
    return by,grouped


def read_bundle(session,key,*,reliability=False):
    entries=registry.load(session.data)['entries']
    entry=next((e for e in entries if registry.cohort_key(e['cohort'])==key),None)
    require(entry is not None,'Cohort not registered.')
    root=registry.safe_root(session.data,entry['run'])
    # The existing verifier reads registered CSVs, not the possession facts.
    # Bound these files before invoking it; never accept arbitrary client paths.
    for stage in ('sample','experiment','final'):
        require((root/stage/'manifest.json').stat().st_size<=MAX_BYTES,'Manifest exceeds read limit.')
    _,em,fm,_=registry._manifests(root)
    total=0
    for stage,manifest in [('experiment',em),('final',fm)]:
        for name,count in manifest['rows'].items():
            require(isinstance(name,str) and name.isidentifier() and type(count) is int and 0<=count<=MAX_ROWS,'Publication exceeds bounded table size.')
            total+=(root/stage/(name+'.csv')).stat().st_size
    require(total<=MAX_BYTES,'Publication exceeds bounded CSV size.')
    root=registry.verify(session.data,entry)
    def records(stage,name,columns):
        manifest=fm if stage=='final' else em
        require(name in manifest['rows'],'Missing published diagnostic table.')
        frame=registry._csv(root/stage/(name+'.csv'),manifest['rows'][name])
        require(set(columns)<=set(frame.columns),'Missing required published columns.')
        return json.loads(frame[list(columns)].to_json(orient='records',double_precision=15))
    from .rapm_reliability import MULTI_UNCERTAINTY, multi_diagnostics
    columns=(*PLAYER,*MULTI_UNCERTAINTY) if reliability else PLAYER
    by,groups=validate(entry,records('final','final_model_summary',SUMMARY),records('final','final_player_ratings',columns))
    if reliability:return entry,by,groups,multi_diagnostics(entry,by,groups,records)
    return entry,by,groups


def ranked(rows,metric,games,poss,component,top,player=0):
    counts=Counter(r['component_id'] for r in rows)
    if component==-1 and counts: component=min(counts,key=lambda c:(-counts[c],c))
    if player and any(r['player_id']==player for r in rows): component=next(r['component_id'] for r in rows if r['player_id']==player)
    eligible=[r for r in rows if r['component_id']==component and r['games']>=games and min(r['off_possessions'],r['def_possessions'])>=poss and number(r.get(metric))]
    eligible.sort(key=lambda r:(-r[metric],r['player_id']))
    out=[];previous=None;rank=0
    for i,r in enumerate(eligible,1):
        if previous is None or r[metric]!=previous: rank=i
        previous=r[metric]
        if (player and r['player_id']==player) or (not player and i<=top): out.append((rank,r))
    return component,len(eligible),out


def load(service,cohort,window,metric,games,poss,component,top,player,*,reliability=False):
    key,pid=filters(cohort,window,metric,games,poss,component,top,player)
    bundle=service._run(lambda s:read_bundle(s,key,reliability=reliability))[0]
    entry,by,groups=bundle[:3]
    w=entry['primary_window'] if window=='PRIMARY' else window
    require(w in by,'Window not published for this cohort. Available: '+', '.join(by))
    c,count,rows=ranked(groups[w],metric,games,poss,component,top,pid)
    result=(entry,by,w,c,count,rows)
    return (*result,bundle[3]) if reliability else result
