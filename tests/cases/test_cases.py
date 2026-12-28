import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from scenarios import CASES, SCENARIOS, play  # noqa: E402


def test_the_set_is_complete():
    assert [sum(c["group"] == g for c in CASES) for g in ("valid", "failure", "attack")] == [15, 30, 15]
    assert {c["id"] for c in CASES} == set(SCENARIOS)


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_case(case):
    passed, what = play(case)
    assert passed, f"expected {case['expect']}, got {what}"
