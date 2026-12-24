"""Conservation, boundary evidence and uncertainty gates; not ground truth."""
from collections import Counter
import pandas as pd

SIDES = ('A', 'B')
SHOT = {'P2': 2, 'P3': 3, 'FT': 1}
TERMINAL = {'MADE_FIELD_GOAL': {'P2','P3'}, 'MADE_FINAL_FT': {'FT'},
            'DEFENSIVE_REBOUND': {'REB','TREB'}, 'TURNOVER': {'TO','TTO'},
            'JUMP_BALL': {'JS','JB'}}


def equal_ref(actual, expected):
    return bool(pd.notna(expected) and actual == expected)


def validate_possessions(pbp, possessions, ledger, issues, box, period_scores, metadata=None):
    """Audit one game. No reference changes the reconstruction.

    Return game record, team records, period records, possession records.
    FAIL means independent structural or score mismatch. REVIEW_REFERENCE
    means incomplete/inconsistent reference; REVIEW means flagged evidence.
    """
    if pbp.empty:
        return {'status':'SKIP','detail':'NO_PBP'}, [], [], []
    failures=[]; refs=[]
    def check(ok, label):
        if not ok: failures.append(label)
    if (pbp.event_index.duplicated().any() or ledger.event_index.duplicated().any()
            or list(pbp.event_index)!=list(ledger.event_index)):
        raise ValueError('Source/ledger identity or order mismatch')
    if possessions.empty or possessions.possession_id.duplicated().any():
        raise ValueError('Missing or duplicate possessions')
    source={int(r.event_index):r for r in pbp.itertuples(index=False)}
    events={int(r.event_index):r for r in ledger.itertuples(index=False)}
    pp={int(r.possession_id):r for r in possessions.itertuples(index=False)}
    linked={int(k):list(g.itertuples(index=False)) for k,g in ledger.dropna(subset=['possession_id']).groupby('possession_id')}
    check(set(linked)<=set(pp),'UNKNOWN_POSSESSION_ID')
    check(set(issues.possession_id.dropna().astype(int))<=set(pp),'UNKNOWN_ISSUE_POSSESSION_ID')
    check(set(issues.event_index.dropna().astype(int))<=set(source),'UNKNOWN_ISSUE_EVENT_ID')
    check(set(possessions.offense_team_side)<=set(SIDES),'INVALID_OFFENSE_SIDE')
    for i,r in source.items():
        x=events[i]; code=r.action_code; side=r.team_side
        check(x.period_number==r.period_number and (x.action_code==code or (pd.isna(x.action_code) and pd.isna(code))) and (x.team_side==side or (pd.isna(x.team_side) and pd.isna(side))),f'EVENT_IDENTITY:{i}')
        value=SHOT.get(code,0) if code in SHOT and r.made_effective==True else 0
        check((x.points_a,x.points_b)==(value if side=='A' else 0,value if side=='B' else 0),f'POINT_DELTA:{i}')
        if code in SHOT or code in ('TO','TTO'):
            if code=='FT' and x.point_allocation=='TECHNICAL':
                check(pd.isna(x.possession_id),f'TECHNICAL_LINK:{i}')
            else:
                check(pd.notna(x.possession_id) and int(x.possession_id) in pp and pp[int(x.possession_id)].offense_team_side==side,f'OFFENSE_LINK:{i}')
    local_issues=Counter(issues.period_number); unlinked_issues=Counter(issues.loc[issues.possession_id.isna(),'period_number'])
    period_records=[]; poss_records=[]; team_records=[]
    for p,g in possessions.groupby('period_number',sort=False):
        p=int(p); start=600*min(p-1,4)+300*max(p-5,0); end=start+(600 if p<=4 else 300)
        check((g.end_elapsed-g.start_elapsed==g.duration_seconds).all() and (g.duration_seconds>=0).all() and (g.start_elapsed>=start).all() and (g.end_elapsed<=end).all(),f'INTERVAL:{p}')
        check(not (g.start_elapsed.iloc[1:].to_numpy()<g.end_elapsed.iloc[:-1].to_numpy()).any(),f'OVERLAP:{p}')
        same=int(g.offense_team_side.eq(g.offense_team_side.shift()).sum()); a=int(g.offense_team_side.eq('A').sum()); b=int(g.offense_team_side.eq('B').sum())
        tails=int(g.start_reason.eq('EXPECTED_TAIL').sum()); review=int(g.confidence.eq('REVIEW').sum())
        period_records.append(dict(period_number=p,possessions_a=a,possessions_b=b,side_difference=a-b,consecutive_same_side=same,issue_rows=local_issues[p],unlinked_issue_rows=unlinked_issues[p],review_possessions=review,empty_tails=tails,uncovered_seconds=end-start-int(g.duration_seconds.sum()),alternation_alert=abs(a-b)>1 or same>0))
        for r in g.itertuples(index=False):
            pid=int(r.possession_id); ev=linked.get(pid,[]); off=r.offense_team_side; terminal=source.get(int(r.end_boundary_event_index)) if pd.notna(r.end_boundary_event_index) else None
            check(all(x.period_number==p and r.start_elapsed<=x.elapsed_seconds<=r.end_elapsed for x in ev),f'EVENT_INTERVAL:{pid}')
            check(sum(x.points_a+x.points_b for x in ev)==r.points,f'POSSESSION_POINTS:{pid}')
            check(sum(x.action_code in ('P2','P3') for x in ev)==r.field_goal_attempts,f'POSSESSION_FGA:{pid}')
            check(sum(x.action_code=='FT' for x in ev)==r.free_throw_attempts,f'POSSESSION_FTA:{pid}')
            check(sum(x.action_code in ('TO','TTO') for x in ev)==r.turnovers,f'POSSESSION_TO:{pid}')
            check(sum(x.event_role=='REBOUND' and x.team_side==off for x in ev)==r.offensive_rebounds,f'POSSESSION_ORB:{pid}')
            if r.end_reason in TERMINAL:
                valid=terminal is not None and terminal.period_number==p and terminal.action_code in TERMINAL[r.end_reason]
                if valid and r.end_reason in ('MADE_FIELD_GOAL','MADE_FINAL_FT','TURNOVER'):
                    valid=terminal.team_side==off and (r.end_reason=='TURNOVER' or terminal.made_effective==True)
                if valid and r.end_reason=='DEFENSIVE_REBOUND':valid=terminal.team_side in SIDES and terminal.team_side!=off
                check(valid,f'TERMINAL_EVIDENCE:{pid}')
            flagset=set(str(r.flags).split(';')) if pd.notna(r.flags) and r.flags else set()
            check((r.confidence=='REVIEW')==bool(flagset),f'CONFIDENCE_FLAGS:{pid}')
            poss_records.append(dict(period_number=p,possession_id=pid,offense_team_side=off,confidence=r.confidence,flags=r.flags,empty_tail=r.start_reason=='EXPECTED_TAIL',points=r.points,duration_seconds=r.duration_seconds,period_context_review=bool(local_issues[p] or same or abs(a-b)>1),unlinked_period_issue=bool(unlinked_issues[p]),terminal_evidence=r.end_reason in TERMINAL))
    expected={(int(p),s) for p in pbp.period_number.unique() for s in SIDES}
    check(set(possessions.period_number)==set(pbp.period_number),'PERIOD_COVERAGE')
    if period_scores.duplicated(['period_number','team_side']).any() or set(zip(period_scores.period_number,period_scores.team_side))!=expected:
        refs.append('PERIOD_REFERENCE_MISSING_OR_DUPLICATE')
    else:
        for r in period_scores.itertuples(index=False):
            actual=int(ledger.loc[ledger.period_number.eq(r.period_number),f'points_{r.team_side.lower()}'].sum())
            if pd.isna(r.points):refs.append('PERIOD_POINTS_MISSING')
            else:check(actual==r.points,f'PERIOD_SCORE:{r.period_number}:{r.team_side}')
    if len(box)!=2 or set(box.team_side)!=set(SIDES):raise ValueError('Invalid team reference')
    for s in SIDES:
        g=possessions[possessions.offense_team_side.eq(s)]; r=box[box.team_side.eq(s)].iloc[0]; p=pbp[pbp.team_side.eq(s)]; n=len(g); tails=int(g.start_reason.eq('EXPECTED_TAIL').sum()); tech=int(ledger.loc[ledger.point_allocation.eq('TECHNICAL'),f'points_{s.lower()}'].sum()); points=int(g.points.sum())+tech
        vals={'FGA':int(p.action_code.isin(['P2','P3']).sum()),'FGM':int((p.action_code.isin(['P2','P3'])&p.made_effective.eq(True)).sum()),'FTA':int(p.action_code.eq('FT').sum()),'FTM':int((p.action_code.eq('FT')&p.made_effective.eq(True)).sum()),'TO':int(p.action_code.isin(['TO','TTO']).sum())}
        for label,col in [('FGA','fg_attempted'),('FGM','fg_made'),('FTA','ft_attempted'),('FTM','ft_made'),('TO','turnovers')]:
            if not equal_ref(vals[label],r[col]):refs.append(f'{s}_{label}_REFERENCE')
        if pd.isna(r.points):refs.append(f'{s}_POINTS_MISSING')
        else:check(points==r.points,f'GAME_SCORE:{s}')
        estimate=r.fg_attempted-r.reb_offensive+r.turnovers+.44*r.ft_attempted
        team_records.append(dict(team_side=s,candidates=n,without_empty_tails=n-tails,empty_tails=tails,points=points,technical_points=tech,box_estimate=estimate,delta_to_estimate=n-estimate,turnovers_pbp=vals['TO'],turnovers_box=r.turnovers,turnover_difference=vals['TO']-r.turnovers,ppp_including_tails=points/n if n else None,ppp_excluding_tails=points/(n-tails) if n>tails else None))
    if metadata is None or metadata.get('gamePlayByPlayStatusCode')!='VALID':refs.append('PBP_METADATA_NOT_VALID')
    status='FAIL' if failures else 'REVIEW_REFERENCE' if refs else 'REVIEW' if len(issues) or any(r['alternation_alert'] for r in period_records) else 'STRUCTURAL_PASS'
    for r in poss_records:
        r['reference_review']=bool(refs);r['structural_fail']=bool(failures)
        r['conservative_candidate']=not (r['reference_review'] or r['structural_fail'] or r['period_context_review'] or r['confidence']!='SUPPORTED')
    return dict(status=status,detail=';'.join(dict.fromkeys(failures+refs)),candidates=len(possessions),review_possessions=int(possessions.confidence.eq('REVIEW').sum()),issue_rows=len(issues),alternation_alert_periods=sum(r['alternation_alert'] for r in period_records),reference_review=bool(refs)),team_records,period_records,poss_records
