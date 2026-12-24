"""Offline unified player scouting report from published analytics (3.8D)."""
import argparse
import hashlib
import html
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from .player_similarity import read_bundle, compare, FEATURES, require

# No aggregation of team-specific rows or mixing of sample definitions.
SOURCES = {
    'onoff': [('onoff_competition_stats', 'player_id')],
    'lineups': [('lineup_competition_stats', 'lineup')],
    'oncourt': [('oncourt_player_competition_stats', 'player_id')],
    'rotation': [('rotation_competition_stats', 'player_id'),
                 ('clutch_player_shooting_competition_stats', 'player_id'),
                 ('clutch_competition_stats', 'clutch')],
    'shots': [('shot_profile_competition_stats', 'shot')],
    'playmaking': [('playmaking_competition_stats', 'player_id'),
                   ('assist_network_competition_stats', 'edge')],
    'game_flow': [('game_flow_foul_competition_stats', 'player_id')],
    'opponents': [('opponent_player_competition_stats', 'player_id'),
                  ('onoff_shooting_competition_stats', 'player_id'),
                  ('opponent_coexistence_competition_stats', 'defender_player_id'),
                  ('opponent_position_onoff_competition_stats', 'defender_player_id')],
    'rapm': [('rapm_player_ratings', 'player_id')],
}
LABELS = {'estimated_usg_pct':'Usage (est.)','three_point_attempt_rate_pct':'3PA rate',
          'ft_attempt_rate_pct':'FT rate','estimated_ast_pct':'AST% (est.)',
          'estimated_oreb_pct':'OREB% (est.)','estimated_dreb_pct':'DREB% (est.)',
          'points_per40':'PTS/40','ts_pct':'TS%','assists_per40':'AST/40',
          'reb_total_per40':'REB/40','steals_per40':'STL/40','blocks_per40':'BLK/40',
          'tov_pct':'Low TOV%'}


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def records(frame):
    # pandas JSON writer converts NaN/NA to null, independent of pandas dtype.
    return json.loads(frame.to_json(orient='records', double_precision=15))


def read_table(root, manifest, name, comp=None):
    entry=manifest['tables'][name]; filename=name+'.csv'
    require(entry.get('file')==filename or filename in entry.get('files', []),'INVALID_TABLE_PATH:'+name)
    path=root/filename
    # Some published empty optional tables contain no columns.
    try: df=pd.read_csv(path, encoding='utf-8-sig', low_memory=False)
    except pd.errors.EmptyDataError:
        require(entry['rows']==0,'EMPTY_TABLE:'+name); df=pd.DataFrame()
    require(len(df)==entry['rows'],'ROW_COUNT_MISMATCH:'+name)
    if comp is not None and not df.empty and 'competition_id' in df:
        require(df.competition_id.eq(comp).all(),'COMPETITION_MISMATCH:'+name)
    return df


def player_rows(df, selector, pid):
    if df.empty: return df
    if selector=='shot':
        mask=df.kind.eq('SHOOTER') & df.direction.eq('OFF') & pd.to_numeric(df.group,errors='coerce').eq(pid)
    elif selector=='clutch':
        mask=df.kind.str.lower().eq('player') & pd.to_numeric(df.group,errors='coerce').eq(pid)
    elif selector=='lineup':
        mask=df.players.map(lambda x: pid in json.loads(x) if pd.notna(x) else False).astype(bool)
    elif selector=='edge':
        mask=df.passer_id.eq(pid)|df.receiver_id.eq(pid)
    else: mask=df[selector].eq(pid)
    return df[mask].copy()


def section(status, rows=None, **kw):
    return dict(status=status, rows=[] if rows is None else records(rows), **kw)


