"""Empirical FIBA game-page coordinate frame, not an official pixel specification.

Modern 5x5 geometry (FIBA 2024 rules, art. 2). The native chart is assumed
280 units wide with square units, baseline y=0. Validated against reported
2/3-point values, independently per game; never overwrites official shot value.
"""
import math
from datetime import date

FRAME = 'FIBA_GAMEPAGE_280_EMPIRICAL_V1'
SCALE = 15.0 / 280.0
HOOP_Y = 1.575
CORNER_X = 6.60
ARC = 6.75
JOIN = math.sqrt(ARC**2 - CORNER_X**2)
TOL = 0.35
# A second plausible mapping based on the observed hoop in the parser docs.
# This is a sensitivity scenario, not a confidence interval or proof of scale.
ALT_SCALE = 15.0 / 278.0
GEOMETRY_FIELDS = ['spatial_frame','geometry_status','court_x_m_est','court_y_m_est',
                   'shot_distance_m_est','shot_distance_sensitivity_m','three_line_margin_m_est',
                   'geometry_zone_nominal','geometry_zone','distance_band','zone_sensitive']


def native_location(r):
    if str(r.get('location_available')).lower() not in ('true','1','1.0'):
        return None
    try:
        x,y=float(r['shot_x']),float(r['shot_y'])
    except (TypeError,ValueError,KeyError):
        return None
    if not (math.isfinite(x) and math.isfinite(y)) or min(x,y)<0 or (x==0 and y==0):
        return None
    return x,y


def transform(x,y,alternate=False):
    if alternate:
        return (x-139)*ALT_SCALE,(y-25)*ALT_SCALE+HOOP_Y
    return (x-140)*SCALE,y*SCALE


def in_half(x,y):
    return abs(x)<=7.5+1e-9 and 0<=y<=14+1e-9


def line_margin(x,y):
    """Signed boundary score: positive outside, negative inside. Not Euclidean
    distance to the full composite line near the corner/arc junction."""
    dy=y-HOOP_Y
    return abs(x)-CORNER_X if dy<=JOIN else math.hypot(x,dy)-ARC


def zone(x,y,value):
    if value==3:
        return 'CORNER_3' if y-HOOP_Y<=JOIN else 'ABOVE_BREAK_3'
    if math.hypot(x,y-HOOP_Y)<=1.5:
        return 'RIM_1_5M'
    if abs(x)<=2.45 and y<=5.8:
        return 'PAINT_NON_RIM'
    return 'MID_RANGE'


def band(d):
    for threshold,name in [(1.5,'0_1_5M'),(3,'1_5_3M'),(5,'3_5M'),(6.75,'5_6_75M'),(9,'6_75_9M')]:
        if d<threshold:return name
    return '9M_PLUS'


def assess_frame(facts,schedule):
    """Abstain for old/unknown rules, unknown provider, sparse or inconsistent games."""
    systems={str(r.get('statistic_system')) for r in facts}
    system=str(schedule.get('statistic_system'))
    q=dict(spatial_frame=FRAME,statistic_system=system,frame_eligible=False,
           frame_reason='UNSUPPORTED_FRAME',fga=len(facts),located_fga=0,
           in_half_fga=0,two_fga=0,three_fga=0,exact_agreement_fga=0,
           large_conflict_fga=0,near_three_line_fga=0,exact_agreement_pct=None)
    for r in facts:
        raw=native_location(r)
        if raw is None:continue
        q['located_fga']+=1
        x,y=transform(*raw)
        if not in_half(x,y):continue
        v=r['shot_value']
        if v not in (2,3):continue
        q['in_half_fga']+=1
        q['two_fga' if v==2 else 'three_fga']+=1
        z=line_margin(x,y); signed=z if v==3 else -z
        q['exact_agreement_fga']+=int(signed>=0)
        q['large_conflict_fga']+=int(signed< -TOL)
        q['near_three_line_fga']+=int(abs(z)<=TOL)
    n=q['in_half_fga']
    if n:q['exact_agreement_pct']=100*q['exact_agreement_fga']/n
    if system not in ('OVR','FLS') or systems!={system}:return q
    try:
        played=date.fromisoformat(str(schedule.get('game_date_time'))[:10])
    except (ValueError,TypeError):
        q['frame_reason']='UNKNOWN_RULE_ERA';return q
    if played.year<2012 or str(schedule.get('competition_discipline')).lower()!='basketball':
        q['frame_reason']='UNSUPPORTED_RULE_ERA_OR_DISCIPLINE';return q
    if n<30 or min(q['two_fga'],q['three_fga'])<5:
        q['frame_reason']='INSUFFICIENT_CALIBRATION_EVIDENCE';return q
    if n/q['located_fga']<.95 or q['exact_agreement_pct']<95 or q['large_conflict_fga']/n>.03:
        q['frame_reason']='FRAME_GEOMETRY_MISMATCH';return q
    q.update(frame_eligible=True,frame_reason='EMPIRICAL_VALUE_AGREEMENT')
    return q


def annotate_shot(r,eligible):
    out=dict.fromkeys(GEOMETRY_FIELDS)
    out.update(geometry_status='MISSING_LOCATION',geometry_zone_nominal='UNKNOWN',geometry_zone='UNKNOWN',distance_band='UNKNOWN')
    raw=native_location(r)
    if raw is None:return out
    if not eligible:
        out['geometry_status']='UNVALIDATED_FRAME';return out
    out['spatial_frame']=FRAME
    x,y=transform(*raw)
    if not in_half(x,y):
        out['geometry_status']='OUTSIDE_CALIBRATED_HALF';return out
    v=r['shot_value'];z=line_margin(x,y)
    out['three_line_margin_m_est']=z
    if v not in (2,3) or (z if v==3 else -z)< -TOL:
        out['geometry_status']='SHOT_VALUE_CONFLICT';return out
    ax,ay=transform(*raw,alternate=True)
    d=math.hypot(x,y-HOOP_Y);ad=math.hypot(ax,ay-HOOP_Y)
    nominal=zone(x,y,v)
    az=line_margin(ax,ay)
    alt_consistent=in_half(ax,ay) and (az if v==3 else -az)>=-TOL
    stable=alt_consistent and nominal==zone(ax,ay,v)
    # Use the recorded 2/3-point value; never recode it from pixel positions.
    out.update(geometry_status='NEAR_THREE_LINE' if abs(z)<=TOL else 'EMPIRICAL_CONSISTENT',
               court_x_m_est=x,court_y_m_est=y,shot_distance_m_est=d,
               shot_distance_sensitivity_m=abs(d-ad),geometry_zone_nominal=nominal,
               geometry_zone=nominal if stable else 'UNKNOWN',zone_sensitive=not stable,
               distance_band=band(d) if band(d)==band(ad) and alt_consistent else 'UNKNOWN')
    return out
