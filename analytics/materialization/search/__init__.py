"""Read-only entity discovery and on-demand scouting over current publications."""
from collections import Counter
from dataclasses import dataclass
import unicodedata

import numpy as np
import pandas as pd

from analytics import player_similarity as sim, scouting_profile as profile
from .. import access, catalog, storage, multi_rapm


@dataclass
class EntityResult:
    frame: pd.DataFrame
    coverage: list[dict]
    catalog_created_utc: str | None = None
    source_freshness: str = 'NOT_CHECKED'

    @property
    def summary(self):
        return dict(Counter(r['availability'] for r in self.coverage))


def normalize(value):
    if value is None or pd.isna(value): return ''
    return ' '.join(''.join(c for c in unicodedata.normalize('NFKD', str(value).casefold())
                           if not unicodedata.combining(c)).split())


def positive(value):
    if type(value) is not int or value <= 0: raise ValueError('Positive integer ID required')
    return value


def _limit(limit):
    if type(limit) is not int or limit <= 0: raise ValueError('Positive limit required')


class SearchSession(access.AccessSession):
    """Use a short exclusive access session. No legacy CSV fallback or writes."""
    def ids(self, competitions):
        if not self.active: raise access.AccessError('Session is not open')
        if competitions is None:
            if self.all_ids is None: self.all_ids=access._scope(self.data,self.records,None)
            return self.all_ids
        return access._scope(self.data,self.records,competitions)

    def publication(self, comp, job):
        if not self.active: raise access.AccessError('Session is not open')
        positive(comp)
        rec=self.records.get((comp,job)); key=(comp,job)
        if rec is None: return None,'NOT_MATERIALIZED'
        if not rec.receipt_path:
            return None,'INVALID_PUBLICATION' if rec.status=='COMPLETE' else rec.status
        try:
            if key not in self.verified:
                self.verified[key]=storage._verify(self.data,rec,self.files)
            pub=self.verified[key]
        except storage.StorageError:
            return None,'INVALID_PUBLICATION'
        if not pub.latest_attempt_matches: return None,'PREVIOUS_ONLY'
        return pub,pub.receipt['status']

    def entities(self, kind, text='', *, competitions=None, entity_id=None, limit=50):
        """Competition entries, not deduplicated careers. Entity ID is FIBA ID.

        Player ID=player_id; team ID=organisation_id (not team_id). Names are
        Unicode case/accent-insensitive, not transliterated or fuzzy-merged.
        """
        _limit(limit)
        if entity_id is not None: positive(entity_id)
        if not isinstance(text,str): raise ValueError('Text query required')
        if kind not in ('players','teams'): raise ValueError('Unknown entity kind')
        is_player=kind=='players'; job=kind+'_box'; table=('player' if is_player else 'team')+'_competition_stats'
        key='player_id' if is_player else 'organisation_id'; tokens=normalize(text).split()
        rows=[]; coverage=[]
        for comp in self.ids(competitions):
            pub,status=self.publication(comp,job)
            item=dict(competition_id=comp,availability=status,rows=None)
            coverage.append(item)
            if status!='COMPLETE': continue
            try:
                entries=catalog._entities(catalog._read(pub,table),comp,is_player)
            except (OSError,ValueError,TypeError,KeyError) as exc:
                item.update(availability='INVALID_TABLE',reason=str(exc)); continue
            item.update(availability='AVAILABLE' if entries else 'EMPTY',rows=len(entries),receipt_sha256=pub.record.receipt_sha256)
            for row in entries:
                if entity_id is not None and row[key]!=entity_id: continue
                names=('first_name','last_name') if is_player else ('team_name','team_code')
                haystack=' '.join(normalize(row.get(n)) for n in names)
                if all(t in haystack for t in tokens): rows.append(row)
        rows.sort(key=lambda r:(normalize(r.get('last_name') if is_player else r.get('team_name')),
                                normalize(r.get('first_name')),r[key],r['competition_id'],r['organisation_id']))
        columns=['competition_id','organisation_id']+(['player_id','first_name','last_name','position','jersey'] if is_player else [])+['team_id','team_code','team_name','games_played']
        return EntityResult(pd.DataFrame(rows[:limit],columns=columns),coverage)

    def career(self, player_id, *, competitions=None, limit=1000):
        return self.entities('players',competitions=competitions,entity_id=positive(player_id),limit=limit)

    def competitions(self, text='', *, filters=None, limit=50):
        """Search the saved catalog metadata, explicitly timestamped."""
        _limit(limit)
        if not isinstance(text,str): raise ValueError('Text query required')
        filters=filters or {}; allowed={'gender','age','type','zone','category','discipline','official','season'}
        if not set(filters)<=allowed or any(not isinstance(v,str) or not v.strip() for v in filters.values()):
            raise ValueError('Invalid competition filter')
        frame,created=self.catalog_rows('competitions')
        rows=[]
        for row in frame.to_dict('records'):
            if all(normalize(row.get(k))==normalize(v) for k,v in filters.items()) and all(t in normalize(row.get('name')) for t in normalize(text).split()): rows.append(row)
        rows.sort(key=lambda r:(normalize(r.get('name')),r['competition_id']))
        return EntityResult(pd.DataFrame(rows[:limit],columns=frame.columns),[],created)

    def _bundle(self, pub):
        comp=pub.record.competition_id; m=dict(pub.receipt['metadata']); m['created_utc']=pub.receipt['created_utc']
        sim.require(m.get('metric_definitions') and m.get('policy') and m.get('competition_metadata'),'INCOMPLETE_MANIFEST')
        a=catalog._read(pub,'scouting_player_profiles'); r=catalog._read(pub,'scouting_player_percentiles')
        # Same input guards as the original CSV bundle reader; no metric recomputation.
        for df,cols in ((a,sim.PROFILE),(r,sim.RANK)):
            sim.require(not df.empty and set(cols)<=set(df),'INVALID_SCOUTING_SCHEMA')
            sim.require(df.player_id.notna().all() and df.player_id.gt(0).all() and df.player_id.mod(1).eq(0).all(),'INVALID_PLAYER_ID')
        sim.require(not a.duplicated('player_id').any() and not r.duplicated(['player_id','scope','metric']).any(),'DUPLICATE_PLAYER_OR_PERCENTILE')
        sim.require(set(r.player_id)==set(a.player_id),'PLAYER_SET_MISMATCH')
        rc=r[r.scope.eq('COMPETITION')]; needed=set().union(*sim.FEATURES.values())
        sim.require(needed<=set(rc.metric) and len(rc[rc.metric.isin(needed)])==len(a)*len(needed),'INCOMPLETE_PERCENTILES')
        for k in needed:
            sim.require(m['metric_definitions'].get(k,{}).get('direction')==sim.METRICS[k][0],'METRIC_DEFINITION_MISMATCH:'+k)
        eligible=r[r.status.eq('ELIGIBLE')]
        sim.require(np.isfinite(eligible.percentile).all() and eligible.percentile.between(0,100).all() and np.isfinite(eligible.value).all() and eligible.peer_count.ge(m['policy']['min_peers']).all(),'INVALID_ELIGIBLE_PERCENTILE')
        for c in ('games_played','position_games'):
            sim.require(np.isfinite(a[c]).all() and a[c].ge(0).all(),'INVALID_EXPOSURE:'+c)
        minutes=a.minutes.dropna()
        sim.require(np.isfinite(minutes).all() and minutes.ge(0).all() and a.loc[a.base_status.eq('ELIGIBLE'),'minutes'].notna().all(),'INVALID_EXPOSURE:minutes')
        sim.require(a.position_games.le(a.games_played).all(),'INVALID_POSITION_EXPOSURE')
        return m,a,r

    def _target(self, comp):
        pub,status=self.publication(comp,'scouting')
        if status!='COMPLETE': raise ValueError('TARGET_SCOUTING_'+status)
        return pub,self._bundle(pub)

    def similarity(self, comp, player_id, *, competitions=None, all_compatible=False,
                   mode='role', position='family', top=10, min_coverage=.8):
        positive(player_id); _limit(top)
        if all_compatible and competitions is not None: raise ValueError('Choose explicit competitions or all_compatible')
        target,b=self._target(comp); m=b[0]
        bundles={comp:(m,b[1],b[2][b[2].scope.eq('COMPETITION')])}; hashes={str(comp):target.record.receipt_sha256}; skipped={}
        ids=self.ids(None if all_compatible else ([comp] if competitions is None else competitions))
        for c in ids:
            if c==comp: continue
            pub,status=self.publication(c,'scouting')
            if status!='COMPLETE': skipped[str(c)]=status; continue
            cm=pub.receipt['metadata']
            if not sim.compatible(m['competition_metadata'],cm.get('competition_metadata',{})):
                skipped[str(c)]='INCOMPATIBLE_COHORT'; continue
            if any(cm.get(k)!=m[k] for k in ('policy','metric_definitions')):
                skipped[str(c)]='INCOMPATIBLE_SCOUTING_POLICY'; continue
            try: other,a,r=self._bundle(pub)
            except (OSError,ValueError,KeyError,TypeError) as exc:
                skipped[str(c)]='INVALID_BUNDLE: '+str(exc); continue
            bundles[c]=(other,a,r[r.scope.eq('COMPETITION')]); hashes[str(c)]=pub.record.receipt_sha256
        a,d,q=sim.compare(bundles,comp,player_id,mode,position,top,min_coverage)
        q.update(skipped_competitions=skipped,receipt_sha256=hashes,source_freshness='NOT_CHECKED')
        return a,d,q

    def scouting(self, comp, player_id, *, scope='COMPETITION', top=10, multi_path=None):
        positive(player_id); _limit(top)
        if scope not in ('COMPETITION','POSITION_FAMILY','POSITION_EXACT'): raise ValueError('Invalid radar scope')
        pub,(m,a,r)=self._target(comp); q=a[a.player_id.eq(player_id)]
        sim.require(len(q)==1,'TARGET_PLAYER_NOT_FOUND')
        radar=profile.radar_rows(r,player_id,scope); sections={}
        sources={'schedule_strength':[('strength_player_adjustments','player_id')],**profile.SOURCES}
        for job,tables in sources.items():
            other,status=self.publication(comp,job)
            for name,selector in tables:
                if status!='COMPLETE': sections[name]=profile.section(status); continue
                meta=other.receipt['metadata']
                if job=='schedule_strength' and (meta.get('player_policy')!=m['policy'] or meta.get('competition_metadata')!=m['competition_metadata']):
                    sections[name]=profile.section('INCOMPATIBLE_SCOUTING_POLICY_OR_METADATA'); continue
                try:
                    frame=catalog._read(other,name)
                    subset=profile.player_rows(frame,selector,player_id)
                    if job in ('schedule_strength','rapm'): sim.require(len(subset)<=1,'DUPLICATE_PLAYER_ROWS')
                    sections[name]=profile.section('EMPTY' if frame.empty else 'AVAILABLE' if len(subset) else 'NO_PLAYER_ROWS',subset,
                        receipt_sha256=other.record.receipt_sha256,method=meta.get('source'),
                        interpretation='Coexistence on court, not a direct defensive matchup.' if name in ('opponent_coexistence_competition_stats','opponent_position_onoff_competition_stats') else None)
                except (OSError,ValueError,KeyError,TypeError) as exc:
                    sections[name]=profile.section('INVALID_TABLE',reason=str(exc))
        sections['multi_competition_rapm']=(self.multi_rapm(m['competition_metadata'],player_id)
            if multi_path is None and multi_rapm.index_path(self.data).is_file()
            else profile.multi_rapm(multi_path,player_id,m['competition_metadata']))
        for mode in sim.FEATURES:
            try:
                x,_,info=sim.compare({comp:(m,a,r[r.scope.eq('COMPETITION')])},comp,player_id,mode,'family',top,.8)
                sections['similarity_'+mode]=profile.section('AVAILABLE' if len(x) else 'NO_MATCHES',x,method='competition_only_family_percentile_distance',query=info)
            except ValueError as exc:
                if not str(exc).startswith('TARGET_'): raise
                sections['similarity_'+mode]=profile.section('TARGET_INELIGIBLE',reason=str(exc))
        return dict(schema_version='1.0',competition_id=comp,player_id=player_id,player=profile.records(q)[0],competition_metadata=m['competition_metadata'],policy=m['policy'],radar_scope=scope,radar=profile.records(radar),sections=sections,receipt_sha256=pub.record.receipt_sha256,source_freshness='NOT_CHECKED')