def optional_sections(data, comp, pid, scouting_manifest, allow_diagnostic=False):
    root=data/'analytics'; out={}
    strength=root/'schedule_strength'/'csv'/'competitions'/str(comp)
    name='strength_player_adjustments'
    if not (strength/'manifest.json').exists(): out[name]=section('NOT_PUBLISHED')
    else:
        m=json.loads((strength/'manifest.json').read_text(encoding='utf-8'))
        require(m.get('schema_version')=='1.0' and m.get('competition_id')==comp and m.get('analytics_type')=='retrospective_schedule_strength','INVALID_STRENGTH_MANIFEST')
        if m.get('player_policy')!=scouting_manifest['policy'] or m.get('competition_metadata')!=scouting_manifest['competition_metadata']:
            out[name]=section('INCOMPATIBLE_SCOUTING_POLICY_OR_METADATA')
        else:
            df=player_rows(read_table(strength,m,name,comp),'player_id',pid)
            require(len(df)<=1,'DUPLICATE_STRENGTH_PLAYER')
            out[name]=section('AVAILABLE' if len(df) else 'NO_PLAYER_ROWS',df,source=str(strength),manifest_sha256=digest(strength/'manifest.json'),method=m['source'],policy=m['policy'])
    for engine,tables in SOURCES.items():
        base=root/engine/'full'; loc=base/'parquet'/'competitions'/str(comp)
        csv=base/'csv'/'competitions'/str(comp)
        if not (loc/'manifest.json').exists() and (csv/'manifest.json').exists(): loc=csv
        if not (loc/'manifest.json').exists():
            for name,_ in tables:out[name]=section('NOT_PUBLISHED')
            continue
        m=json.loads((loc/'manifest.json').read_text(encoding='utf-8'))
        require(m.get('schema_version')=='1.0' and m.get('competition_id')==comp and m.get('analytics_type')==engine and m.get('box_only') is False,'INVALID_ANALYTICS_MANIFEST:'+engine)
        diagnostic=m.get('reconstruction_source')!='parquet'
        if diagnostic and not allow_diagnostic:
            for name,_ in tables:out[name]=section('DIAGNOSTIC_SOURCE_NOT_ENABLED')
            continue
        for name,selector in tables:
            df=player_rows(read_table(loc,m,name,comp),selector,pid)
            if not df.empty and engine!='rapm':require('competition_id' in df,'MISSING_COMPETITION_ID:'+name)
            if engine=='rapm': require(len(df)<=1,'DUPLICATE_COMPETITION_RAPM_PLAYER')
            out[name]=section('AVAILABLE' if len(df) else 'NO_PLAYER_ROWS',df,source=str(loc),manifest_sha256=digest(loc/'manifest.json'),method=m.get('reconstruction_source'),diagnostic=diagnostic,interpretation='Coexistence on court, not a direct defensive matchup.' if name in ('opponent_coexistence_competition_stats','opponent_position_onoff_competition_stats') else None)
    return out


def multi_rapm(path, pid, meta):
    if path is None:return section('NOT_REQUESTED')
    path=Path(path); m=json.loads((path/'manifest.json').read_text(encoding='utf-8'))
    require(m.get('schema_version')=='1.0' and m.get('selection')=='FROZEN_VALIDATION_ONLY','INVALID_FINAL_RAPM_MANIFEST')
    cohort=m['cohort']; keys=('gender','age','type','discipline','official')
    if not all(isinstance(cohort.get(k),str) and cohort[k] and cohort[k]==meta.get(k) for k in keys):
        return section('INCOMPATIBLE_COHORT')
    df=pd.read_csv(path/'final_player_ratings.csv',encoding='utf-8-sig',low_memory=False)
    require(len(df)==m['rows']['final_player_ratings'] and not df.duplicated(['player_id','window']).any(),'INVALID_FINAL_RAPM_ROWS')
    require(df.as_of_exclusive.eq(m['as_of_exclusive']).all(),'RAPM_DATE_MISMATCH')
    df=df[df.player_id.eq(pid)].copy()
    return section('AVAILABLE' if len(df) else 'NO_PLAYER_ROWS',df,source=str(path),manifest_sha256=digest(path/'manifest.json'),cohort=cohort,as_of_exclusive=m['as_of_exclusive'],primary_window=m['primary_window'],method='retrospective_multi_competition_not_as_of_tournament')


def radar_rows(ranks, pid, scope):
    rows=[]
    for chart,metrics in FEATURES.items():
        for order,metric in enumerate(metrics):
            q=ranks[ranks.player_id.eq(pid)&ranks.scope.eq(scope)&ranks.metric.eq(metric)]
            require(len(q)==1,'MISSING_RADAR_METRIC:'+metric)
            r=q.iloc[0]; eligible=r.status=='ELIGIBLE'
            if eligible:require(pd.notna(r.percentile) and 0<=r.percentile<=100,'INVALID_RADAR_PERCENTILE')
            rows.append(dict(chart=chart,axis_order=order,metric=metric,label=LABELS[metric],scope=scope,peer_group=r.get('peer_group'),value=r.value,peer_count=r.peer_count,direction=r.get('direction'),status=r.status,percentile=r.percentile if eligible else None))
    return pd.DataFrame(rows)


