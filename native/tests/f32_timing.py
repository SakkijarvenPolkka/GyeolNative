"""Reject nonpositive speedup denominators without losing raw timing evidence."""
from copy import deepcopy
from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'bench'))
from f32_dense import timing_summary


def sample(p43, f64, f32, wide):
    return {name: dict(oneMs=100, totalMs=100+2*extra, extraMs=extra)
            for name, extra in zip(('P43', 'f64', 'f32', 'wide'), (p43, f64, f32, wide))}


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run with Python assertions enabled')
    rows = [sample(6, 4, 2, 1), sample(-1, 90, 1, 1), sample(1, 1, 0, 2), sample(8, 4, 2, 1)]
    original = deepcopy(rows)
    summary = timing_summary(rows)
    assert rows == original
    assert summary['pairedTrials'] == [0, 3]
    assert summary['ms']['f64']['extraMs']['median'] == 4
    assert summary['ms']['f32']['extraMs']['median'] == 1.5
    assert summary['pairedSpeedup']['P43/f32']['median'] == 3.5
    assert summary['pairedSpeedup']['f64/wide']['median'] == 4
    assert timing_summary(rows[:3])['pairedSpeedup'] == {}
    assert timing_summary(rows[1:3])['pairedSpeedup'] == {}
    assert timing_summary([]) == {}
    for row in rows:
        row.pop('P43')
    shorter = timing_summary(rows)
    assert shorter['pairedTrials'] == [0, 1, 3]
    assert set(shorter['pairedSpeedup']) == {'f64/f32', 'f64/wide'}
    assert shorter['pairedSpeedup']['f64/f32']['median'] == 2
    print(json.dumps(dict(passed=12, pairedTrials=summary['pairedTrials'])))
