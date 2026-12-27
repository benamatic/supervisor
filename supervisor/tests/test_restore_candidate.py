import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import routed
import staged_candidate


class RestoreCandidateTests(unittest.TestCase):
    def test_preserves_success_and_seeds_only_after_both_misses(self):
        args = (object(), {}, Path('root'), {}, {}, {'id': 'T'}, Path('stage'))
        for standard, guest, expected, restore_calls, guest_calls in (
            ({'standard': True}, None, {'standard': True}, 1, 0),
            (None, {'guest': True}, {'guest': True}, 1, 1),
            (None, None, None, 2, 1),
        ):
            with self.subTest(standard=standard, guest=guest), \
                 patch.object(routed, 'gate_identity', return_value='gate'), \
                 patch.object(staged_candidate, 'restore', side_effect=[standard, None]) as restore, \
                 patch.object(routed, 'restore_guest_retry', return_value=guest) as retry:
                self.assertEqual(routed.restore_candidate(*args), expected)
                self.assertEqual(restore.call_count, restore_calls)
                self.assertEqual(retry.call_count, guest_calls)
                if restore_calls == 2:
                    self.assertTrue(restore.call_args.kwargs['seed'])
