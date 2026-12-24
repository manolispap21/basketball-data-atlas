"""Pure competition adapters; no legacy exporters, storage or reconstruction writes."""
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping
import pandas as pd
from .registry import REGISTRY


@dataclass(frozen=True)
class Result:
    competition_id: int
    job: str
    frames: Mapping[str, pd.DataFrame]
    status: str
    reason: str
    metadata: dict


def validate_frames(job, comp, frames):
    if not isinstance(frames, dict) or set(frames) != set(job.outputs):
        raise ValueError(f'OUTPUT_CONTRACT_MISMATCH: {job.key}')
    for name, df in frames.items():
        if not isinstance(df, pd.DataFrame) or not df.columns.is_unique:
            raise ValueError(f'INVALID_OUTPUT_TABLE: {name}')
        if not df.empty and ('competition_id' not in df or not df.competition_id.eq(comp).fillna(False).all()):
            raise ValueError(f'OUTPUT_COMPETITION_MISMATCH: {name}')


def accepts_dependency(key, dep, status):
    # Full opponent event eligibility is independent of box-player eligibility.
    return status == 'COMPLETE' or (key == 'opponents' and dep == 'players_box' and status == 'UNAVAILABLE')


def compute(data, comp, key, dependencies, *, allow_selective=False):
    """Compute using same-competition dependencies (including explicitly allowed diagnostic-only inputs) supplied by caller.

    Callers are responsible for fingerprint verification and immutable inputs.
    Only default policies are supported. Empty primary data are not an exception;
    preserve the diagnostic frames. Unexpected exceptions propagate.
    """
    job = REGISTRY[key]
    if job.scope != 'competition' or (job.strategy != 'batch' and not (allow_selective and key == 'rapm')):
        raise ValueError('BATCH_COMPETITION_JOBS_ONLY')
    if type(comp) is not int or comp <= 0:
        raise ValueError('INVALID_COMPETITION_ID')
    if set(dependencies) != set(job.dependencies):
        raise ValueError('DEPENDENCY_SET_MISMATCH')
    for dep, result in dependencies.items():
        if (result.competition_id != comp or result.job != dep or not accepts_dependency(key, dep, result.status)):
            raise ValueError('DEPENDENCY_NOT_READY: '+dep)
        validate_frames(REGISTRY[dep], comp, result.frames)
    frames_by_job = {k:v.frames for k,v in dependencies.items()}
    data = Path(data); kwargs = dict(job.kwargs); meta = {}
    if key in ('players_box','players'):
        kwargs['team_frames'] = frames_by_job[job.dependencies[0]]
    if key in ('opponents_box','opponents'):
        kwargs['player_frames'] = frames_by_job['players_box']
    if key == 'scouting':
        from dataclasses import asdict
        from analytics.scouting import Policy, METRICS
        policy = Policy()
        frames, competition = job.resolve()(data, comp, policy, player_frames=frames_by_job['players_box'])
        meta = {'policy':asdict(policy), 'competition_metadata':competition,
                'source':'validated_box_only_player_analytics',
                'metric_definitions':{m:{'direction':d,'interpretation':i,
                    'min_denominator':e if e is not None else policy.min_minutes/40}
                    for m,(d,i,e) in METRICS.items()}}
    elif key == 'schedule_strength':
        from dataclasses import asdict
        from analytics.schedule_strength import StrengthPolicy
        from analytics.scouting import Policy
        policy = StrengthPolicy(); base = Policy(min_coverage=policy.min_coverage)
        if dependencies['scouting'].metadata.get('policy') != asdict(base):
            raise ValueError('SCOUTING_POLICY_MISMATCH')
        frames, competition, base = job.resolve()(data, comp, policy,
            team_frames=frames_by_job['teams_box'], player_frames=frames_by_job['players_box'],
            scouting_frames=frames_by_job['scouting'])
        meta = {'policy':asdict(policy), 'player_policy':asdict(base), 'competition_metadata':competition,
                'not_predictive':True, 'source':'validated_box_estimated_possessions',
                'rating_reference':'exclude_all_games_between_pair',
                'shooting_reference':'exclude_all_games_involving_focal_team'}
    elif key == 'rapm':
        from analytics.rapm import GRID, SEED
        frames = job.resolve()(data, comp, allow_unavailable=True, **kwargs)
        meta = {'min_model_games':5,'bootstrap_reps':100,'seed':SEED,'alpha_grid':list(GRID),
                'source':'SUPPORTED_FULL_TEN_EVENT_CHECKED'}
    else:
        frames = job.resolve()(data, comp, **kwargs)
    validate_frames(job, comp, frames)
    available = any(not frames[name].empty for name in job.primary_any)
    # A full opponent result can contain box data alone; report this explicitly.
    reason = 'PRIMARY_ROWS_PRESENT' if available else 'NO_ELIGIBLE_PRIMARY_ROWS'
    if key == 'rapm' and not available:
        reason = 'RAPM_REQUIRES_AT_LEAST_FIVE_ELIGIBLE_GAMES'
    if key == 'opponents' and available and frames['lineup_shooting_game_stats'].empty:
        reason = 'BOX_OR_OTHER_ROWS_WITHOUT_LINEUP_SHOOTING'
    return Result(comp, key, frames, 'COMPLETE' if available else 'UNAVAILABLE', reason, meta)
