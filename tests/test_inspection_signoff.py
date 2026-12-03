from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from beaconpermit.desk import PermitDesk
from beaconpermit.fixtures import load_settings, load_scenario, stage_initial
from beaconpermit.permit_publication.service import PermitPublicationCatalog
from beaconpermit.storage import PermitLedger, Problem


ENTRY_TEMPLATE = {
    'title': '步道入场备用口', 'detail': '改线后经栈道下段。', 'source': '登记点6',
    'district': '北区', 'category': '入口分区甲', 'partner': 'compatible-primer',
    'tags': ['步道入场', '海岸游径'], 'audience': ['public'],
    'opens': 1000, 'closes': 9000, 'capacity': 4, 'wind_grade': 4.0,
    'fallback': 40, 'quality': 0.8, 'flags': [],
}


def entry(identifier, **options):
    return dict(ENTRY_TEMPLATE, identifier=identifier, **options)


def sign(identifier, kind, marker=None, heading=None, signed=1000, received=1001, origin='patrol'):
    row = {'identifier': identifier, 'kind': kind, 'signed': signed, 'received': received, 'origin': origin}
    if marker is not None:
        row['marker'] = marker
    if heading is not None:
        row['heading'] = heading
    return row


def reroute(identifier, previous, markers, junction=None, heading=None):
    return entry(identifier, tags=['步道入场'], route={
        'previous': previous, 'markers': markers,
        **({'junction': junction, 'heading': heading} if junction else {}),
    })


class DeskHarness(unittest.TestCase):
    now = 1100

    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.desk = PermitDesk(Path(self.folder.name)/'desk.sqlite3', load_settings(), lambda: self.now)

    def seed(self, entries, query_options=None):
        scenario = load_scenario()
        scenario['catalog']['changes'] = entries
        scenario['publication'] = {'draft': scenario['catalog']['draft'], 'effective_at': 0}
        scenario['query'] = dict(scenario['query'], at=self.now, request_id='look', subject='patrol-reader',
                                 **(query_options or {}))
        stage_initial(self.desk, scenario)
        return scenario['query']

    def catalog_upserts(self, rows):
        with self.desk.ledger.transaction() as tx:
            head = tx.edition('catalog').generation
        current = {}
        with self.desk.ledger.transaction() as tx:
            for identifier, cell in (tx.edition('catalog').value or {}).items():
                current[identifier] = cell['sequence']
        changes = []
        for row in rows:
            identity = row['identifier']
            changes.append(dict(row, operation='upsert', sequence=current.get(identity, 0) + 1))
        staged = self.desk.manage('stage', {'draft': f'feed-{head+1}', 'expected_generation': head,
                                            'changes': changes})
        self.assertEqual(staged['updated'], sorted(row['identifier'] for row in rows))
        self.desk.manage('publish', {'draft': f'feed-{head+1}', 'effective_at': 0})

    def catalog_withdraw(self, identifier, sequence):
        with self.desk.ledger.transaction() as tx:
            head = tx.edition('catalog').generation
        self.desk.manage('stage', {'draft': f'feed-{head+1}', 'expected_generation': head,
                                   'changes': [{'identifier': identifier, 'sequence': sequence, 'operation': 'withdraw'}]})
        self.desk.manage('publish', {'draft': f'feed-{head+1}', 'effective_at': 0})

    def signoffs(self, rows, generation=None):
        with self.desk.ledger.transaction() as tx:
            head = tx.edition('inspection_signoff').generation
        with self.desk.ledger.transaction(writing=True) as tx:
            return self.desk.inspection.update(tx, {'expected_generation': head, 'effective_at': 0, 'rows': rows})

    def result(self, query):
        return self.desk.search(query, 'reader')


class CatalogHarness:
    def __init__(self):
        self.folder = TemporaryDirectory()
        self.ledger = PermitLedger(Path(self.folder.name)/'catalog.sqlite3')
        self.catalog = PermitPublicationCatalog()

    def close(self):
        self.folder.cleanup()

    def run(self, operation, args):
        with self.ledger.transaction(writing=True) as tx:
            return getattr(self.catalog, operation)(tx, args)

    def snapshot(self, at):
        with self.ledger.transaction() as tx:
            return self.catalog.at(tx, at)


