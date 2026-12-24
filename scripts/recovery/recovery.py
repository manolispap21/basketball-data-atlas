"""Bounded, opt-in recovery pilot using the installed SDV page transport.
Never writes to the original dataset. Private SDV runtime APIs are version-sensitive.
"""
import argparse
import csv
import json
import re
import time
import unicodedata
from collections import Counter
from pathlib import Path
from urllib.parse import quote, urlsplit
from collectors.raw_storage import validate_identity, write_gzip

GAMEPLAY = {'P2','P3','FT','REB','TO','SUBST','FOUL','RFOUL','ASS','ST','BS'}


def clean_code(code):
    return re.sub(r'[^A-Z0-9]', '', unicodedata.normalize('NFKD', code.upper()).encode('ascii','ignore').decode())


def candidates(row, routes):
    cid, gid = row['competition_id'], row['game_id']
    a,b = row['team_a_code'],row['team_b_code']
    old = re.search(r'(?:https://)?(www\.fiba\.basketball|www\.championsleague\.basketball)(/en/[^\s:]+/games/\d+-[^\s:]+)', row['error'])
    prefix = 'https://' + old.group(1) + old.group(2).rsplit('/games/',1)[0] if old else ''
    pairs = list(dict.fromkeys([(clean_code(a),clean_code(b)),(a,b),(clean_code(b),clean_code(a)),(b,a)]))
    bases = [r['base_url'] for r in routes if r['competition_id']==cid]
    if prefix: bases.append(prefix)
    urls = []
    # Prefer independently verified route and normalized team codes.
    for base in dict.fromkeys(bases):
        if urlsplit(base).scheme != 'https' or urlsplit(base).netloc not in {'www.fiba.basketball','www.championsleague.basketball'}:
            raise ValueError('Unapproved route host')
        for x,y in pairs:
            if x and y:
                url = f'{base}/games/{gid}-{quote(x,safe="")}-{quote(y,safe="")}'
                if url not in urls: urls.append(url)
    return urls


def replace_nan(obj, paths, path=''):
    if isinstance(obj, dict): return {k:replace_nan(v,paths,path+'/'+str(k)) for k,v in obj.items()}
    if isinstance(obj, list): return [replace_nan(v,paths,path+'/'+str(i)) for i,v in enumerate(obj)]
    if obj == '$NaN':
        paths.append(path)
        return None
    return obj


def extract(rt, text, gid, url):
    # Only the exact unsupported numeric token is converted to missing. Other tokens fail closed.
    raw={}
    decoder=json.JSONDecoder()
    for key,rx in rt._ANCHORS.items():
        for m in rx.finditer(text):
            try: value,_=decoder.raw_decode(text,m.end())
            except ValueError: continue
            if key=='game' and (not isinstance(value,dict) or value.get('gameId') != gid): continue
            raw[key]=value
            break
    if 'game' not in raw: raise ValueError('NO_MATCHING_GAME_HEADER')
    paths=[]
    raw=replace_nan(raw,paths)
    resolved=rt._resolve(raw,raw)
    return rt._scrub({k:resolved[k] for k in rt._PAGE_KEYS if k in resolved}),paths


def inspect(raw,row):
    cid,gid=int(row['competition_id']),int(row['game_id'])
    validate_identity(raw,cid,gid)
    game=raw['game']
    if game.get('isLive') is True: raise ValueError('GAME_LIVE')
    if game.get('statusCode') not in ('VALID','CLOS'): raise ValueError('GAME_NOT_FINAL')
    for k,col in [('teamAScore','team_a_score'),('teamBScore','team_b_score')]:
        if row.get(col) and float(row[col]) != game.get(k): raise ValueError('SCHEDULE_SCORE_MISMATCH')
    d=raw.get('gameDetails')
    if d is not None and (not isinstance(d,dict) or str(d.get('id'))!=str(gid)):
        raise ValueError('DETAIL_ID_MISMATCH')
    p=raw.get('playByPlay')
    items=p.get('items') if isinstance(p,dict) else None
    if p is not None and not isinstance(p,dict): raise ValueError('BAD_PBP_STRUCTURE')
    events=[]
    if items is not None:
        if not isinstance(items,dict): raise ValueError('BAD_PBP_ITEMS')
        for group in items.values():
            if not isinstance(group,dict) or not isinstance(group.get('items'),list) or any(not isinstance(e,dict) for e in group['items']): raise ValueError('BAD_PBP_PERIOD')
            events.extend(group['items'])
    n=sum(e.get('ac') in GAMEPLAY for e in events)
    status='PBP_PRESENT' if n else ('PBP_NON_GAMEPLAY' if events else ('PBP_EMPTY' if items is not None else 'NO_PBP_FIELD'))
    return {'status':status,'raw_events':len(events),'raw_gameplay_events':n,'has_box':isinstance(d,dict) and bool(d)}


