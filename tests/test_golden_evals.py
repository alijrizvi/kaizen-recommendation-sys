"""CI gate for the golden evals (INV-16): replay every recorded cassette with today's code.

Free: no API calls, no data. Skips until the first recording lands in evals/cassettes/.
Fails when a cassette is missing or stale (prompts, tools or models changed: re-record),
or when any group falls below its SPEC bar.
"""

from __future__ import annotations

import json
import re

import pytest

from kaizen.evals import is_stale, load_cassettes, load_golden, replay_case, score_case, scorecard

CASSETTES = load_cassettes()
pytestmark = pytest.mark.skipif(not CASSETTES, reason="golden evals not recorded yet (scripts/record_evals.py)")


def test_every_golden_case_has_a_fresh_cassette():
    missing = [c["id"] for c in load_golden() if c["id"] not in CASSETTES]
    stale = [k for k, cas in CASSETTES.items() if is_stale(cas)]
    assert not missing, f"no recording for {missing}: run scripts/record_evals.py --only {','.join(missing)}"
    assert not stale, f"stale recordings {stale}: prompts/tools/models changed, re-record them"


def test_cassettes_hold_no_pii():
    email = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
    for key, cas in CASSETTES.items():
        assert not email.search(json.dumps(cas)), key                     # INV-05


def test_golden_scorecard_meets_spec_bars():
    rows, failures = [], []
    for case in load_golden():
        cas = CASSETTES.get(case["id"])
        if cas is None:
            continue
        verdict = score_case(case, replay_case(cas), cas)
        rows.append(verdict)
        failures += [f"{case['id']}:{g}" for g, v in verdict.items() if v is False]
    card = scorecard(rows)
    assert card["ok"], f"{card['reason']} {json.dumps(card['groups'])} failures={failures}"
