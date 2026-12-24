"""Explicit, audited fingerprint compatibility transition for 4.7D.

Only an exact full-engine identity recorded in the release manifest can reuse
old fingerprints for the unchanged routine builders. Never rewrite receipts.
Unknown code/library/Python changes use the full current identity as before.
"""
import json
from pathlib import Path

BASELINE = 'ddff183998218578346a9ca5f777a3e3bccb67673a185b35506039d11fe47343'
UNCHANGED = frozenset(('teams_box','players_box','opponents_box','teams','players',
    'lineups','onoff','opponents','rotation','shots','possession_profiles','oncourt',
    'playmaking','game_flow','scouting'))


def compatible_engine(engine, job):
    if job not in UNCHANGED:
        return engine
    try:
        manifest = json.loads(Path(__file__).with_name('compatibility_47d.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return engine
    if (isinstance(manifest, dict) and manifest.get('schema_version') == 1 and manifest.get('previous_engine') == BASELINE
            and manifest.get('current_engine') == engine):
        return BASELINE
    return engine
