"""The off state preserves every existing kernel column on each basis and economy."""

import json
import sys

import pytest

from .p5_fingerprint import FIXTURE, hashes, projections

BASES = ("reserving", "be", "mc")


def off_state_differences(expected, actual):
    differences = set()
    for key, digest in expected.items():
        # A formerly shared formula may now have separate instances. In the
        # off state each instance must match the original shared bytes.
        labels = (key,) if key in actual or "@" in key else tuple(f"{key}@{b}" for b in BASES)
        differences.update(label for label in labels if actual.get(label) != digest)
    return differences


@pytest.mark.skipif(
    sys.platform != "win32",
    reason="The hashes were recorded on Windows. Other platforms' math libraries can "
    "round transcendental functions differently in the last bit.",
)
def test_p5_off_state_fingerprint(tmp_path, par_kernel):
    baseline = json.loads(FIXTURE.read_text(encoding="utf-8"))
    seen = set()
    for economy, grids in projections(tmp_path, par_kernel):
        seen.add(economy)
        actual = hashes(grids)
        expected = baseline[economy]
        assert off_state_differences(expected, actual) == set(), economy
    assert seen == set(baseline)
