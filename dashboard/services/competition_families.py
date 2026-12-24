"""Conservative, display-only grouping of competition editions.

The global catalog does not publish an authoritative FIBA family ID. Never use
these derived keys as analytics identities or merge edition rows.
"""
import hashlib
import json
import re
from collections import Counter

# A year or a consecutive-year range, not a U18 or division number.
_YEAR = re.compile(r'(?<!\w)((?:19|20)\d{2})(?:\s*[-–—/]\s*((?:19|20)\d{2}|\d{2}))?(?!\w)')
_GUARDS = ('gender', 'age', 'zone', 'type', 'discipline')


def _years(match):
    start = int(match.group(1)); end = match.group(2)
    if end is None:
        return {start}
    end = int(end) if len(end) == 4 else start // 100 * 100 + int(end)
    if end < start and end % 100 == 0:
        end += 100
    return {start, end} if end == start + 1 else set()


def family_name(name, season):
    """Remove a standalone year/range only if supported by season metadata."""
    years = set().union(*(_years(m) for m in _YEAR.finditer(season)))
    if not years:
        return name.strip()
    def remove(m):
        return ' ' if _years(m) & years else m.group(0)
    # Remove brackets left empty by the season token, not meaningful qualifiers.
    label = _YEAR.sub(remove, name)
    label = re.sub(r'\(\s*\)|\[\s*\]', '', label)
    label = re.sub(r'\s+', ' ', label).strip(' -–—/·,')
    return label or name.strip()


def project_families(fields, normalize):
    """Return edition -> derived family key and stable dropdown choices."""
    by_id, groups = {}, {}
    for cid, f in fields.items():
        name = f.get('name', '')
        label = family_name(name, f.get('season', '')) if name else f.get('code') or f'Competition {cid}'
        # Missing names and conflicting source metadata never imply a family.
        guards = tuple(normalize(f.get(k, '')) for k in _GUARDS)
        signature = (normalize(label), *guards) if name and not f.get('_family_conflict') else ('edition', str(cid))
        key = 'family:' + hashlib.sha256(json.dumps(signature, ensure_ascii=False).encode('utf-8')).hexdigest()
        by_id[cid] = key
        groups.setdefault(key, []).append((label, cid, f))
    labels = {}
    for key, entries in groups.items():
        label, cid, f = min(entries, key=lambda x: (normalize(x[0]), x[0], x[1]))
        labels[key] = label
    duplicates = Counter(normalize(v) for v in labels.values())
    choices = []
    for key, label in labels.items():
        entries = groups[key]
        if duplicates[normalize(label)] > 1:
            _, cid, f = min(entries, key=lambda x: x[1])
            qualifier = ' · '.join(f[k] for k in _GUARDS if f.get(k))
            label += ' · ' + (qualifier + ' · ' if qualifier else '') + f'ID {cid}'
        choices.append((key, label))
    return by_id, tuple(sorted(choices, key=lambda x: (normalize(x[1]), x[0])))
