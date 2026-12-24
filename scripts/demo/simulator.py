"""Generate original, deterministic 5v5 game-page-shaped payloads.

All players, teams, games, events and numbers are fictitious. A single event
ledger supplies points, shooting, minutes, plus/minus and other box counts.
No source payload, real game or network access is used.
"""
from collections import Counter
from datetime import datetime, timezone, timedelta
from itertools import combinations
import math
import random

COMPETITION_ID = 2_000_000_001
TEAM_IDS = tuple(2_000_000_100 + i for i in range(4))
TEAM_NAMES = ('Demo Harbor Comets', 'Demo Summit Owls', 'Demo Cedar Foxes', 'Demo Aurora Waves')
TEAM_CODES = ('DHC', 'DSO', 'DCF', 'DAW')
POSITIONS = ('PG', 'SG', 'SF', 'PF', 'C', 'PG', 'SG', 'SF', 'PF', 'C', 'G', 'F')
# All names are invented for the demo, with no correspondence to any roster.
FIRST = (
    ('Ari', 'Niko', 'Milo', 'Leo', 'Tavi', 'Kian', 'Rami', 'Dario', 'Ivo', 'Sami', 'Luca', 'Eli'),
    ('Theo', 'Dane', 'Nils', 'Ruben', 'Otis', 'Jaro', 'Sven', 'Remy', 'Jules', 'Alec', 'Dion', 'Rafi'),
    ('Emil', 'Kai', 'Noel', 'Marek', 'Tomas', 'Ciro', 'Oren', 'Evan', 'Lior', 'Enzo', 'Nuri', 'Alden'),
    ('Jalen', 'Timo', 'Ira', 'Kobi', 'Mika', 'Ayo', 'Silas', 'Bryn', 'Rian', 'Tari', 'Leon', 'Ilan'),
)
LAST = (
    ('Northvale', 'Westren', 'Oakmere', 'Kellor', 'Ravenholt', 'Daleson', 'Marroway', 'Havenford', 'Crestlin', 'Vandell', 'Fennwick', 'Brightonell'),
    ('Ridgeway', 'Avenrow', 'Stonewick', 'Fernell', 'Bexmere', 'Wyncrest', 'Glenver', 'Dunhollow', 'Pinewell', 'Asterlyn', 'Reedmont', 'Halvorn'),
    ('Brookmere', 'Valecrest', 'Fairwyn', 'Lennford', 'Groveley', 'Everset', 'Calderin', 'Rowenell', 'Ashmere', 'Dunvale', 'Thornell', 'Linholt'),
    ('Ashfield', 'Silverden', 'Ardenlow', 'Frostmere', 'Brackenor', 'Corvellan', 'Hallowren', 'Westermere', 'Larkfall', 'Elmcrest', 'Waverlin', 'Sunmere'),
)
COUNT_KEYS = ('PTS', 'FG2M', 'FG2A', 'FG3M', 'FG3A', 'FTM', 'FTA',
              'OR', 'DR', 'AS', 'ST', 'BS', 'BSR', 'TO', 'PF', 'FD', 'FGIM', 'FGIA')
SLOTS = ((0, 5, 10), (1, 6), (2, 7, 11), (3, 8), (4, 9))


def team(i):
    return {'organisationId': TEAM_IDS[i], 'teamId': TEAM_IDS[i] + 10,
            'officialName': TEAM_NAMES[i], 'code': TEAM_CODES[i]}


def roster(i):
    return [{'personId': 2_000_001_000 + i * 100 + j,
             'firstName': FIRST[i][j], 'lastName': LAST[i][j],
             'uniformNumber': j + 4, 'position': POSITIONS[j],
             'isCaptain': j == 0}
            for j in range(12)]


def other(side):
    return 'B' if side == 'A' else 'A'


def clock(seconds):
    return f'{seconds // 60}:{seconds % 60:02d}'


def totals(counts):
    v = {k: counts[k] for k in COUNT_KEYS}
    v.update(FGM=v['FG2M'] + v['FG3M'], FGA=v['FG2A'] + v['FG3A'], REB=v['OR'] + v['DR'])
    for prefix in ('FG', 'FG2', 'FG3', 'FT', 'FGI'):
        m, a = v[prefix + 'M'], v[prefix + 'A']
        v[prefix + 'P'] = round(100 * m / a, 2) if a else None
    v['EFF'] = v['PTS'] + v['REB'] + v['AS'] + v['ST'] + v['BS'] - (v['FGA'] - v['FGM']) - (v['FTA'] - v['FTM']) - v['TO']
    return v


