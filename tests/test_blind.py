"""Version comparison, blind proof sheets, rounds and bulletin issues."""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from service.application import Application
from service.domain import workflow
from service.errors import ServiceError


def clause(identity, action='inspect-hold-profile', meaning='pinhole', first='950', last='1210'):
    return {'id': identity, 'revision': 1, 'scope': 'north-kiln', 'term': 'white pepper',
            'phase': 'soak', 'atmosphere': 'oxidation', 'first_c': first, 'last_c': last,
            'action': action, 'meaning': meaning, 'reference': 'North kiln slab'}


QUERY = {'scope': 'north-kiln', 'term': 'white pepper', 'phase': 'soak',
         'atmosphere': 'oxidation', 'temperature': '1050'}


class Harness(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'blind.db'
        self.app = Application(self.path, workflow.configure, workflow.ACTIONS, workflow.REPLAY_ACTIONS)

    def call(self, action, data):
        return self.app.dispatch(action, data)[0]

    def reopen(self):
        return Application(self.path, workflow.configure, workflow.ACTIONS, workflow.REPLAY_ACTIONS)

    def publish(self, edition, entries, expected):
        self.call('stage-kiln-fault-sheet', {'edition': edition, 'source': edition, 'entries': entries})
        return self.call('publish-kiln-vocabulary', {'edition': edition, 'expected_generation': expected})

    def seed(self, old, new):
        self.publish('old', old, 0)
        self.publish('new', new, 1)


class VersionComparison(Harness):
    def test_a_changed_card_past_the_display_page_still_counts(self):
        # Two cards share the temperature window; only the second card changes.
        # A display cap of one must not hide the revision.
        self.seed([clause('card-a'), clause('card-b', action='inspect-clay-preparation')],
                  [dict(clause('card-b', action='review-again'), revision=2)])
        difference = self.call('compare-lookup-window',
                               {'query': dict(QUERY, limit=1), 'from_generation': 1, 'to_generation': 2})
        self.assertEqual(difference['revised'], ['card-b'])
        self.assertEqual(difference['removed'], [])

    def test_changed_card_is_reported_even_when_it_moves_out_of_window(self):
        # The second card's new revision leaves the queried temperature window,
        # so it drops out of the second version entirely.
        self.seed([clause('card-a'), clause('card-b', first='1020')],
                  [dict(clause('card-b', first='1100'), revision=2)])
        difference = self.call('compare-lookup-window',
                               {'query': QUERY, 'from_generation': 1, 'to_generation': 2})
        self.assertEqual(difference['removed'], ['card-b'])
        self.assertEqual(difference['revised'], [])


class ProofSheets(Harness):
    def setUp(self):
        super().setUp()
        self.seed([clause('card-a'), clause('card-b', action='inspect-clay-preparation')],
                  [dict(clause('card-b', action='review-again'), revision=2)])

    def open(self, **over):
        return self.call('open-proof-sheet',
                         {'sheet': 'draft', 'from_generation': 1, 'to_generation': 2,
                          'query': QUERY} | over)

    def test_sheet_counts_every_card_both_versions_answer_once(self):
        sheet = self.open()
        self.assertEqual(sheet['card_ids'], ['card-a', 'card-b'])
        self.assertEqual(sheet['total_count'], 2)
        self.assertEqual(sheet['changed_count'], 1)
        self.assertEqual(sheet['changed_share'], [1, 2])
        self.assertEqual(sheet['changed_cards'], ['card-b'])

    def test_display_cap_does_not_change_the_share(self):
        full = self.open()
        short = self.call('read-proof-sheet', {'sheet': 'draft', 'limit': 1})
        self.assertEqual(short['display_count'], 1)
        self.assertEqual(short['total_count'], full['total_count'])
        self.assertEqual(short['changed_count'], full['changed_count'])
        self.assertEqual(short['changed_share'], full['changed_share'])

    def test_temperature_scale_records_the_same_share(self):
        fahrenheit = self.open(query=dict(QUERY, temperature='1922', unit='F'))
        self.assertEqual(fahrenheit['temperature_c'], '1050')
        self.assertEqual(fahrenheit['total_count'], 2)
        self.assertEqual(fahrenheit['changed_count'], 1)

    def test_reopening_next_shift_reads_the_same_sheet(self):
        before = self.open()
        after = self.reopen().dispatch('read-proof-sheet', {'sheet': 'draft'})[0]
        self.assertEqual(after['card_ids'], before['card_ids'])
        self.assertEqual(after['changed_share'], before['changed_share'])

    def test_same_identifier_with_other_conditions_conflicts(self):
        self.open()
        with self.assertRaises(ServiceError) as caught:
            self.open(from_generation=2, to_generation=2)
        self.assertEqual(caught.exception.code, 'sheet_conflict')

    def test_forty_reviews_stay_under_the_latency_budget(self):
        # Two editors each read the same 12-card sheet 20 times.
        entries = [clause(f'c{index:02d}', action=f'act-{index % 4}') for index in range(12)]
        self.publish('wide', entries, 2)
        self.publish('narrow', [dict(clause(f'c{index:02d}', action=f'act-{(index + 1) % 4}'),
                                     revision=2) for index in range(6)], 3)
        self.call('open-proof-sheet', {'sheet': 'wide', 'from_generation': 3, 'to_generation': 4,
                                       'query': QUERY})

        def read(_):
            started = time.perf_counter()
            self.app.dispatch('read-proof-sheet', {'sheet': 'wide'})
            return (time.perf_counter() - started) * 1000.0

        with ThreadPoolExecutor(max_workers=2) as pool:
            samples = sorted(sample for worker in range(2) for sample in pool.map(read, range(20)))
        self.assertLessEqual(samples[int(len(samples) * 0.95) - 1], 80.0)


class BlindRounds(Harness):
    def setUp(self):
        super().setUp()
        self.seed([clause('a'), clause('b', action='inspect-clay-preparation'),
                   clause('c', action='inspect-glaze'), clause('d', action='inspect-bisque')],
                  [dict(clause('a', action='review-again'), revision=2),
                   dict(clause('c', action='review-again'), revision=2)])
        self.call('open-proof-sheet', {'sheet': 'draft', 'from_generation': 1,
                                       'to_generation': 2, 'query': QUERY})

    def test_circled_cards_are_fixed_for_the_round(self):
        first = self.call('open-blind-round', {'round': 'r1', 'sheet': 'draft', 'cards': ['a', 'b']})
        again = self.call('open-blind-round', {'round': 'r1', 'sheet': 'draft', 'cards': ['b', 'a']})
        self.assertEqual(first['circled'], again['circled'])
        with self.assertRaises(ServiceError) as caught:
            self.call('open-blind-round', {'round': 'r1', 'sheet': 'draft', 'cards': ['a']})
        self.assertEqual(caught.exception.code, 'round_conflict')

    def test_round_rejects_cards_outside_the_sheet(self):
        with self.assertRaises(ServiceError):
            self.call('open-blind-round', {'round': 'r1', 'sheet': 'draft', 'cards': ['absent']})

    def bulletin(self, issue, minimums, columns):
        return self.call('publish-blind-bulletin',
                         {'round': 'r1', 'issue_no': issue,
                          'submissions': [{'party': party, 'minimum': minimum, 'columns': items}
                                          for party, minimum, items in zip(('kiln', 'proof'), minimums, columns)]})

    def test_bulletin_meets_both_minimums_and_blanks_the_rest(self):
        # Circled a, b, c with a and c changed.  The pair and total columns keep
        # c open; a single-card column for c would pin it and must stay blank.
        self.call('open-blind-round', {'round': 'r1', 'sheet': 'draft', 'cards': ['a', 'b', 'c']})
        issue = self.bulletin('p1', (1, 1), (
            [{'id': 'k-pair', 'cards': ['a', 'b']}],
            [{'id': 'f-pair', 'cards': ['a', 'b']}, {'id': 'f-c', 'cards': ['c']}]))
        self.assertEqual(issue['status'], 'published')
        self.assertEqual(issue['printed_columns'], ['k-pair', 'f-pair'])
        self.assertEqual(issue['blank_columns'], ['f-c'])
        self.assertEqual([column['value'] for column in issue['columns']], [1, 1, None])
        self.assertTrue(issue['columns'][2]['blank'])

    def test_identical_columns_print_the_same_exact_number(self):
        self.call('open-blind-round', {'round': 'r1', 'sheet': 'draft', 'cards': ['a', 'b']})
        issue = self.bulletin('p1', (1, 1), ([{'id': 'soak', 'cards': ['a', 'b']}],
                                             [{'id': 'same', 'cards': ['a', 'b']}]))
        self.assertEqual(issue['status'], 'published')
        self.assertEqual(issue['printed_columns'], ['soak', 'same'])
        self.assertEqual([column['value'] for column in issue['columns']], [1, 1])

    def test_minimums_that_cannot_be_met_are_rejected_without_consuming_columns(self):
        self.call('open-blind-round', {'round': 'r1', 'sheet': 'draft', 'cards': ['a', 'b']})
        rejected = self.bulletin('p1', (2, 0), ([{'id': 'soak', 'cards': ['a', 'b']}], []))
        self.assertEqual(rejected['status'], 'rejected')
        self.assertEqual(rejected['reason'], 'minimums')
        self.assertEqual(rejected['printed_columns'], [])
        published = self.bulletin('p2', (1, 0), ([{'id': 'soak', 'cards': ['a', 'b']}], []))
        self.assertEqual(published['status'], 'published')

    def test_prior_issue_that_would_expose_a_card_is_refused(self):
        # With a+b sharing one changed card, printing {a,b}=1 is safe, but a
        # later column "b" would pin a's answer.
        self.call('open-blind-round', {'round': 'r1', 'sheet': 'draft', 'cards': ['a', 'b']})
        first = self.bulletin('p1', (1, 0), ([{'id': 'pair', 'cards': ['a', 'b']}], []))
        self.assertEqual(first['status'], 'published')
        refused = self.bulletin('p2', (1, 0), ([{'id': 'b-only', 'cards': ['b']}], []))
        self.assertEqual(refused['status'], 'rejected')
        self.assertEqual(refused['reason'], 'privacy')
        # Rejections persist nothing: the same issue number is free again.
        allowed = self.bulletin('p2', (1, 0), ([{'id': 'pair', 'cards': ['a', 'b']}], []))
        self.assertEqual(allowed['status'], 'published')

    def test_issue_readback_and_idempotent_retry(self):
        self.call('open-blind-round', {'round': 'r1', 'sheet': 'draft', 'cards': ['a', 'b']})
        request = {'round': 'r1', 'issue_no': 'p1',
                   'submissions': [{'party': 'kiln', 'minimum': 1, 'columns': [{'id': 'soak', 'cards': ['a', 'b']}]}]}
        first = self.call('publish-blind-bulletin', request)
        retry = self.call('publish-blind-bulletin', request)
        self.assertTrue(retry['replayed'])
        self.assertFalse(first['replayed'])
        read = self.reopen().dispatch('read-blind-bulletin', {'issue_no': 'p1'})[0]
        self.assertEqual(read['printed_columns'], first['printed_columns'])
        self.assertEqual(read['card_range'], ['a', 'b'])
        self.assertEqual([column['value'] for column in read['columns']], [1])

    def test_conflicting_retry_with_same_issue_number(self):
        self.call('open-blind-round', {'round': 'r1', 'sheet': 'draft', 'cards': ['a', 'b']})
        self.bulletin('p1', (1, 0), ([{'id': 'soak', 'cards': ['a', 'b']}], []))
        with self.assertRaises(ServiceError) as caught:
            self.bulletin('p1', (1, 0), ([{'id': 'other', 'cards': ['a', 'b']}], []))
        self.assertEqual(caught.exception.code, 'issue_conflict')

    def test_paired_submissions_are_checked_together(self):
        self.call('open-blind-round', {'round': 'r1', 'sheet': 'draft', 'cards': ['a', 'b']})
        # Two manuscripts: the first prints the pair; the second tries to pin b.
        result = self.call('publish-blind-bulletin', {
            'round': 'r1',
            'issues': [
                {'issue_no': 'p1', 'submissions': [
                    {'party': 'kiln', 'minimum': 1, 'columns': [{'id': 'pair', 'cards': ['a', 'b']}]}]},
                {'issue_no': 'p2', 'submissions': [
                    {'party': 'kiln', 'minimum': 1, 'columns': [{'id': 'b-only', 'cards': ['b']}]}]},
            ]})
        self.assertEqual(result['status'], 'rejected')
        self.assertEqual(result['batch'][0]['status'], 'rejected')

    def test_later_issue_uses_a_safe_mix_of_both_kinds(self):
        self.call('open-blind-round', {'round': 'r1', 'sheet': 'draft',
                                       'cards': ['a', 'b', 'c', 'd']})
        # Two safe process columns already pin the pair answer; adding the whole
        # family column keeps every circled card open.
        issue = self.bulletin('p1', (2, 1), (
            [{'id': 'k1', 'cards': ['a', 'b']}, {'id': 'k2', 'cards': ['c', 'd']}],
            [{'id': 'f-all', 'cards': ['a', 'b', 'c', 'd']}]))
        self.assertEqual(issue['status'], 'published')
        self.assertEqual(sorted(issue['printed_columns']), ['f-all', 'k1', 'k2'])
        self.assertEqual(issue['counts'], {'kiln': 2, 'proof': 1, 'total': 3})


class LookupWindowCompatibility(Harness):
    def test_window_on_demo_fixture(self):
        self.publish('e1', [clause('a'), clause('b', first='1020')], 0)
        self.publish('e2', [dict(clause('b', first='1100'), revision=2)], 1)
        result = self.call('compare-lookup-window',
                           {'query': QUERY, 'from_generation': 1, 'to_generation': 2})
        self.assertEqual(result['removed'], ['b'])
        self.assertEqual(result['added'], [])


class Surface(Harness):
    def test_cli_lists_new_actions(self):
        import subprocess
        import sys
        completed = subprocess.run([sys.executable, '-m', 'service', 'actions'],
                                   check=True, capture_output=True, text=True)
        actions = json.loads(completed.stdout)['actions']
        for name in ('open-proof-sheet', 'read-proof-sheet', 'open-blind-round',
                     'read-blind-round', 'publish-blind-bulletin', 'read-blind-bulletin'):
            self.assertIn(name, actions)

    def test_http_exposes_the_same_actions(self):
        from http.client import HTTPConnection
        from threading import Thread
        from service.http_api import ApiServer
        api = ApiServer(('127.0.0.1', 0), self.app)
        self.addCleanup(api.server_close)
        worker = Thread(target=api.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(api.shutdown)
        connection = HTTPConnection(*api.server_address, timeout=3)
        self.addCleanup(connection.close)
        connection.request('GET', '/v1/actions')
        response = connection.getresponse()
        self.assertEqual(response.status, 200)
        actions = json.loads(response.read())['actions']
        self.assertIn('publish-blind-bulletin', actions)

    def test_scenario_fixture_replays(self):
        from service.scenario import load_steps, play
        steps = load_steps(Path(__file__).resolve().parents[1] / 'fixtures' / 'north-kiln-blind.json')
        self.assertGreaterEqual(play(self.app, steps)['passed'], 9)
