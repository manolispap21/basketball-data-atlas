"""Nullable, consistent schemas for analytical exports."""
import pandas as pd

TEXT = set('team_side statistic_system first_name last_name jersey position minutes biggest_lead_score biggest_run_score time_led duration period action_id clock action_code action_family description sub_direction shot_type shot_correction_reason event_order_method'.split())
BOOL = set('is_captain is_starter has_played cb made made_effective has_location'.split())
FLOAT = {'shot_x', 'shot_y'}


def canonical(df):
    """Use a consistent nullable schema even for empty tables."""
    out = df.copy()
    for col in out.columns:
        s = out[col]
        if col in TEXT:
            out[col] = s.astype('string')
        elif col in BOOL:
            out[col] = s.astype('boolean')
        else:
            # Refuse nonnumeric input; do not silently turn it into zero/null.
            nums = pd.to_numeric(s, errors='raise')
            out[col] = nums.astype('Float64' if col in FLOAT or col.endswith('_pct') else 'Int64')
    return out