def radar_svg(frame, title):
    """Draw axes and available points. Never close a polygon across missing axes."""
    rows=records(frame.sort_values('axis_order')); n=len(rows); cx=200;cy=185;radius=118
    def point(i,v):
        a=-math.pi/2+2*math.pi*i/n
        return cx+radius*v/100*math.cos(a),cy+radius*v/100*math.sin(a)
    def coords(v):return ' '.join(f'{x:.2f},{y:.2f}' for x,y in (point(i,v) for i in range(n)))
    esc=html.escape; parts=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 380" role="img" aria-label="{esc(title,quote=True)}">',f'<title>{esc(title)}</title>','<rect width="400" height="380" fill="#fff" rx="8"/>']
    for level in (25,50,75,100):parts.append(f'<polygon points="{coords(level)}" fill="none" stroke="#cbd5e1"/>')
    for i,r in enumerate(rows):
        x,y=point(i,100);lx,ly=point(i,125)
        anchor='middle'
        val=r['percentile']; suffix='N/A' if val is None else f'{val:.0f}'
        parts.append(f'<line x1="{cx}" y1="{cy}" x2="{x:.2f}" y2="{y:.2f}" stroke="#cbd5e1"/>')
        parts.append(f'<text x="{lx:.2f}" y="{ly:.2f}" text-anchor="{anchor}" font-size="11" fill="#334155">{esc(r["label"])}</text><text x="{lx:.2f}" y="{ly+13:.2f}" text-anchor="middle" font-size="11" fill="#475569">{suffix}</text>')
    if all(r['percentile'] is not None for r in rows):
        pts=' '.join(f'{x:.2f},{y:.2f}' for x,y in (point(i,r['percentile']) for i,r in enumerate(rows)))
        parts.append(f'<polygon class="complete-profile" points="{pts}" fill="#2563eb" fill-opacity=".16" stroke="#2563eb" stroke-width="2"/>')
    for i,r in enumerate(rows):
        if r['percentile'] is not None:
            x,y=point(i,r['percentile']);parts.append(f'<circle class="observed-point" cx="{x:.2f}" cy="{y:.2f}" r="4" fill="#2563eb"/>')
    parts.append('</svg>');return ''.join(parts)


