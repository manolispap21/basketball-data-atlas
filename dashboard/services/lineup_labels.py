"""Resolve display names by exact catalog keys, never by fuzzy matching."""
import json


def label_rows(competition, rows, names, teams=None):
    result=[]
    for row in rows:
        raw=row.get('players')
        try:
            ids=json.loads(raw) if isinstance(raw,str) else raw
            size=row.get('size',5)
            if type(size) is not int or size not in (2,3,4,5) or not isinstance(ids,list) or len(ids)!=size or any(type(n) is not int or n<=0 for n in ids) or len(set(ids))!=size:
                raise ValueError('Invalid lineup identity')
            labels=[]
            for pid in ids:
                org=row.get('organisation_id')
                entry=names.get((competition,org,pid)) if type(competition) is int and type(org) is int and org>0 else None
                f=dict(entry.fields) if entry else {}
                name=' '.join(f[k] for k in ('first_name','last_name') if f.get(k))
                labels.append(name or f'ID {pid}')
            label=' · '.join(labels)
        except (ValueError,TypeError,RecursionError):
            label=str(raw) if raw is not None else '—'
        record=dict(row,lineup_names=label)
        if 'opponent_players' in row:
            opponent=row.get('opponent_organisation_id')
            proxy=dict(row,players=row['opponent_players'],organisation_id=opponent)
            proxy.pop('opponent_players')
            record['opponent_lineup_names']=label_rows(competition,[proxy],names)[0]['lineup_names']
            team=(teams or {}).get((competition,opponent))
            record['opponent_team_name']=team.title if team else f'ID {opponent}'
        result.append(record)
    return result