class Game:
    def __init__(self, team_a, team_b, game_id, played, seed, profile_seed):
        self.rng = random.Random(seed)
        self.game_id, self.played = game_id, played
        self.teams = {'A': team(team_a), 'B': team(team_b)}
        self.rosters = {'A': roster(team_a), 'B': roster(team_b)}
        self.players = {p['personId']: p for rr in self.rosters.values() for p in rr}
        self.ids = {s: [p['personId'] for p in rr] for s, rr in self.rosters.items()}
        self.counts = {pid: Counter() for pid in self.players}
        self.seconds, self.pm = Counter(), Counter()
        self.scores = {'A': 0, 'B': 0}
        self.starters = {s: set(ids[:5]) for s, ids in self.ids.items()}
        self.on = {s: list(ids[:5]) for s, ids in self.ids.items()}
        self.period_rows = {'A': [], 'B': []}
        self.seq, self.period, self.length = 0, 0, 600
        self.pbp = {}
        self.truth_possessions = Counter()
        self.second_chance = Counter()
        self.lead = Counter()
        self.run = Counter()
        self.run_side, self.run_value = None, 0
        self.last_leader, self.lead_changes, self.ties = None, 0, 0
        self.period_fouls = Counter()
        self.traits = {}
        for s, ids in self.ids.items():
            for j, pid in enumerate(ids):
                slot = j % 5
                if j == 10: slot = 0
                if j == 11: slot = 2
                profile=random.Random(profile_seed ^ pid)
                self.traits[pid] = dict(
                    usage=([1.25, 1.65, 1.25, .95, .95][slot]) * profile.uniform(.70, 1.30) * (1 if j < 5 else .79),
                    p3=[.39, .50, .42, .25, .10][slot],
                    make2=[.49, .49, .53, .56, .61][slot] + profile.uniform(-.055, .055),
                    make3=[.35, .39, .36, .34, .27][slot] + profile.uniform(-.055, .055),
                    ft=[.83, .84, .77, .74, .67][slot] + profile.uniform(-.055, .055),
                    reb=[.70, .75, 1.02, 1.35, 1.65][slot],
                    passw=[2.5, 1.55, 1.1, .7, .55][slot],
                    block=[.15, .20, .55, 1.1, 2.1][slot])
        self.quality = {s: ((t-1.5)*.008) for s,t in [('A',team_a),('B',team_b)]}

    def choose(self, side, metric='usage', exclude=(), eligible=None):
        ids = [p for p in self.on[side] if p not in exclude and (eligible is None or eligible(p))]
        return self.rng.choices(ids, weights=[self.traits[p][metric] for p in ids], k=1)[0] if ids else None

    def emit(self, code, at, side=None, pid=None, p2=None, desc='', **extra):
        if pid is not None and pid not in self.on[side] and code != 'SUBST':
            raise ValueError(f'Off-court actor: {code} {pid}')
        if not 0 <= at <= self.length:
            raise ValueError('Invalid event time')
        rows = self.pbp[self.label]['items']
        remaining = self.length - at
        if rows and int(rows[-1]['Time'].split(':')[0])*60 + int(rows[-1]['Time'].split(':')[1]) < remaining:
            raise ValueError('Clock reversal in simulator')
        self.seq += 1
        e = dict(Id=str(self.seq), order=self.seq, Time=clock(remaining), GT=self.seq*1000,
                 ac=code, act=code, txt=desc, SA=self.scores['A'], SB=self.scores['B'])
        if side is not None: e['oId'] = self.teams[side]['organisationId']
        if pid is not None: e['pId'] = pid
        if p2 is not None: e['p2Id'] = p2
        e.update(extra)
        rows.append(e)

    def advance(self, seconds):
        for s in 'AB':
            if len(set(self.on[s])) != 5: raise ValueError('Invalid on-court lineup')
            for p in self.on[s]: self.seconds[p] += seconds

    def score(self, side, pid, value, second=False):
        self.counts[pid]['PTS'] += value
        self.scores[side] += value
        if second: self.second_chance[side] += value
        for p in self.on[side]: self.pm[p] += value
        for p in self.on[other(side)]: self.pm[p] -= value
        margin = self.scores['A'] - self.scores['B']
        leader = 'A' if margin > 0 else 'B' if margin < 0 else None
        if leader is None: self.ties += 1
        elif self.last_leader is not None and leader != self.last_leader: self.lead_changes += 1
        if leader is not None: self.last_leader = leader
        if leader: self.lead[leader] = max(self.lead[leader], abs(margin))
        if self.run_side == side: self.run_value += value
        else: self.run_side, self.run_value = side, value
        self.run[side] = max(self.run[side], self.run_value)

    def change(self, side, slot, at):
        old = self.on[side][slot]
        options = [self.ids[side][j] for j in SLOTS[slot] if self.ids[side][j] != old]
        # Prefer the starter after resting; alternate the two reserve options
        # on slots with three players, preserving every player's original role.
        if old != self.ids[side][SLOTS[slot][0]]:
            new = self.ids[side][SLOTS[slot][0]]
        else:
            new = self.rng.choice(options)
        self.emit('SUBST', at, side, new, old, 'substitution in', **{'in': 'IN'})
        self.on[side][slot] = new

    def shot_location(self, value, pid):
        if value == 3:
            if self.rng.random() < .24:
                x = self.rng.choice((-1,1))*self.rng.uniform(6.88, 7.28)
                y = self.rng.uniform(.9, 2.8)
                zone = 'outside left' if x < 0 else 'outside right'
            else:
                while True:
                    a = self.rng.uniform(.35, math.pi-.35)
                    radius = self.rng.uniform(6.95, 8.0)
                    x, y = radius*math.cos(a), 1.575 + radius*math.sin(a)
                    if abs(x) < 7.3: break
                zone = 'outside left wing' if x < -2 else 'outside right wing' if x > 2 else 'outside center'
            style='jump shot'
        else:
            near = self.rng.random() < (.70 if self.players[pid]['position'] in ('PF','C') else .48)
            if near:
                a=self.rng.uniform(0,2*math.pi); r=self.rng.uniform(.25,1.35)
                x,y=r*math.cos(a),1.575+r*math.sin(a)
                zone='under the basket';style=self.rng.choice(('layup','layup','dunk'))
            elif self.rng.random()<.58:
                x,y=self.rng.uniform(-2.2,2.2),self.rng.uniform(2.9,5.5)
                zone='inside paint';style=self.rng.choice(('floater','jump shot','hook'))
            else:
                while True:
                    x,y=self.rng.uniform(-5.4,5.4),self.rng.uniform(2.3,7.3)
                    if math.hypot(x,y-1.575)<6.25 and (abs(x)>2.6 or y>6): break
                zone='inside left wing' if x<0 else 'inside right wing';style='jump shot'
        return round(140+x/(15/280),3), round(y/(15/280),3), zone, style

    def field_goal(self, side, pid, value, made, at, location, second=False):
        x,y,zone,style=location; c=self.counts[pid]
        c[f'FG{value}A'] += 1
        if made: c[f'FG{value}M'] += 1; self.score(side,pid,value,second)
        if value == 2 and zone in ('under the basket','inside paint'):
            c['FGIA'] += 1; c['FGIM'] += int(made)
        self.emit(f'P{value}',at,side,pid,desc=f'{value}PtsFG {zone}, {style}',made=made,pts=value,x=x,y=y)
        if made and self.rng.random() < (.68 if value==3 else .57):
            ast=self.choose(side,'passw',exclude=(pid,));self.counts[ast]['AS'] += 1
            self.emit('ASS',at,side,ast,pid,'assist')

    def attempt(self, side):
        pid=self.choose(side)
        trait=self.traits[pid]; value=3 if self.rng.random()<trait['p3'] else 2
        loc=self.shot_location(value,pid)
        adjust = .035 if loc[2]=='under the basket' else -.025 if value==2 and loc[2]!='inside paint' else 0
        made=self.rng.random()<trait[f'make{value}']+adjust+self.quality[side]
        return pid,value,made,loc

    def rebound(self, side, at, offensive):
        pid=self.choose(side,'reb'); self.counts[pid]['OR' if offensive else 'DR']+=1
        self.emit('REB',at,side,pid,desc='offensive rebound' if offensive else 'defensive rebound')

    def block(self, side, shooter, value, at):
        if self.rng.random()<(.095 if value==2 else .025):
            opp=other(side);pid=self.choose(opp,'block');self.counts[pid]['BS']+=1;self.counts[shooter]['BSR']+=1
            self.emit('BS',at,opp,pid,shooter,'blocked shot')

    def possession(self, side, start, end, last=False):
        self.truth_possessions[side]+=1
        opp=other(side);fouler=self.choose(opp,'reb',eligible=lambda p:self.counts[p]['PF']<4)
        r=self.rng.random()
        if not last and r<.14:
            pid=self.choose(side,'passw');self.counts[pid]['TO']+=1
            steal=self.rng.random()<.58
            self.emit('TO',end,side,pid,desc='bad pass' if steal else 'out of bounds')
            if steal:
                p=self.choose(opp,'passw');self.counts[p]['ST']+=1;self.emit('ST',end,opp,p,pid,'steal')
            return
        if not last and r<.29 and fouler is not None:
            pid=self.choose(side); n=3 if self.rng.random()<.06 else 2
            self.period_fouls[opp]+=1; self.counts[fouler]['PF']+=1;self.counts[pid]['FD']+=1
            self.emit('FOUL',end,opp,fouler,pid,f'personal foul, {n} free throws awarded')
            self.emit('RFOUL',end,side,pid,fouler,'foul drawn')
            for k in range(1,n+1):
                made=self.rng.random()<self.traits[pid]['ft'];c=self.counts[pid];c['FTA']+=1
                if made: c['FTM']+=1; self.score(side,pid,1)
                self.emit('FT',end,side,pid,desc=f'{k} of {n} free throw',made=made,pts=1)
            if not made: self.rebound(opp,end,False)
            return
        # Occasional non-shooting foul before the shot, without granting bonus
        # shots before the quarter's team-foul limit. No simulated foul-outs.
        if not last and fouler is not None and self.period_fouls[opp]<4 and self.rng.random()<.065:
            pid=self.choose(side);at=start+max(1,(end-start)//3)
            self.period_fouls[opp]+=1;self.counts[fouler]['PF']+=1;self.counts[pid]['FD']+=1
            self.emit('FOUL',at,opp,fouler,pid,'personal foul')
            self.emit('RFOUL',at,side,pid,fouler,'foul drawn')
        pid,value,made,loc=self.attempt(side)
        follow=not last and not made and end-start>=12 and self.rng.random()<.26
        at=end-self.rng.randint(4,7) if follow else end
        self.field_goal(side,pid,value,made,at,loc)
        if made: return
        self.block(side,pid,value,at)
        if follow:
            self.rebound(side,min(at+1,end),True)
            pid,value,made,loc=self.attempt(side)
            self.field_goal(side,pid,value,made,end,loc,True)
            if not made: self.block(side,pid,value,end);self.rebound(opp,end,False)
        elif not last:
            self.rebound(opp,end,False)

    def play_period(self, number):
        self.period=number;self.length=600 if number<=4 else 300
        self.label=f'Q{number}' if number<=4 else f'OT{number-4}'
        self.pbp[self.label]={'items':[]}
        self.period_fouls=Counter()
        before=self.scores.copy(); first_half={}
        self.emit('STARTP',0,desc='start period')
        # Explicit first possession award avoids an inferred start side. The
        # synthetic schedule alternates the opening team across quarters.
        side='A' if number%2 else 'B'
        self.emit('JB' if number==1 else 'JS',0,side,
                  self.choose(side,'reb') if number==1 else None,
                  desc='jump ball won' if number==1 else 'alternating possession gained')
        n=self.rng.randint(35,40) if number<=4 else self.rng.randint(17,20)
        # Exact period duration; randomized 8–24 second possession lengths.
        durations=[self.rng.randint(11,21) for _ in range(n)]
        delta=self.length-sum(durations)
        while delta:
            j=self.rng.randrange(n);step=1 if delta>0 else -1
            if 8<=durations[j]+step<=24:durations[j]+=step;delta-=step
        # Stagger the reserve stints by group and team; each slot exits and
        # returns once. Starter workloads are usually about 24–32 minutes.
        # All five initial players have explicit exit evidence in each period.
        changes={s:{} for s in 'AB'}
        for s in 'AB':
            groups=[(0,3),(1,4),(2,)]
            self.rng.shuffle(groups)
            for k,slots in enumerate(groups):
                begin=min(n-3,max(1,int(n*(.19+.14*k))+self.rng.randint(-1,1)))
                stay=min(n-1-begin,max(2,int(n*self.rng.uniform(.22,.38))))
                for j in (begin,begin+stay):
                    changes[s].setdefault(j,[]).extend(slots)
        elapsed=0
        for j,d in enumerate(durations):
            for s in 'AB':
                for slot in changes[s].get(j,()): self.change(s,slot,elapsed)
            self.advance(d)
            self.possession(side,elapsed,elapsed+d,last=j==n-1)
            if elapsed+d <= min(self.length,300): first_half=self.scores.copy()
            elapsed+=d;side=other(side)
        self.emit('ENDP',self.length,desc='end period')
        for s in 'AB':
            self.period_rows[s].append({'Id':self.label,'Score':self.scores[s]-before[s],
                'HalfTimeScore':first_half.get(s,before[s])-before[s]})

    def play(self):
        for p in range(1,5): self.play_period(p)
        p=4
        while self.scores['A']==self.scores['B']:
            p+=1
            if p>12: raise ValueError('Simulation reached overtime safety limit')
            self.play_period(p)
        self.emit('ENDG',self.length,desc='end game')
        details={}
        for s in 'AB':
            ids=self.ids[s]; summed=Counter()
            for pid in ids: summed.update(self.counts[pid])
            st=totals(summed)
            st.update(T_OR=0,T_DR=0,T_REB=0,T_TO=0,T_PF=0,A_BL=self.lead[s],A_BR=self.run[s],
                      A_PFB=sum(self.counts[p]['PTS'] for p in ids if p not in self.starters[s]),
                      A_PIP=2*summed['FGIM'],A_SCP=self.second_chance[s])
            children=[]
            for pid in ids:
                v=totals(self.counts[pid]);v.update(TP=clock(self.seconds[pid]),PM=self.pm[pid],
                    Starter=pid in self.starters[s],HasPlayed=self.seconds[pid]>0)
                children.append({'Id':f'P_{pid}','Stats':v})
            details['team'+s]={'Id':f'T_{self.teams[s]["organisationId"]}','Score':self.scores[s],'Stats':st,'Children':children}
        details['c']=[{'Id':details['team'+s]['Id'],'Periods':self.period_rows[s]} for s in 'AB']
        details['Stats']={'A_LC':self.lead_changes,'A_TT':self.ties}
        details['id']=self.game_id
        head={'gameId':self.game_id,'competition':{'competitionId':COMPETITION_ID},
              'teamA':self.teams['A'],'teamB':self.teams['B'],
              'teamAScore':self.scores['A'],'teamBScore':self.scores['B'],
              'statusCode':'VALID','isLive':False,'gameResultStatusCode':'VALID',
              'gameStatisticStatusCode':'VALID','gamePlayByPlayStatusCode':'VALID',
              'currentPeriod':self.label,'statisticSystem':'FLS'}
        raw={'synthetic':True,'game':head,'gameDetails':details,'playersTeamA':self.rosters['A'],
             'playersTeamB':self.rosters['B'],'playByPlay':{'items':self.pbp}}
        summary=dict(game_id=self.game_id,score_a=self.scores['A'],score_b=self.scores['B'],
                     periods=p,possessions_a=self.truth_possessions['A'],possessions_b=self.truth_possessions['B'],
                     player_seconds=dict(self.seconds),player_plus_minus=dict(self.pm))
        return raw,summary


def schedule_row(raw, played):
    g=raw['game']; row=dict(
        game_id=g['gameId'],competition_competition_id=COMPETITION_ID,
        competition_official_name='DEMO — Synthetic Invitational',competition_competition_code='DEMO_SYNTHETIC',
        competition_season='2026',competition_gender='Men',competition_age_category='Senior',
        competition_competition_category_age_type='Senior',competition_competition_type='Club',
        competition_fiba_zone='Demo',competition_competition_category_code='DEMO',
        competition_competition_category_name='Synthetic demonstration',competition_discipline='Basketball',
        competition_official=False,status_code='VALID',game_statistics_status_code='VALID',
        game_play_by_play_status_code='VALID',game_result_status_code='VALID',statistic_system='FLS',
        game_date_time=played.isoformat(),game_date_time_utc=played.isoformat(),synthetic=True)
    for s in 'AB':
        prefix=f'team_{s.lower()}_'; t=g['team'+s]
        row.update({prefix+'organisation_id':t['organisationId'],prefix+'team_id':t['teamId'],
                    prefix+'official_name':t['officialName'],prefix+'code':t['code'],
                    prefix+'score':g['team'+s+'Score']})
    return row


def games(seed=20261235):
    # Round-robin, two games per day, each pair meets exactly once.
    pairs=((0,1),(2,3),(0,2),(1,3),(0,3),(1,2))
    assert set(pairs)==set(combinations(range(4),2))
    first=datetime(2026,1,1,15,tzinfo=timezone.utc)
    for j,(a,b) in enumerate(pairs):
        played=first+timedelta(days=j//2,hours=3*(j%2))
        gid=2_000_002_000+j
        raw,truth=Game(a,b,gid,played,seed+j*1597,seed).play()
        yield raw,schedule_row(raw,played),truth