class TestIndependentDrafts(unittest.TestCase):
    def setUp(self):
        self.harness = CatalogHarness()
        self.addCleanup(self.harness.close)

    def test_two_drafts_that_do_not_touch_the_same_entry_both_land(self):
        self.harness.run('stage', {'draft':'seed','expected_generation':0,
                                   'changes':[entry('E1', sequence=1, operation='upsert')]})
        self.harness.run('publish', {'draft':'seed','effective_at':0})
        left = self.harness.run('stage', {'draft':'left','expected_generation':1,
                                          'changes':[entry('E2', sequence=2, operation='upsert')]})
        right = self.harness.run('stage', {'draft':'right','expected_generation':1,
                                           'changes':[entry('E3', sequence=2, operation='upsert')]})
        self.assertEqual(right['updated'], ['E3'])
        first = self.harness.run('publish', {'draft':'left','effective_at':5})
        second = self.harness.run('publish', {'draft':'right','effective_at':6})
        self.assertEqual((first['edition']['generation'], second['edition']['generation']), (2, 3))
        visible = {item.entrance_ref for item in self.harness.snapshot(6)[1]}
        # Neither publication erased the other's independent change.
        self.assertEqual(visible, {'E1', 'E2', 'E3'})

    def test_stale_draft_loses_on_a_shared_entry_instead_of_rolling_it_back(self):
        self.harness.run('stage', {'draft':'seed','expected_generation':0,
                                   'changes':[entry('E1', sequence=1, operation='upsert')]})
        self.harness.run('publish', {'draft':'seed','effective_at':0})
        self.harness.run('stage', {'draft':'older','expected_generation':1,
                                   'changes':[entry('E1', sequence=2, capacity=9, operation='upsert')]})
        self.harness.run('stage', {'draft':'newer','expected_generation':1,
                                   'changes':[entry('E1', sequence=3, capacity=5, operation='upsert')]})
        self.harness.run('publish', {'draft':'newer','effective_at':5})
        with self.assertRaises(Problem) as raised:
            self.harness.run('publish', {'draft':'older','effective_at':6})
        self.assertEqual(raised.exception.code, 'stale_generation')
        current = {item.entrance_ref: item for item in self.harness.snapshot(6)[1]}
        self.assertEqual(current['E1'].places_left, 5)

    def test_retried_publish_cannot_revive_a_withdrawn_entry(self):
        self.harness.run('stage', {'draft':'seed','expected_generation':0,
                                   'changes':[entry('E1', sequence=1, operation='upsert')]})
        self.harness.run('publish', {'draft':'seed','effective_at':0})
        self.harness.run('stage', {'draft':'drop','expected_generation':1,
                                   'changes':[{'identifier':'E1','sequence':2,'operation':'withdraw'}]})
        self.harness.run('publish', {'draft':'drop','effective_at':5})
        # A delayed retry of the first publication returns its old edition and
        # must not put the withdrawn entry back.
        self.harness.run('publish', {'draft':'seed','effective_at':0})
        self.assertEqual(self.harness.snapshot(6)[1], ())


class TestFailClosedWhileInspecting(DeskHarness):
    def test_uninspected_reroute_still_returns_the_original_walk(self):
        query = self.seed([entry('permit-north', sequence=1, operation='upsert')])
        self.catalog_upserts([reroute('permit-north-new', 'permit-north', ['路标甲', '路标乙'])])
        receipt = self.result(query | {'request_id':'before-signoffs'})
        self.assertIn('permit-north', {line['identifier'] for line in receipt['trail_entrances']})
        self.assertEqual(receipt['reroutes']['held'], ['permit-north-new'])
        self.assertEqual(receipt['reroutes']['fallback'], ['permit-north-new'])
        self.assertIn('原走法', receipt['reroutes']['items'][0]['basis'])

    def test_partial_signoffs_keep_the_old_walk_until_everything_is_checked(self):
        query = self.seed([entry('permit-north', sequence=1, operation='upsert')])
        self.catalog_upserts([reroute('permit-north-new', 'permit-north', ['路标甲', '路标乙'])])
        self.signoffs([sign('permit-north-new','entrance'), sign('permit-north-new','marker','路标甲')])
        receipt = self.result(query | {'request_id':'partial'})
        self.assertEqual(receipt['trail_entrances'][0]['identifier'], 'permit-north')
        item = receipt['reroutes']['items'][0]
        self.assertEqual(item['markers']['missing'], ['路标乙'])
        self.assertIn('路标乙', item['basis'])

    def test_full_signoff_publishes_the_reroute(self):
        query = self.seed([entry('permit-north', sequence=1, operation='upsert')])
        self.catalog_upserts([reroute('permit-north-new', 'permit-north', ['路标甲'])])
        self.signoffs([sign('permit-north-new','entrance'), sign('permit-north-new','marker','路标甲')])
        receipt = self.result(query | {'request_id':'full'})
        self.assertEqual(receipt['trail_entrances'][0]['identifier'], 'permit-north-new')
        self.assertNotIn('permit-north', {line['identifier'] for line in receipt['trail_entrances']})
        self.assertEqual(receipt['reroutes']['published'], ['permit-north-new'])
        self.assertIn('验收齐备', receipt['reroutes']['items'][0]['basis'])


