"""Part 4.1: declarative inventory of the existing engines. No data IO.

Dependencies describe planning/reuse, not permission to bypass engine quality gates.
The existing exporters are NOT safe transactional publishers for a batch run.
"""
from dataclasses import dataclass, asdict
from importlib import import_module
from types import MappingProxyType
import argparse
import json

VERSION = '1.1'
BOX = ('box_teams', 'period_scores')
PLAYER = BOX + ('box_players',)
EVENT = PLAYER + ('pbp',)
POS = ('game_manifest', 'possessions', 'possession_quality',
       'possession_game_quality', 'event_possessions')
LINE = ('game_manifest', 'stints', 'possessions', 'possession_stints',
        'possession_quality', 'possession_game_quality', 'possession_team_quality',
        'lineup_team_quality', 'lineup_game_quality')
EVENT_SNAPSHOT = LINE + ('event_stints', 'event_lineups', 'event_possessions')


@dataclass(frozen=True)
class Job:
    key: str
    entrypoint: str
    scope: str
    strategy: str
    processed: tuple[str, ...]
    snapshot: tuple[str, ...]
    schedule: bool
    dependencies: tuple[str, ...]
    optional_dependencies: tuple[str, ...]
    outputs: tuple[str, ...]
    quality_tables: tuple[str, ...]
    primary_any: tuple[str, ...]
    legacy_path: str
    kwargs: tuple[tuple[str, bool], ...] = ()
    note: str = ''

    def resolve(self):
        """Resolve lazily; listing/planning needs no scientific dependencies."""
        module, name = self.entrypoint.split(':')
        return getattr(import_module(module), name)


def standard(key, module, function, outputs, quality, primary, *, processed=PLAYER,
             snapshot=(), mode='full', deps=(), note='', strategy='batch', kwargs=()):
    engine = key.removesuffix('_box')
    return Job(key, f'analytics.{module}:{function}', 'competition', strategy,
               processed, snapshot, True, deps, (), tuple(outputs.split()),
               tuple(quality.split()), tuple(primary.split()),
               f'analytics/{engine}/{mode}/parquet/competitions/{{competition_id}}',
               kwargs, note)


TEAM = 'team_game_stats team_competition_stats team_period_stats team_analytics_quality'
PLAYERS = 'player_game_stats player_competition_stats player_analytics_quality'
OPPONENT = ' '.join([f'opponent_{k}_{l}_stats' for k in ('player','position') for l in ('game','competition')] +
                    [f'{k}_shooting_{l}_stats' for k in ('lineup','onoff','tactical') for l in ('game','competition','period')] +
                    [f'opponent_{k}_{l}_stats' for k in ('coexistence','position_onoff') for l in ('game','competition')] + ['opponent_analytics_quality'])
