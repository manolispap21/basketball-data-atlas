"""Offline audit of normalized substitutions; does not modify Part 1 data."""
import argparse
from collections import Counter
from pathlib import Path
import pandas as pd
from config import PROCESSED_DIR, DATA_DIR
from reconstruction.substitutions import normalize_substitutions, SubstitutionError


def audit_game(path):
    p = pd.read_csv(path, dtype={'action_id': 'string'})
    comp, game = map(int, (path.parent.parent.name, path.parent.name))
    result = dict(competition_id=comp, game_id=game, statistic_system=None,
                  events=len(p), substitution_rows=0, transitions=0,
                  paired=0, separate=0, status='SKIP', detail='',
                  baseline_first_conflict=None)
    if p.empty:
        result['detail'] = 'No play-by-play'
        return result
    result['statistic_system'] = p.statistic_system.iloc[0]
    result['substitution_rows'] = int(p.action_code.eq('SUBST').sum())
    try:
        transitions = normalize_substitutions(p)
        expected = p.loc[p.action_code.eq('SUBST'), 'event_index'].tolist()
        covered = [i for t in transitions for i in t.source_event_indices]
        if expected != sorted(covered):
            raise SubstitutionError('Source coverage mismatch')
        b = pd.read_csv(path.with_name('box_players.csv'))
        roster = {side: set(b.loc[b.team_side.eq(side), 'player_id']) for side in ('A','B')}
        lineups = {side: set(b.loc[b.team_side.eq(side) & b.is_starter.eq(True), 'player_id']) for side in ('A','B')}
        if any(len(v) != 5 for v in lineups.values()):
            raise SubstitutionError('Expected five distinct starters per team')
        for t in transitions:
            if not (set(t.players_in) | set(t.players_out)) <= roster[t.team_side]:
                raise SubstitutionError(f'Unknown roster player at {t.source_event_indices}')
        result.update(transitions=len(transitions), paired=sum(t.encoding=='paired' for t in transitions),
                      separate=sum(t.encoding=='separate' for t in transitions), status='PASS')
        # Diagnostic only: stop at first inconsistent transition, never repair.
        for t in transitions:
            on = lineups[t.team_side]
            ins, outs = set(t.players_in), set(t.players_out)
            if not outs <= on or ins & on or len((on-outs)|ins) != 5:
                result['baseline_first_conflict'] = t.first_event_index
                break
            lineups[t.team_side] = (on-outs)|ins
    except SubstitutionError as exc:
        result.update(status='FAIL', detail=str(exc))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--competition', type=int)
    parser.add_argument('--game', type=int)
    parser.add_argument('--output', type=Path, default=DATA_DIR/'reconstruction'/'substitution_audit.csv')
    args = parser.parse_args()
    pattern = f'{args.competition if args.competition is not None else "*"}/{args.game if args.game is not None else "*"}/pbp.csv'
    paths = sorted(PROCESSED_DIR.glob(pattern))
    if not paths:
        parser.error('No local games matched')
    results = []
    for path in paths:
        try:
            results.append(audit_game(path))
        except Exception as exc:
            results.append(dict(competition_id=path.parent.parent.name, game_id=path.parent.name,
                                status='ERROR', detail=f'{type(exc).__name__}: {exc}'))
    report = pd.DataFrame(results)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    report.to_csv(args.output, index=False, encoding='utf-8-sig')
    print('Games:', len(report), '| statuses:', dict(Counter(report.status)))
    passed = report[report.status.eq('PASS')]
    if not passed.empty:
        print(passed.groupby('statistic_system')[['events','substitution_rows','transitions','paired','separate']].sum().to_string())
        print('Baseline without substitution conflict:', int(passed.baseline_first_conflict.isna().sum()))
        print('Baseline with substitution conflict:', int(passed.baseline_first_conflict.notna().sum()))
    print('Report:', args.output)
    return int(report.status.isin(['FAIL','ERROR']).any())


if __name__ == '__main__':
    raise SystemExit(main())
