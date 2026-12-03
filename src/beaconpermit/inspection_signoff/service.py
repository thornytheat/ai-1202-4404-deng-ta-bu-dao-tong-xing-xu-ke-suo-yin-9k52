from dataclasses import dataclass

from .contracts import InspectionSignoffRecord
from .history import evaluate, reconcile, reroutes_section, visible


@dataclass(frozen=True)
class AdmissionPack:
    edition: dict
    admitted: tuple
    report: tuple
    reasons: dict
    pending: tuple

    def reroutes(self):
        return reroutes_section(self.report, self.reasons)


class InspectionSignoffLedger:
    """Versioned inspection records, appended like gust observations.

    Nothing here can resurrect a withdrawn entry, because publication decides
    what exists; a late record only becomes visible once both clocks pass.
    """

    def update(self, coastal_registry_transaction, pass_form):
        latest = coastal_registry_transaction.edition('inspection_signoff')
        rows, pass_rejects = reconcile(latest.value or (), pass_form.get('rows'))
        known = {InspectionSignoffRecord(**row).unique_key for row in latest.value or ()}
        appended = [row for row in rows if InspectionSignoffRecord(**row).unique_key not in known]
        if not appended:
            return {'edition': latest.marker, 'stored': len(rows), 'rejected': pass_rejects}
        actual = coastal_registry_transaction.append('inspection_signoff', pass_form.get('expected_generation'),
                                                      pass_form.get('effective_at'), rows)
        return {'edition': actual.marker, 'stored': len(rows), 'rejected': pass_rejects}

    def at(self, coastal_registry_transaction, at):
        active = coastal_registry_transaction.edition('inspection_signoff', at=at)
        return active.marker, tuple(InspectionSignoffRecord(**row) for row in active.value or ())

    def apply(self, coastal_registry_transaction, entrance_entries, at):
        marker, records = self.at(coastal_registry_transaction, at)
        verified = visible(records, at)
        admitted, report, reasons = evaluate(entrance_entries, verified, at)
        # Late records exist in storage but are counted as unavailable until the
        # query time reaches their delivery.
        pending = tuple(record for record in records if record not in verified)
        return AdmissionPack(marker, admitted, report, reasons, pending)
