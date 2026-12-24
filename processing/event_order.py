"""Conservative recovery of scrambled legacy play-by-play array order."""
import re

def _clock(event):
    match = re.fullmatch(r"(\d+):(\d{1,2})", str(event.get("Time")))
    if not match or int(match[2]) >= 60:
        return None
    return 60 * int(match[1]) + int(match[2])

def _limit(period):
    if re.fullmatch(r"Q[1-4]", str(period).upper()):
        return 600
    if re.fullmatch(r"(?:OT|O)[1-9]\d*", str(period).upper()):
        return 300
    return None

def _id(event):
    value = str(event.get("Id"))
    return int(value) if re.fullmatch(r"\d+", value) else None

def _clock_counts(events):
    clocks = [_clock(e) for e in events]
    clocks = [c for c in clocks if c is not None]
    return (sum(b > a for a, b in zip(clocks, clocks[1:])),
            sum(b < a for a, b in zip(clocks, clocks[1:])))

def inspect_event_order(raw):
    """Return original 1-based period indices and events, plus a game audit.

    Never mutate raw. Require strong game-wide evidence of a scrambled legacy
    array before inferring numeric-ID order. Duplicate IDs are not deleted or
    reordered by this rule. A normal small clock correction is not a trigger.
    """
    groups = (raw.get("playByPlay") or {}).get("items") or {}
    source = {p: list(enumerate(g.get("items") or [], 1)) for p,g in groups.items()}
    active = {p: [e for _,e in rows] for p,rows in source.items() if rows}
    counts = {p: _clock_counts(v) for p,v in active.items()}
    suspicious = sum(i >= 3 and i > j for i,j in counts.values())
    invalid = 0
    outside = 0
    for p,v in active.items():
        limit = _limit(p)
        for e in v:
            c = _clock(e)
            if c is None or limit is None:
                invalid += 1
            elif not 0 <= c <= limit:
                outside += 1
    can_recover = bool(suspicious) and not invalid and not outside
    reason = ""
    if can_recover:
        timestamps = [e.get("GT") for v in active.values() for e in v]
        if (not timestamps or timestamps[0] is None or
                any(t != timestamps[0] for t in timestamps) or
                any(e.get("order") is not None for v in active.values() for e in v)):
            can_recover = False
            reason = "timestamp_or_order_not_legacy"
    if can_recover:
        for v in active.values():
            ids = [_id(e) for e in v]
            if None in ids or len(ids) != len(set(ids)):
                can_recover = False
                reason = "missing_or_duplicate_numeric_id"
                break
            if _clock_counts(sorted(v,key=_id))[0]:
                can_recover = False
                reason = "numeric_id_order_not_monotone"
                break
    if invalid or outside:
        reason = "invalid_or_out_of_range_clock"
    status = ("INFERRED_NUMERIC_ID" if can_recover else
              "SOURCE_REVIEW" if suspicious or invalid or outside else "SOURCE")
    ordered = ({p: sorted(rows,key=lambda pair: _id(pair[1])) for p,rows in source.items()}
               if can_recover else source)
    return ordered, dict(
        order_status=status, order_reason=reason,
        events=sum(len(v) for v in source.values()),
        suspicious_periods=suspicious, invalid_clocks=invalid,
        out_of_range_clocks=outside,
        clock_increases_before=sum(i for i,j in counts.values()),
        clock_increases_after=sum(_clock_counts([e for _,e in v])[0] for v in ordered.values()),
        changed_periods=sum([i for i,_ in source[p]] != [i for i,_ in v] for p,v in ordered.items()))
