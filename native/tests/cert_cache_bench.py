"""Small offline checks for the certified cache benchmark. No compiler needed."""
from itertools import permutations
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bench'))
from cert_cache import MODES, check_cache, order, summarize


def decision(cache_state, present=True):
    return dict(cacheSnapshotPresent=present, developmentEngine=dict(
        mode='development', certified=False, ok=True, incremental=dict(cache=cache_state)))


def rows(times):
    return [[dict(mode=k, validated=True, wallNs=round_times[k]) for k in order(i)]
            for i, round_times in enumerate(times)]


class TimingTests(unittest.TestCase):
    def test_cycle_balances_order(self):
        expected = list(permutations(MODES))
        self.assertCountEqual([order(i) for i in range(len(expected))], expected)

    def test_same_round_denominators_and_all_samples(self):
        # Median of warm/cold is 2. Ratio of medians would be 5.
        runs = rows([dict(off=5, cold=2, warm=4), dict(off=5, cold=10, warm=90),
                     dict(off=5, cold=100, warm=50)])
        summary = summarize(runs)
        comparison = summary['paired']['warm/cold']
        self.assertEqual(comparison['ratio'], dict(median=2, min=0.5, max=9, mad=1.5))
        self.assertEqual(comparison['deltaNs'], dict(median=2, min=-50, max=80, mad=52))
        self.assertEqual((comparison['slower'], comparison['faster'], comparison['ties']), (2, 1, 0))
        self.assertEqual(summary['wallNs']['warm'], dict(median=50, min=4, max=90, mad=40))
        self.assertEqual(summary['paired']['warm/off']['ratio']['median'], 10)
        self.assertEqual(summary['paired']['cold/off']['ratio']['median'], 2)

    def test_ties_and_even_median(self):
        data = [dict(off=n, cold=n, warm=n) for n in (3, 4)]
        summary = summarize(rows(data))
        self.assertEqual(summary['wallNs']['cold']['median'], 3.5)
        self.assertEqual(summary['paired']['warm/cold']['ties'], 2)

    def test_incomplete_or_invalid_run(self):
        run, = rows([dict(off=1, cold=2, warm=3)])
        for bad in ([], [run[:-1]], [run[::-1]], [run + run]):
            with self.assertRaises(ValueError):
                summarize(bad)
        for change in (dict(validated=False), dict(wallNs=False), dict(wallNs=0), dict(wallNs=-1)):
            with self.assertRaises(ValueError):
                summarize([[{**run[0], **change}, *run[1:]]])


class SnapshotTests(unittest.TestCase):
    sample = dict(bytes=100, sha256='a'*64)

    def test_three_states(self):
        check_cache('off', dict(cacheSnapshotPresent=None, developmentEngine=None), None, None)
        check_cache('cold', decision('written'), None, self.sample)
        check_cache('warm', decision('hit'), self.sample, self.sample.copy())

    def test_warm_requires_hit_and_identical_bytes(self):
        for state in ('written', 'bypass', 'unavailable'):
            with self.assertRaises(ValueError):
                check_cache('warm', decision(state), self.sample, self.sample)
        for after in (None, dict(self.sample, sha256='b'*64), dict(self.sample, bytes=0)):
            with self.assertRaises(ValueError):
                check_cache('warm', decision('hit'), self.sample, after)

    def test_only_published_empty_to_written_is_cold(self):
        for reply, before, after in [(decision('hit'), None, self.sample),
                                     (decision('written', False), None, self.sample),
                                     (decision('written'), self.sample, self.sample),
                                     (decision('written'), None, None)]:
            with self.assertRaises(ValueError):
                check_cache('cold', reply, before, after)

    def test_off_cannot_hide_cache_activity(self):
        with self.assertRaises(ValueError):
            check_cache('off', decision('hit'), self.sample, self.sample)


if __name__ == '__main__':
    unittest.main()