JOBS = (
    standard('teams_box','team_stats','build_team_tables',TEAM,'team_analytics_quality','team_game_stats',processed=BOX,mode='box_only',kwargs=(('box_only',True),)),
    standard('players_box','player_stats','build_player_tables',PLAYERS,'player_analytics_quality','player_game_stats',mode='box_only',deps=('teams_box',),kwargs=(('box_only',True),),note='Supports team_frames reuse.'),
    standard('opponents_box','opponent_stats','build_opponent_tables',OPPONENT,'opponent_analytics_quality','opponent_player_game_stats',mode='box_only',deps=('players_box',),kwargs=(('box_only',True),),note='Supports validated box player_frames reuse.'),
    standard('teams','team_stats','build_team_tables',TEAM,'team_analytics_quality','team_game_stats',processed=BOX,snapshot=POS,note='Full materialization planned only with a snapshot; standalone builder can fall back to box data.'),
    standard('players','player_stats','build_player_tables',PLAYERS,'player_analytics_quality','player_game_stats',snapshot=POS,deps=('teams',),note='Supports team_frames reuse.'),
    standard('lineups','lineup_stats','build_lineup_tables','lineup_game_stats lineup_competition_stats lineup_period_stats lineup_matchup_game_stats lineup_matchup_competition_stats lineup_analytics_quality','lineup_analytics_quality','lineup_game_stats',snapshot=LINE),
    standard('onoff','onoff_stats','build_onoff_tables','onoff_game_stats onoff_competition_stats onoff_period_stats onoff_analytics_quality','onoff_analytics_quality','onoff_game_stats',snapshot=LINE),
    standard('opponents','opponent_stats','build_opponent_tables',OPPONENT,'opponent_analytics_quality','opponent_player_game_stats lineup_shooting_game_stats',processed=EVENT,snapshot=EVENT_SNAPSHOT,deps=('players_box',),note='Box and event samples are independent; box rows do not establish event availability.'),
    standard('rotation','rotation_stats','build_rotation_tables','rotation_game_stats rotation_competition_stats rotation_spells rotation_open_close_game rotation_open_close_competition clutch_period_stats clutch_game_stats clutch_competition_stats clutch_player_shooting_game_stats clutch_player_shooting_competition_stats rotation_analytics_quality','rotation_analytics_quality','rotation_game_stats clutch_game_stats',processed=EVENT,snapshot=EVENT_SNAPSHOT),
    standard('shots','shot_stats','build_shot_tables','shot_events shot_profile_game_stats shot_profile_competition_stats shot_analytics_quality shot_spatial_calibration','shot_analytics_quality shot_spatial_calibration','shot_events',processed=EVENT,snapshot=EVENT_SNAPSHOT,note='Spatial availability is separate from verified shot events.'),
    standard('possession_profiles','possession_profiles','build_possession_profile_tables','possession_profile_events possession_profile_game_stats possession_profile_competition_stats possession_profile_quality','possession_profile_quality','possession_profile_events',processed=BOX,snapshot=POS),
    standard('oncourt','oncourt_rates','build_oncourt_tables','oncourt_player_game_stats oncourt_player_competition_stats oncourt_analytics_quality','oncourt_analytics_quality','oncourt_player_game_stats',processed=EVENT,snapshot=EVENT_SNAPSHOT),
    standard('playmaking','playmaking_stats','build_playmaking_tables','playmaking_game_stats playmaking_competition_stats assist_network_game_stats assist_network_competition_stats playmaking_events playmaking_analytics_quality','playmaking_analytics_quality','playmaking_game_stats',processed=EVENT,snapshot=EVENT_SNAPSHOT),
    standard('game_flow','game_flow','build_game_flow_tables','game_flow_summary game_flow_events game_flow_runs game_flow_time_windows game_flow_possession_windows game_flow_context_game_stats game_flow_timeouts game_flow_foul_exposure game_flow_context_competition_stats game_flow_timeout_competition_stats game_flow_foul_competition_stats game_flow_quality','game_flow_quality','game_flow_events',processed=EVENT,snapshot=EVENT_SNAPSHOT),
    standard('rapm','rapm','build_rapm_tables','rapm_player_ratings rapm_model_summary rapm_alpha_cv rapm_nested_cv rapm_possession_sample rapm_quality','rapm_quality','rapm_player_ratings',processed=EVENT,snapshot=EVENT_SNAPSHOT,strategy='selective',note='Existing model requires at least five eligible games; preserve sample and model gates.'),
    Job('scouting','analytics.scouting:build_scouting_tables','competition','batch',PLAYER,(),True,('players_box',),(),('scouting_player_profiles','scouting_player_percentiles','scouting_shooting_benchmarks'),(),('scouting_player_profiles',),'analytics/scouting/csv/competitions/{competition_id}',note='Default Policy; per-row status and coverage; pure builder returns tables and metadata.'),
    Job('schedule_strength','analytics.schedule_strength:build_strength_tables','competition','batch',PLAYER,(),True,('teams_box','players_box','scouting'),(),('strength_team_ratings','strength_game_context','strength_player_adjustments'),(),('strength_team_ratings',),'analytics/schedule_strength/csv/competitions/{competition_id}',note='Retrospective; pure builder reuses default-policy scouting and box tables; returns tables and metadata.'),
    Job('rapm_inventory','analytics.rapm_inventory:inventory','dataset','selective',(),EVENT_SNAPSHOT,True,(),(),('rapm_inventory',),(),(),'',note='Coarse eligibility screen, no reconstruction; CLI writes user-selected CSV.'),
    Job('rapm_multi_extract','analytics.rapm_multi:extract','cohort','selective',EVENT,EVENT_SNAPSHOT,True,('rapm_inventory',),(),('cohort_coverage','game_quality','player_names','{competition_id}.parquet'),('game_quality',),(),'',note='Explicit cohort and inventory; immutable sample at caller-selected path.'),
    Job('rapm_multi_fit','analytics.rapm_multi:run_fit','cohort','selective',(),(),False,('rapm_multi_extract',),(),('temporal_alpha_validation','temporal_test_metrics','temporal_player_ratings','temporal_game_predictions'),(),(),'',note='Explicit temporal splits, caller-selected output.'),
    Job('rapm_final','analytics.rapm_final:run','cohort','selective',(),(),False,('rapm_multi_extract','rapm_multi_fit'),(),('holdout_common_sample_diagnostics','validation_learning_curve','final_player_ratings','final_model_summary'),(),(),'',note='Explicit sample and experiment, validation-only model selection.'),
    Job('player_similarity','analytics.player_similarity:run','player_query','on_demand',(),(),False,('scouting',),(),('similar_players','similarity_feature_details'),(),(),'analytics/player_similarity/csv/queries/{query_key}',note='Compatible cohort and policy; no all-pairs materialization.'),
    Job('scouting_profile','analytics.scouting_profile:run','player_query','on_demand',(),(),False,('scouting',),('schedule_strength','onoff','lineups','oncourt','rotation','shots','playmaking','game_flow','opponents','rapm','rapm_final'),('scouting_profile.json','radar_percentiles.csv','role_radar.svg','production_radar.svg','scouting_profile.html'),(),(),'analytics/scouting_profiles/players/{competition_id}/{player_id}/{scope}',note='Uses compare directly; optional published sections must not block base profile.'),
)


