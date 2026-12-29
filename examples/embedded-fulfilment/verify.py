"""Exercise already compiled application and probe classes. Never compile or build here."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing

ROOT = Path(__file__).resolve().parent
LIB = ROOT.parents[1] / 'zooglass/embedded/target/proof/lib'
APP = 'example.Fulfilment'
PROBE = 'example.DeliveryProbe'


class DeliveryTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name) / 'run'

    def invoke(self, command, expected=0):
        probe = command in {'before', 'after', 'inspect', 'invalid'}
        args = ['configuration.json', str(self.directory)]
        classes = ['target/classes', str(LIB / '*')]
        if probe:
            classes.append('target/test-classes')
        result = subprocess.run(['java', '--enable-native-access=ALL-UNNAMED', '-cp', os.pathsep.join(classes),
                                 PROBE if probe else APP, *(args + [command] if probe else [command] + args)],
                                cwd=ROOT, text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result.stdout.splitlines()

    def rows(self, table):
        file = self.directory / 'fulfilment.sqlite'
        with closing(sqlite3.connect(file.as_uri() + '?mode=rw', uri=True)) as db:
            return db.execute(f'SELECT * FROM {table} ORDER BY 1, 2').fetchall()

    def check_complete(self, fourth="reserved"):
        self.assertEqual(self.invoke('inspect'), ['cursor 5 pending 0', 'empty'])
        self.assertEqual(self.rows('orders'), [('order-42', 5, 0)])
        actions = [(4, 'order-42', 'review'), (5, 'order-42', 'withdraw')] if fourth == 'reserved' else []
        self.assertEqual(self.rows('reviews'), actions)
        inbox = self.rows('inbox')
        self.assertEqual([key for _, key, _ in inbox], [1, 2, 3, 4, 5])
        self.assertEqual(len({feed for feed, _, _ in inbox}), 1)
        snapshots = [json.loads(text)['snapshot'] for _, _, text in inbox]
        self.assertEqual([s['data'] for s in snapshots[:2]], [{}, {}])
        self.assertEqual([s['data']['stock']['state'] for s in snapshots[2:]], ['held', fourth, 'held'])
        self.assertEqual([s['version'] for s in snapshots], [1, 2, 3, 4, 5])
        self.assertEqual([s['status']['publication'] for s in snapshots],
                         ['waiting', 'waiting', 'ready', 'ready', 'ready'])
        return snapshots

    def interrupt(self, boundary, code, committed):
        self.invoke('reserved')
        self.invoke(boundary, code)
        cursor, head = self.invoke('inspect')
        self.assertEqual(cursor, 'cursor 3 pending 2')
        self.assertEqual(json.loads(head)['offset'], 4)
        self.assertEqual(len(self.rows('inbox')), 4 if committed else 3)
        self.assertEqual(self.rows('orders'), [('order-42', 4, 1) if committed else ('order-42', 3, 0)])
        self.assertEqual(self.rows('reviews'), [(4, 'order-42', 'review')] if committed else [])
        if committed:
            self.assertEqual(self.rows('inbox')[-1][2], head)
        result = self.invoke('drain')
        self.assertEqual(result[0], '4 already applied' if committed else '4 review order-42')
        self.check_complete()
        self.assertEqual(self.invoke('drain'), ['Acknowledged through 5'])

    def test_death_before_destination_commit(self):
        self.interrupt('before', 71, False)

    def test_death_after_destination_commit_before_ack(self):
        self.interrupt('after', 72, True)

    def test_same_final_state_without_a_reservation(self):
        self.invoke('reserved')
        self.invoke('drain')
        reserved = self.check_complete()
        self.directory = self.directory.with_name('alternative')
        self.invoke('unavailable')
        self.invoke('drain')
        unavailable = self.check_complete('unavailable')
        self.assertEqual(reserved[2], unavailable[2])
        self.assertEqual(reserved[4], unavailable[4])

    def test_suppressed_review_cannot_be_acknowledged(self):
        self.reject_review('IGNORE')

    def test_failed_work_rolls_back_inbox_and_order(self):
        self.reject_review("ABORT, 'review failed'")

    def reject_review(self, reason):
        self.invoke('reserved')
        with closing(sqlite3.connect(self.directory / 'fulfilment.sqlite')) as db:
            db.execute(f"""CREATE TRIGGER reject BEFORE INSERT ON reviews
                          BEGIN SELECT RAISE({reason}); END""")
            self.invoke('drain', 1)
            self.assertEqual(self.invoke('inspect')[0], 'cursor 3 pending 2')
            self.assertEqual(len(self.rows('inbox')), 3)
            self.assertEqual(self.rows('orders'), [('order-42', 3, 0)])
            self.assertEqual(self.rows('reviews'), [])
            db.execute('DROP TRIGGER reject')
        self.invoke('drain')
        self.check_complete()

    def test_missing_or_unrelated_destination_is_not_bootstrapped(self):
        self.invoke('reserved')
        file = self.directory / 'fulfilment.sqlite'
        saved = file.rename(self.directory / 'saved.sqlite')
        self.invoke('drain', 1)
        self.assertFalse(file.exists())
        with closing(sqlite3.connect(file)) as other, closing(sqlite3.connect(saved)) as original:
            original.backup(other)
            other.execute("UPDATE source SET feed='00000000-0000-0000-0000-000000000001'")
            other.commit()
        self.invoke('drain', 1)
        self.assertEqual(self.rows('inbox'), [])
        saved.replace(file)
        self.assertEqual(self.invoke('inspect')[0], 'cursor 0 pending 5')

    def test_stale_destination_cannot_skip_acknowledged_work(self):
        self.invoke('reserved')
        file = self.directory / 'fulfilment.sqlite'
        backup = self.directory / 'previous.sqlite'
        with closing(sqlite3.connect(file)) as original, closing(sqlite3.connect(backup)) as previous:
            original.backup(previous)
        self.invoke('after', 72)
        current = file.rename(self.directory / 'current.sqlite')
        backup.rename(file)
        self.invoke('drain', 1)
        self.assertEqual(self.rows('inbox'), [])
        current.replace(file)
        self.assertEqual(self.invoke('inspect')[0], 'cursor 3 pending 2')
        self.invoke('drain')
        self.check_complete()

    def test_wrong_feed_gap_and_conflict_leave_head_available(self):
        self.invoke('reserved')
        self.invoke('invalid')
        self.assertEqual(self.invoke('inspect')[0], 'cursor 0 pending 5')
        self.assertEqual(self.invoke('drain')[0], '1 already applied')
        self.check_complete()


if __name__ == '__main__':
    unittest.main()
