from dataclasses import dataclass

from ..storage import Problem, as_object, key, whole
from ..trail_names.contracts import fold

KINDS = ('entrance', 'marker', 'junction')


def normalized(text):
    return ' '.join(fold(text).split())


@dataclass(frozen=True)
class InspectionSignoffRecord:
    entrance_ref: str
    kind: str
    marker_ref: str
    heading: str
    origin: str
    signed: int
    received: int

    @classmethod
    def read(cls, raw):
        coastal_registry_row = as_object(raw, 'signoff')
        entrance_ref = key(coastal_registry_row.get('identifier'), 'identifier')
        kind = key(coastal_registry_row.get('kind'), 'kind')
        if kind not in KINDS:
            raise Problem('unknown_signoff_kind', 'use entrance, marker or junction')
        marker_ref = key(coastal_registry_row.get('marker'), 'marker') if kind != 'entrance' else entrance_ref
        heading = key(coastal_registry_row.get('heading'), 'heading') if kind == 'junction' else ''
        if kind == 'junction' and not heading:
            raise Problem('invalid_junction', 'junction signoff requires the observed heading')
        signed = whole(coastal_registry_row.get('signed'), 'signed')
        received = whole(coastal_registry_row.get('received'), 'received')
        if received < signed:
            raise Problem('signoff_clock_order', 'received before signed')
        return cls(entrance_ref, kind, marker_ref, heading, key(coastal_registry_row.get('origin'), 'origin'), signed, received)

    @property
    def unique_key(self):
        return self.entrance_ref, self.kind, self.marker_ref, self.heading, self.origin, self.signed, self.received


@dataclass(frozen=True)
class InspectionSignoffDecision:
    entry: object
    status: str
    reasons: tuple[str, ...]
    entrance_verified: bool
    required_markers: tuple[str, ...]
    verified_markers: tuple[str, ...]
    missing_markers: tuple[str, ...]
    junction: str | None
    junction_heading: str | None
    junction_verified: bool
    junction_verified_by: tuple[str, ...]
    fallback: object | None = None

    @property
    def reroute_verified(self):
        return self.status == 'reroute_published'

    def describe(self):
        report = {'identifier': self.entry.entrance_ref, 'previous': self.entry.route_previous,
                  'status': self.status, 'reasons': list(self.reasons),
                  'entrance': {'verified': self.entrance_verified},
                  'markers': {'required': list(self.required_markers), 'verified': list(self.verified_markers),
                              'missing': list(self.missing_markers)}}
        if self.junction is not None:
            report['junction'] = {'id': self.junction, 'heading': self.junction_heading,
                                  'verified': self.junction_verified, 'verified_by': list(self.junction_verified_by)}
        report['fallback'] = self.fallback.entrance_ref if self.fallback is not None else None
        report['basis'] = basis_text(self)
        return report


def basis_text(decision):
    """Explain in the receipt why this reroute can or cannot go out first."""
    parts = []
    if decision.reroute_verified:
        parts.append('改线验收齐备')
    if decision.entrance_verified:
        parts.append('入口自身已验收')
    else:
        parts.append('入口自身待验收')
    if decision.missing_markers:
        parts.append('沿途路标待验收：' + '、'.join(decision.missing_markers))
    elif decision.required_markers:
        parts.append('沿途路标均已验收：' + '、'.join(decision.required_markers))
    if decision.junction is not None:
        if decision.junction_verified:
            who = '、'.join(decision.junction_verified_by)
            parts.append(f'共用岔口 {decision.junction} 的 {decision.junction_heading} 走向已由 {who} 验收')
        else:
            parts.append(f'共用岔口 {decision.junction} 的 {decision.junction_heading} 走向尚未验收')
    if decision.fallback is not None:
        parts.append(f'改线验收未齐，继续按原走法 {decision.fallback.entrance_ref} 放行')
    elif not decision.reroute_verified:
        parts.append('改线验收未齐且没有可用的原走法')
    return '；'.join(parts)
