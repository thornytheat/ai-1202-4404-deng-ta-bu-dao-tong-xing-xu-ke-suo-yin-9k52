from collections import defaultdict
from dataclasses import asdict

from ..storage import Problem, as_object, key, many, whole
from .contracts import PermitPublicationChange, PermitPublicationEntry


def change_feed(coastal_registry_rows):
    accepted = defaultdict(list)
    pass_rejects = []
    for line, raw in enumerate(many(coastal_registry_rows, 'changes'), 1):
        try:
            coastal_registry_row = as_object(raw, 'change')
            entrance_reference = key(coastal_registry_row.get('identifier'), 'identifier')
            operation = coastal_registry_row.get('operation')
            sequence = whole(coastal_registry_row.get('sequence'), 'sequence', 1)
            if operation not in ('upsert', 'withdraw'):
                raise Problem('bad_operation', 'use upsert or withdraw')
            entrance = PermitPublicationEntry.read(coastal_registry_row) if operation == 'upsert' else None
            accepted[entrance_reference].append(PermitPublicationChange(line, entrance_reference, sequence, entrance))
        except Problem as error:
            pass_rejects.append({'row': line, 'reason': error.code})
    return accepted, pass_rejects


def rebase(coastal_registry_rows, current_head):
    """Replay a draft's own rows onto whatever is live now, entry by entry.

    Two drafts that never touch the same entrance both survive, because each change
    is compared with the current row for its identifier rather than with the whole
    snapshot the draft was prepared against. A row that loses to a newer sequence
    (including one published after this draft was staged) is refused, and a row the
    source resent after the draft was prepared is caught even when its sequence is
    older.
    """
    from ..storage import fingerprint

    changes, errors = change_feed(coastal_registry_rows)
    proposals = {}
    for entrance_reference, mutations in changes.items():
        momentum = max(item.sequence for item in mutations)
        actionable = {item.row: asdict(item.entry) if item.entry else None
                      for item in mutations if item.sequence == momentum}
        fingerprints = {fingerprint(coastal_registry_data) for coastal_registry_data in actionable.values()}
        if len(fingerprints) != 1:
            errors.extend({'row': position, 'reason': 'conflicting_change'} for position in actionable)
            continue
        accepted_at = min(actionable)
        pass_payload = actionable[accepted_at]
        known = current_head.get(entrance_reference)
        if known is None:
            proposals[entrance_reference] = {'sequence': momentum, 'entry': pass_payload}
            continue
        if momentum > known['sequence']:
            proposals[entrance_reference] = {'sequence': momentum, 'entry': pass_payload}
            continue
        if momentum < known['sequence']:
            errors.append({'row': accepted_at, 'reason': 'stale_row_sequence'})
            continue
        if fingerprint(pass_payload) == fingerprint(known['entry']):
            # Repeated identical row at the head sequence: already applied, not a fault.
            continue
        errors.append({'row': accepted_at, 'reason': 'stale_row_sequence'})
    return current_head | proposals, sorted(errors, key=lambda issue: issue['row']), sorted(proposals)


def restore_heads(prior, latest):
    reset = {entrance_ref: dict(coastal_registry_row) for entrance_ref,coastal_registry_row in prior.items()}
    for entrance_ref, item in latest.items():
        content = reset.get(entrance_ref)
        if content is None:
            reset[entrance_ref] = {'sequence':item['sequence'],'entry':None}
        elif content['sequence'] < item['sequence']:
            content['sequence'] = item['sequence']
    return reset


def visible_entries(coastal_registry_version):
    source = coastal_registry_version.value or {}
    return tuple(PermitPublicationEntry.from_snapshot(item['entry']) for _, item in sorted(source.items()) if item['entry'] is not None)