def validate(jobs):
    mapping = {j.key: j for j in jobs}
    if len(mapping) != len(jobs):
        raise ValueError('Duplicate job key')
    for j in jobs:
        if j.strategy not in ('batch','selective','on_demand') or j.scope not in ('competition','dataset','cohort','player_query'):
            raise ValueError('Invalid job classification: '+j.key)
        if set(j.dependencies) & set(j.optional_dependencies) or j.key in j.optional_dependencies:
            raise ValueError('Invalid optional dependency: '+j.key)
        if not set(j.dependencies+j.optional_dependencies) <= mapping.keys():
            raise ValueError('Unknown dependency: '+j.key)
        if len(set(j.outputs)) != len(j.outputs) or not set(j.quality_tables+j.primary_any) <= set(j.outputs):
            raise ValueError('Invalid output contract: '+j.key)
        if j.strategy == 'batch' and j.scope != 'competition':
            raise ValueError('Invalid batch scope: '+j.key)
    visiting, done = set(), set()
    def visit(key):
        if key in visiting: raise ValueError('Dependency cycle: '+key)
        if key in done: return
        visiting.add(key)
        for dep in mapping[key].dependencies: visit(dep)
        visiting.remove(key); done.add(key)
    for key in mapping: visit(key)
    return mapping


REGISTRY = MappingProxyType(validate(JOBS))


def plan(keys=None):
    """Dependency order, stable and deduplicated. Defaults to routine batch jobs.

    This is not a data-dependent eligibility check or an execution schedule.
    Optional dependencies are never auto-selected.
    """
    chosen = tuple(j.key for j in JOBS if j.strategy=='batch') if keys is None else tuple(keys)
    seen, order = set(), []
    def visit(key):
        if key in seen: return
        if key not in REGISTRY: raise ValueError('Unknown job: '+key)
        job = REGISTRY[key]
        for dep in job.dependencies: visit(dep)
        seen.add(key); order.append(job)
    for key in chosen: visit(key)
    return tuple(order)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json', action='store_true', help='Machine-readable registry')
    parser.add_argument('--plan', nargs='*', metavar='JOB', help='Show required dependency order; empty selects default batch')
    args = parser.parse_args()
    try:
        jobs = JOBS if args.plan is None else plan(args.plan or None)
    except ValueError as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps({'registry_version':VERSION,'jobs':[asdict(j) for j in jobs]}, indent=2))
    else:
        print(f'Registry {VERSION} | {len(jobs)} jobs | metadata only')
        for j in jobs:
            print(f'{j.key:23} {j.scope:14} {j.strategy:10} tables/files={len(j.outputs):2}  deps={",".join(j.dependencies) or "-"}')


if __name__ == '__main__':
    main()
