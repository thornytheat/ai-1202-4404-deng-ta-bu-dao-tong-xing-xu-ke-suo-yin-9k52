from collections import Counter, defaultdict
from dataclasses import asdict

from ..storage import Problem, many
from .contracts import InspectionSignoffDecision, InspectionSignoffRecord, normalized


def reconcile(existing, supplied):
    """Append-only inspection records; a repeated identical record is stored once."""
    catalogue = {}
    broken = set()
    pass_rejects = {}
    positions = defaultdict(list)
    for content in existing:
        record = InspectionSignoffRecord(**content)
        catalogue[record.unique_key] = record
    for line, content in enumerate(many(supplied, 'rows'), 1):
        try:
            record = InspectionSignoffRecord.read(content)
        except Problem as error:
            pass_rejects[line] = error.code
            continue
        identity = record.unique_key
        positions[identity].append(line)
        original = catalogue.get(identity)
        if original is None:
            catalogue[identity] = record
        elif original != record:
            broken.add(identity)
    for identity in broken:
        catalogue.pop(identity, None)
    reject = {position: 'conflicting_signoff' for identity in broken for position in positions[identity]}
    return [asdict(catalogue[identity]) for identity in sorted(catalogue)], [
        {'row': number, 'reason': reason} for number, reason in sorted((reject | pass_rejects).items())]


def visible(records, at):
    # A record signed before the query but delivered after it must not change an
    # earlier decision, exactly like a late gust observation.
    return tuple(record for record in records if record.signed <= at and record.received <= at)


def marker_key(text):
    return normalized(text)


def junction_key(junction, heading):
    return marker_key(junction), marker_key(heading)


def compile_index(records):
    entrance = set()
    markers = set()
    junctions = defaultdict(set)
    for record in records:
        if record.kind == 'entrance':
            entrance.add(record.entrance_ref)
        elif record.kind == 'marker':
            markers.add(marker_key(record.marker_ref))
        elif record.kind == 'junction':
            junctions[junction_key(record.marker_ref, record.heading)].add(record.entrance_ref)
    return entrance, markers, junctions


def judge(entry, verified_entrances, verified_markers, verified_junctions):
    reasons = []
    entrance_verified = entry.entrance_ref in verified_entrances
    if not entrance_verified:
        reasons.append('entrance_not_inspected')
    required = tuple(marker_key(marker) for marker in entry.route_markers)
    verified = tuple(marker for marker in required if marker in verified_markers)
    missing = tuple(marker for marker in required if marker not in verified_markers)
    if missing:
        reasons.append('markers_not_inspected')
    junction_verified = True
    verified_by = ()
    if entry.route_junction is not None:
        key = junction_key(entry.route_junction, entry.route_heading)
        # Any trail that walked the shared junction at this heading verifies it;
        # a reroute must not wait for every neighbour to re-walk the same fork.
        verified_by = tuple(sorted(verified_junctions.get(key, ())))
        junction_verified = bool(verified_by)
        if not junction_verified:
            reasons.append('junction_not_inspected')
    status = 'reroute_published' if not reasons else 'held_for_inspection'
    return InspectionSignoffDecision(entry, status, tuple(reasons), entrance_verified,
                                     required, verified, missing, entry.route_junction, entry.route_heading,
                                     junction_verified, verified_by)


def evaluate(entries, records, at):
    """Decide which rerouted entrances may be published before the rest are inspected.

    A reroute that is not yet fully verified keeps the previous open access
    available instead: the original entry is admitted in its place, so a search
    still returns the walk that already worked. Once the reroute is fully
    verified the original entry steps aside, so the recommendation is the new
    way through the fork rather than both ways at once.
    """
    available = {entry.entrance_ref: entry for entry in entries}
    reasons = Counter()
    report = []
    verified_entrances, verified_markers, verified_junctions = compile_index(visible(records, at))
    decisions = []
    for entry in entries:
        if entry.rerouted:
            decisions.append(judge(entry, verified_entrances, verified_markers, verified_junctions))
            continue
        decisions.append(None)
    # An original entry may retire only once every reroute that relies on it is
    # itself verified; otherwise it is still the fallback for a reroute that is
    # waiting on inspection.
    dependents = Counter(decision.entry.route_previous for decision in decisions
                         if decision is not None and decision.entry.route_previous)
    verified_dependents = Counter(decision.entry.route_previous for decision in decisions
                                  if decision is not None and decision.reroute_verified and decision.entry.route_previous)
    superseded = {previous for previous, total in dependents.items() if verified_dependents[previous] >= total}
    admitted = []
    admitted_refs = set()
    for entry, decision in zip(entries, decisions):
        if decision is None:
            if entry.entrance_ref in superseded:
                continue
            admitted.append(entry)
            admitted_refs.add(entry.entrance_ref)
            continue
        report.append(decision)
        if decision.reroute_verified:
            admitted.append(entry)
            admitted_refs.add(entry.entrance_ref)
            continue
        fallback = available.get(entry.route_previous) if entry.route_previous else None
        reasons['reroute_awaiting_inspection'] += 1
        if fallback is not None and fallback is not entry and not fallback.rerouted:
            decision = _with_fallback(decision, fallback)
            if fallback.entrance_ref not in admitted_refs:
                admitted.append(fallback)
                admitted_refs.add(fallback.entrance_ref)
        else:
            reasons['no_fallback_route'] += 1
        report[-1] = decision
    # Preserve catalog order in the admitted set even after substitution.
    order = {entry.entrance_ref: position for position, entry in enumerate(entries)}
    admitted.sort(key=lambda entry: order.get(entry.entrance_ref, len(order)))
    return tuple(admitted), tuple(report), dict(sorted(reasons.items()))


def _with_fallback(decision, fallback):
    from dataclasses import replace

    return replace(decision, status='fallback_original_route', fallback=fallback)


def reroutes_section(report, reasons):
    items = []
    for decision in report:
        item = decision.describe()
        # The fallback route is only useful if the catalog still carries it.
        item['fallback'] = decision.fallback.entrance_ref if decision.fallback is not None else None
        items.append(item)
    return {'items': items, 'reason_counts': dict(reasons),
            'published': sorted(decision.entry.entrance_ref for decision in report if decision.reroute_verified),
            'fallback': sorted(decision.entry.entrance_ref for decision in report
                               if decision.status == 'fallback_original_route'),
            'held': sorted(decision.entry.entrance_ref for decision in report
                           if not decision.reroute_verified)}
