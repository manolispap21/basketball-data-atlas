"""Versioned flat schemas for reconstruction snapshots (nullable scalars).

Sequences are JSON arrays in nullable string columns, not Python reprs.
All IDs use nullable Int64. Tables have the same columns even with zero rows.
"""
import json
import pandas as pd

SCHEMA_VERSION = '1.0'
KEYS = 'competition_id game_id'
TABLE_COLUMNS = {
    'game_manifest': 'status lineup_status possession_status detail statistic_system events stints possessions segments source_sha256',
    'substitutions': 'statistic_system period_number clock_seconds team_side players_in players_out source_event_indices encoding',
    'lineup_periods': 'period_number team_side status transition_candidates actor_candidates min_actor_conflicts conflict_event_indices initial final previous_end boundary_changed inference_method inference_event_indices',
    'event_lineups': 'event_index period_number clock_seconds action_code lineup_a_before lineup_a_after lineup_b_before lineup_b_after status_a status_b inference_method_a inference_method_b',
    'stints': 'period_number stint_id start_clock end_clock start_elapsed end_elapsed duration_seconds lineup_a lineup_b status_a status_b inference_method_a inference_method_b first_event_index last_event_index score_a_start score_b_start score_a_end score_b_end points_a points_b plus_minus_a clock_adjusted_events',
    'period_clock_audit': 'period_number duration_seconds clock_reversals last_observed_elapsed unobserved_tail_seconds end_marker points_a points_b',
    'player_reconstruction': 'team_side player_id first_name last_name coverage_seconds game_seconds complete known_seconds known_plus_minus reconstructed_seconds reconstructed_plus_minus official_seconds official_plus_minus seconds_error plus_minus_error',
    'free_throw_trips': 'period_number clock_seconds trip_id team_side player_id first_event_index last_event_index source_event_indices attempts made last_made numbering_status penalty_type foul_event_index foul_candidates and_one_shot_event_index',
    'possessions': 'period_number possession_id offense_team_side start_clock start_elapsed first_event_index last_event_index points field_goal_attempts free_throw_attempts turnovers offensive_rebounds start_reason flags actions end_clock end_elapsed duration_seconds end_reason end_boundary_event_index confidence',
    'event_possessions': 'period_number event_index action_code team_side clock_seconds elapsed_seconds clock_adjusted possession_id event_role point_allocation points_a points_b ft_penalty_type',
    'issues': 'period_number event_index issue possession_id',
    'possession_stints': 'period_number possession_id stint_id offense_team_side start_elapsed end_elapsed duration_seconds time_share linked_events first_linked_event_index last_linked_event_index points_a points_b offense_points field_goal_attempts free_throw_attempts turnovers offensive_rebounds terminal_event_link lineup_a lineup_b status_a status_b inference_method_a inference_method_b possession_confidence possession_flags both_lineups_known',
    'event_stints': 'period_number event_index action_code team_side clock_seconds elapsed_seconds clock_adjusted possession_id event_role point_allocation points_a points_b ft_penalty_type stint_id lineup_a lineup_b status_a status_b inference_method_a inference_method_b',
    'possession_coverage': 'period_number possession_id offense_team_side duration_seconds points possession_confidence possession_flags segments positive_time_segments event_only_segments both_known_seconds both_known_points both_known_all_segments has_ot_inference terminal_stint_id terminal_lineups_known',
    'lineup_game_quality': 'status issues clock_flags periods overtime_periods game_seconds both_known_seconds unresolved_team_periods assist_inferred_team_periods ot_boundary_inferred_team_periods clock_reversals unobserved_tail_seconds missing_end_markers verified_team_count tolerance_seconds',
    'lineup_team_quality': 'team_side status complete roster_count game_seconds known_seconds unknown_seconds unknown_points_for unknown_points_against official_seconds_sum official_pm_sum expected_seconds_sum expected_pm_sum minutes_reference_valid pm_reference_valid minutes_coarse_suspected max_abs_seconds_error max_abs_pm_error residual_seconds_violations residual_pm_violations issues ot_boundary_inferred_team_periods',
    'unresolved_periods': 'period_number team_side status transition_candidates actor_candidates min_actor_conflicts conflict_event_indices',
    'possession_game_quality': 'status detail candidates review_possessions issue_rows alternation_alert_periods reference_review',
    'possession_team_quality': 'team_side candidates without_empty_tails empty_tails points technical_points box_estimate delta_to_estimate turnovers_pbp turnovers_box turnover_difference ppp_including_tails ppp_excluding_tails',
    'possession_period_quality': 'period_number possessions_a possessions_b side_difference consecutive_same_side issue_rows unlinked_issue_rows review_possessions empty_tails uncovered_seconds alternation_alert',
    'possession_quality': 'period_number possession_id offense_team_side confidence flags empty_tail points duration_seconds period_context_review unlinked_period_issue terminal_evidence reference_review structural_fail conservative_candidate',
}
TABLE_COLUMNS['lineup_player_quality'] = TABLE_COLUMNS['player_reconstruction'] + ' residual_seconds residual_plus_minus residual_seconds_bound_ok residual_pm_bound_ok'
TABLE_COLUMNS = {name:(KEYS+' '+cols).split() for name,cols in TABLE_COLUMNS.items()}
JSON_COLUMNS = set('players_in players_out source_event_indices conflict_event_indices initial final previous_end inference_event_indices lineup_a lineup_b lineup_a_before lineup_a_after lineup_b_before lineup_b_after foul_candidates'.split())
TEXT = JSON_COLUMNS | set('status lineup_status possession_status detail statistic_system source_sha256 team_side encoding inference_method action_code status_a status_b inference_method_a inference_method_b first_name last_name numbering_status penalty_type offense_team_side start_reason flags end_reason confidence event_role point_allocation ft_penalty_type issue possession_confidence possession_flags issues clock_flags'.split())
BOOL = set('boundary_changed end_marker complete last_made clock_adjusted terminal_event_link both_lineups_known both_known_all_segments has_ot_inference terminal_lineups_known minutes_reference_valid pm_reference_valid minutes_coarse_suspected residual_seconds_bound_ok residual_pm_bound_ok reference_review alternation_alert empty_tail period_context_review unlinked_period_issue terminal_evidence structural_fail conservative_candidate'.split())
FLOAT = set('time_share reconstructed_seconds reconstructed_plus_minus official_seconds official_plus_minus seconds_error plus_minus_error max_abs_seconds_error max_abs_pm_error residual_seconds residual_plus_minus box_estimate delta_to_estimate ppp_including_tails ppp_excluding_tails'.split())


def json_array(value):
    if isinstance(value, str):
        # Some engines already emit JSON. Older unresolved diagnostics use
        # repr(tuple); callers convert these from the original PeriodResult.
        value = json.loads(value)
    if isinstance(value, (tuple,list)):
        return json.dumps([int(v) for v in value], separators=(',', ':'))
    if pd.isna(value):
        return None
    raise ValueError(f'Expected sequence, got {value!r}')


def canonical_table(name, frame):
    cols=TABLE_COLUMNS[name]
    extra=set(frame.columns)-set(cols)
    if extra: raise ValueError(f'{name}: unexpected columns {sorted(extra)}')
    out=frame.reindex(columns=cols).copy()
    for col in cols:
        s=out[col]
        if col in JSON_COLUMNS:
            out[col]=s.map(json_array).astype('string')
        elif col in TEXT:
            out[col]=s.astype('string')
        elif col in BOOL:
            out[col]=s.astype('boolean')
        else:
            out[col]=pd.to_numeric(s,errors='raise').astype('Float64' if col in FLOAT else 'Int64')
    return out
