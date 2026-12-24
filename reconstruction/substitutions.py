"""Normalize substitution records without inferring any on-court lineup.

Input: one game's processed PBP, in its original event_index order.
Paired rows remain individual transitions. Separate IN/OUT rows are grouped
within uninterrupted substitution runs at the same period and clock,
with independent pending groups for each team.
Close each separate transition at the first balanced IN/OUT prefix.
"""
from dataclasses import dataclass
from typing import Optional
import pandas as pd


class SubstitutionError(ValueError):
    """The input cannot be normalized safely."""


@dataclass(frozen=True)
class Substitution:
    game_id: int
    competition_id: int
    statistic_system: Optional[str]
    period_number: int
    clock_seconds: int
    team_side: str
    players_in: tuple[int, ...]
    players_out: tuple[int, ...]
    source_event_indices: tuple[int, ...]
    encoding: str

    @property
    def first_event_index(self):
        return self.source_event_indices[0]

    @property
    def last_event_index(self):
        return self.source_event_indices[-1]


REQUIRED = {'game_id', 'competition_id', 'statistic_system', 'period_number',
            'clock_seconds', 'event_index', 'action_code', 'team_side',
            'player_id', 'player2_id', 'sub_direction'}


def _integer(value, field):
    try:
        if pd.isna(value) or isinstance(value, bool):
            raise ValueError
        number = int(value)
        if number != float(value) or number < 0:
            raise ValueError
        return number
    except (ValueError, TypeError, OverflowError) as exc:
        raise SubstitutionError(f'Invalid {field}: {value!r}') from exc


def _key(row):
    side = row.team_side
    if pd.isna(side) or side not in ('A', 'B'):
        raise SubstitutionError(f'Invalid team_side at event {row.event_index}')
    period = _integer(row.period_number, 'period_number')
    clock = _integer(row.clock_seconds, 'clock_seconds')
    if period < 1 or clock > (600 if period <= 4 else 300):
        raise SubstitutionError(f'Invalid period/clock at event {row.event_index}')
    return period, clock, side


def _make(rows, encoding, identity):
    period, clock, side = _key(rows[0])
    ins, outs = [], []
    for row in rows:
        direction = row.sub_direction
        if pd.isna(direction) or direction not in ('IN', 'OUT'):
            raise SubstitutionError(f'Unknown direction at event {row.event_index}')
        target, opposite = (ins, outs) if direction == 'IN' else (outs, ins)
        target.append(_integer(row.player_id, 'player_id'))
        if encoding == 'paired':
            opposite.append(_integer(row.player2_id, 'player2_id'))
    indices = tuple(int(r.event_index) for r in rows)
    if len(ins) != len(outs) or not ins:
        raise SubstitutionError(f'Unbalanced substitution at events {indices}')
    if len(set(ins)) != len(ins) or len(set(outs)) != len(outs) or set(ins) & set(outs):
        raise SubstitutionError(f'Ambiguous substitution at events {indices}')
    if 0 in ins or 0 in outs:
        raise SubstitutionError(f'Invalid player ID at events {indices}')
    return Substitution(*identity, period, clock, side, tuple(ins), tuple(outs), indices, encoding)


def normalize_substitutions(pbp: pd.DataFrame) -> list[Substitution]:
    """Return ordered transitions or raise an explicit error on ambiguous input.

    No PBP mutation, deduplication, clock sorting, or roster inference.
    Empty PBP returns []; caller must distinguish missing PBP from no changes.
    Assumes standard 4x10-minute FIBA basketball and 5-minute overtime.
    """
    missing = REQUIRED - set(pbp.columns)
    if missing:
        raise SubstitutionError(f'Missing PBP fields: {sorted(missing)}')
    if pbp.empty:
        return []
    identity = []
    for field in ('game_id', 'competition_id', 'statistic_system'):
        values = pbp[field].drop_duplicates().tolist()
        if len(values) != 1:
            raise SubstitutionError(f'Mixed {field}; expected one game')
        identity.append((None if pd.isna(values[0]) else str(values[0])) if field == 'statistic_system'
                        else _integer(values[0], field))
    output, pending = [], {}
    pending_clock = None
    last = 0

    def flush(side=None):
        sides = list(pending) if side is None else [side]
        for team in sides:
            rows = pending.pop(team, [])
            if rows:
                output.append(_make(rows, 'separate', identity))

    for row in pbp.itertuples(index=False):
        index = _integer(row.event_index, 'event_index')
        if index <= last:
            raise SubstitutionError('event_index must be strictly increasing')
        last = index
        if pd.isna(row.action_code) or row.action_code != 'SUBST':
            flush()
            pending_clock = None
            continue
        period, clock, side = _key(row)
        if pending_clock != (period, clock):
            flush()
            pending_clock = (period, clock)
        if pd.notna(row.player2_id):
            flush(side)
            output.append(_make([row], 'paired', identity))
        else:
            rows = pending.setdefault(side, [])
            rows.append(row)
            directions = [r.sub_direction for r in rows]
            if any(pd.isna(d) or d not in ('IN', 'OUT') for d in directions):
                raise SubstitutionError(f'Unknown direction at event {index}')
            if directions.count('IN') == directions.count('OUT'):
                flush(side)
    flush()
    return sorted(output, key=lambda t: t.first_event_index)