def read(path):
    with path.open(encoding='utf-8-sig',newline='') as f: return list(csv.DictReader(f))


def main(*, plan_name, default_limit, default_max_urls, argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--limit',type=int,default=default_limit)
    p.add_argument('--max-urls',type=int,default=default_max_urls)
    args=p.parse_args(argv)
    if args.limit<1 or not 1<=args.max_urls<=8: p.error('Invalid limit')
    # The recovery plans are local research inputs, never bundled with a
    # source-only release. Fail clearly before loading the network runtime.
    root=Path(__file__).resolve().parent / 'plans'
    try:
        plan=read(root/plan_name)
        routes=read(root/'recovery_routes.csv')
    except FileNotFoundError as exc:
        p.error(f'Missing local recovery input: {exc.filename}. See docs/collection/RECOVERY.md.')
    from sportsdataverse.basketball.fiba_hub import fiba_runtime as rt
    from importlib.metadata import version
    print('sportsdataverse:',version('sportsdataverse'),flush=True)
    for attr in ('_fetch_page','_ANCHORS','_PAGE_KEYS','_resolve','_scrub','_page_url','_rt'):
        if not hasattr(rt,attr): raise RuntimeError(f'Unsupported runtime: missing {attr}')
    tasks=[r for r in plan if r['pilot']=='1'][:args.limit]
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    report=out/'recovery_report.csv'
    if report.exists(): raise FileExistsError(f'Choose a new output directory: {report}')
    fields=['competition_id','game_id','origin','family','original_error','status','url','attempts','raw_events','raw_gameplay_events','has_box','nan_paths','detail']
    counts=Counter()
    with report.open('x',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();f.flush()
        for i,row in enumerate(tasks,1):
            result={k:row[k] for k in ('competition_id','game_id','origin','family')}
            result.update(original_error=row['error'],status='UNRESOLVED',attempts=0)
            logs=[];halt=False
            urls=candidates(row,routes)
            if not urls:
                try: urls=[rt._page_url(int(row['game_id']),int(row['competition_id']))]
                except Exception as e: logs.append(f'URL_LOOKUP: {type(e).__name__}: {e}')
            for url in urls[:args.max_urls]:
                result['attempts']+=1;result['url']=url
                try:
                    response=rt._fetch_page(url,{'RSC':'1'})
                    status=getattr(response,'status_code',None)
                    if status in (401,403,429):
                        halt=True;raise RuntimeError(f'ACCESS_OR_RATE_LIMIT_HTTP_{status}')
                    rt._rt._check_response(response,url)
                    if 'x-component' not in str(response.headers.get('content-type','')).lower(): raise ValueError('NOT_FLIGHT_PAYLOAD')
                    raw,paths=extract(rt,rt._rt._text_body(response,url),int(row['game_id']),url)
                    result.update(inspect(raw,row),nan_paths=json.dumps(paths,ensure_ascii=False))
                    if result['raw_events'] or result['has_box']:
                        # Isolated staging only; never overwrite existing project raw.
                        target=out/'raw'/row['competition_id']/row['game_id']/'raw.json.gz'
                        if target.exists(): raise FileExistsError(str(target))
                        write_gzip(target,json.dumps(raw,ensure_ascii=False,allow_nan=False).encode())
                    logs.append('VERIFIED_HEADER');break
                except Exception as e:
                    result['status']='UNRESOLVED'
                    logs.append(f'{url}: {type(e).__name__}: {str(e)[:400]}')
                    if halt: break
                finally: time.sleep(2)
            result['detail']=' | '.join(logs)
            w.writerow(result);f.flush();counts[result['status']]+=1
            print(f'[{i}/{len(tasks)}] {row["competition_id"]}/{row["game_id"]}: {result["status"]} ({result["attempts"]} URLs)',flush=True)
            if halt:
                print('Stopped on access/rate limit; do not retry immediately.',flush=True);break
    print('Summary:',dict(counts));print('Report:',report)