class TestSharedJunction(DeskHarness):
    def test_shared_junction_fork_verified_once_unlocks_the_trail_with_no_markers(self):
        origin = self.seed([
            entry('gate-one', sequence=1, operation='upsert'),
            entry('gate-two', sequence=1, operation='upsert'),
        ])
        self.catalog_upserts([
            reroute('trail-one', 'gate-one', [], junction='岔口X', heading='东侧'),
            reroute('trail-two', 'gate-two', [], junction='岔口X', heading='东侧'),
        ])
        # Only the first trail has been walked; it signed the fork both trails share.
        self.signoffs([sign('trail-one','entrance'), sign('trail-one','junction','岔口X','东侧')])
        receipt = self.result(origin | {'request_id':'junction'})
        published = {line['identifier'] for line in receipt['trail_entrances']}
        # The verified trail goes out on its new entrance. The other trail still
        # lacks its own entrance check, so its original gate keeps working.
        self.assertIn('trail-one', published)
        self.assertNotIn('gate-one', published)
        self.assertNotIn('trail-two', published)
        self.assertIn('gate-two', published)
        report = {item['identifier']: item for item in receipt['reroutes']['items']}
        self.assertTrue(report['trail-one']['junction']['verified'])
        self.assertEqual(report['trail-two']['junction']['verified_by'], ['trail-one'])
        self.assertIn('已由 trail-one 验收', report['trail-two']['basis'])
        self.assertIn('入口自身待验收', report['trail-two']['basis'])

    def test_changed_junction_heading_needs_a_fresh_check(self):
        origin = self.seed([entry('trunk', sequence=1, operation='upsert')])
        self.catalog_upserts([reroute('trail-twisty', 'trunk', [], junction='岔口X', heading='西侧')])
        # The old eastward walk of the same fork cannot vouch for the new heading.
        self.signoffs([sign('trail-twisty','entrance'), sign('trunk','junction','岔口X','东侧')])
        receipt = self.result(origin | {'request_id':'heading'})
        self.assertEqual(receipt['trail_entrances'][0]['identifier'], 'trunk')
        report = receipt['reroutes']['items'][0]
        self.assertFalse(report['junction']['verified'])
        self.assertEqual(report['junction']['heading'], '西侧')
        self.assertIn('尚未验收', report['basis'])


class TestLateAndWithdrawn(DeskHarness):
    def test_late_signoff_never_changes_an_earlier_decision(self):
        origin = self.seed([
            entry('trunk', sequence=1, operation='upsert'),
            dict(reroute('trail-one', 'trunk', ['路标甲']), sequence=2, operation='upsert'),
        ])
        # Signed before the query but received after it.
        self.signoffs([
            sign('trail-one','entrance', signed=1000, received=self.now+50),
            sign('trail-one','marker','路标甲', signed=1000, received=self.now+50)])
        receipt = self.result(origin | {'request_id':'late'})
        self.assertEqual(receipt['trail_entrances'][0]['identifier'], 'trunk')
        self.assertEqual(receipt['reroutes']['held'], ['trail-one'])

    def test_withdrawal_ignores_a_late_signoff(self):
        origin = self.seed([entry('trunk', sequence=1, operation='upsert')])
        self.catalog_upserts([dict(reroute('trail-one', 'trunk', ['路标甲']), sequence=2)])
        self.catalog_withdraw('trail-one', 3)
        self.now = self.now + 40
        self.signoffs([
            sign('trail-one','entrance', received=self.now+1),
            sign('trail-one','marker','路标甲', received=self.now+1)])
        receipt = self.result(origin | {'request_id':'after-withdraw'})
        self.assertNotIn('trail-one', {line['identifier'] for line in receipt['trail_entrances']})
        self.assertEqual(self.desk.editions()['catalog']['head']['generation'], 3)


if __name__ == '__main__':
    unittest.main()