def render_html(report, radars):
    esc=lambda x:html.escape(str(x),quote=True)
    def fmt(x):return '—' if x is None else f'{x:.3f}'.rstrip('0').rstrip('.') if isinstance(x,float) else str(x)
    def table(rows, columns=None):
        if not rows:return '<p>No player rows.</p>'
        columns=list(rows[0]) if columns is None else columns
        return '<div class="scroll"><table><thead><tr>'+''.join('<th>'+esc(c)+'</th>' for c in columns)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+esc(fmt(r.get(c)))+'</td>' for c in columns)+'</tr>' for r in rows)+'</tbody></table></div>'
    p=report['player'];name=f"{p.get('first_name') or ''} {p.get('last_name') or ''}".strip();meta=report['competition_metadata']
    head=f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(name)} scouting profile</title><style>body{{font:15px system-ui;color:#17233a;background:#f4f6fa;margin:0}}main{{max-width:1080px;margin:auto;padding:24px}}section,details{{background:white;border:1px solid #dce3ed;border-radius:10px;padding:16px;margin:12px 0}}h1,h2,h3{{margin:0 0 12px}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px}}svg{{width:100%;max-width:400px}}.scroll{{overflow:auto;max-height:420px}}table{{border-collapse:collapse;font-size:13px;width:100%}}td,th{{border-bottom:1px solid #e2e8f0;text-align:left;padding:7px;white-space:nowrap}}th{{background:#eef2f8;position:sticky;top:0}}summary{{cursor:pointer;font-weight:600}}.note{{color:#475569}}@media print{{.scroll{{max-height:none;overflow:visible}}}}</style><main><h1>{esc(name)}</h1><p>{esc(meta.get("name"))} · {esc(meta.get("season"))} · ID {esc(p["player_id"])}</p>'
    intro='<section><h2>Participation & shooting</h2>'+table([p],['base_status','position_family','games_played','minutes','points_per40','ts_pct','relative_ts_percentage_points','true_shooting_added_points'])+'<p class="note">Raw metrics can be present even when ineligible for rankings. See individual status fields in the full profile.</p></section>'
    body='<section><h2>Radar profiles</h2><p class="note">Percentiles within '+esc(report['radar_scope'])+'. N/A is missing or ineligible, never zero. Role axes describe usage/style, not quality; estimated rates are not observed on-court rates.</p><div class="grid">'+''.join('<div><h3>'+esc(k.title())+'</h3>'+v+'</div>' for k,v in radars.items())+'</div>'+table(report['radar'],['chart','label','value','peer_count','percentile','status'])+'</section>'
    body+='<section><h2>Data availability</h2>'+table([{'section':k,'status':s['status'],'rows':len(s['rows'])} for k,s in report['sections'].items()])+'</section>'
    for k,s in report['sections'].items():
        body+='<details><summary>'+esc(k.replace('_',' '))+' — '+esc(s['status'])+'</summary><p class="note">'+esc(s.get('method',''))+' '+esc(s.get('interpretation') or '')+'</p>'+table(s['rows'])+'</details>'
    body+='<details><summary>Full box-score scouting profile</summary>'+table([p])+'</details><p class="note">All results are retrospective. Samples, team splits and model windows are not interchangeable. No composite player grade.</p>'
    return head+intro+body+'</main></html>'


def run(data,comp,pid,scope='COMPETITION',multi_path=None,allow_diagnostic=False,top=10):
    data=Path(data);root=data/'analytics'/'scouting'/'csv'/'competitions';m,a,r=read_bundle(root,comp)
    q=a[a.player_id.eq(pid)];require(len(q)==1,'TARGET_PLAYER_NOT_FOUND');p=records(q)[0]
    rank_source=r if scope=='COMPETITION' else read_table(root/str(comp),m,'scouting_player_percentiles',comp)
    eligible=rank_source[rank_source.player_id.eq(pid)&rank_source.scope.eq(scope)&rank_source.status.eq('ELIGIBLE')]
    require(eligible.percentile.between(0,100).all() and eligible.peer_count.ge(m['policy']['min_peers']).all(),'INVALID_RADAR_PEERS')
    rr=radar_rows(rank_source,pid,scope);sections=optional_sections(data,comp,pid,m,allow_diagnostic)
    sections['multi_competition_rapm']=multi_rapm(multi_path,pid,m['competition_metadata'])
    for mode in FEATURES:
        try:
            x,_,query=compare({comp:(m,a,r)},comp,pid,mode,'family',top,.8)
            sections['similarity_'+mode]=section('AVAILABLE' if len(x) else 'NO_MATCHES',x,method='competition_only_family_percentile_distance',query=query)
        except ValueError as exc:
            if not str(exc).startswith('TARGET_'):raise
            sections['similarity_'+mode]=section('TARGET_INELIGIBLE',reason=str(exc))
    report=dict(schema_version='1.0',competition_id=comp,player_id=pid,player=p,competition_metadata=m['competition_metadata'],policy=m['policy'],radar_scope=scope,radar=records(rr),sections=sections)
    svgs={k:radar_svg(rr[rr.chart.eq(k)],k.title()+' percentile radar') for k in FEATURES}
    target=data/'analytics'/'scouting_profiles'/'players'/str(comp)/str(pid)/scope.lower();target.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=target) as tmp:
        stage=Path(tmp);(stage/'scouting_profile.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
        rr.to_csv(stage/'radar_percentiles.csv',index=False,encoding='utf-8-sig')
        for k,v in svgs.items():(stage/(k+'_radar.svg')).write_text(v,encoding='utf-8')
        (stage/'scouting_profile.html').write_text(render_html(report,svgs),encoding='utf-8')
        manifest=dict(schema_version='1.0',analytics_type='unified_scouting_profile',competition_id=comp,player_id=pid,created_utc=datetime.now(timezone.utc).isoformat(),scouting_manifest_sha256=digest(root/str(comp)/'manifest.json'),radar_scope=scope,allow_diagnostic=allow_diagnostic,top=top,files={f.name:digest(f) for f in stage.iterdir()})
        (stage/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8');(target/'manifest.json').unlink(missing_ok=True)
        for f in stage.iterdir():
            if f.name!='manifest.json':f.replace(target/f.name)
        (stage/'manifest.json').replace(target/'manifest.json')
    print('Player:',p['first_name'],p['last_name'],'|',p['base_status']);print('Radar axes:',int(rr.status.eq('ELIGIBLE').sum()),'/',len(rr))
    for k,v in sections.items():print(k,':',v['status'],'|',len(v['rows']),'rows')
    print('Output:',target);return report


def main():
    from config import DATA_DIR
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('competition_id',type=int);p.add_argument('player_id',type=int);p.add_argument('--data-dir',type=Path,default=DATA_DIR);p.add_argument('--scope',choices=('COMPETITION','POSITION_FAMILY','POSITION_EXACT'),default='COMPETITION');p.add_argument('--multi-rapm',type=Path);p.add_argument('--allow-diagnostic',action='store_true');p.add_argument('--top',type=int,default=10)
    a=p.parse_args();require(a.top>=1,'INVALID_TOP');run(a.data_dir,a.competition_id,a.player_id,a.scope,a.multi_rapm,a.allow_diagnostic,a.top)

if __name__=='__main__':main()
