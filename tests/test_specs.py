"""Spec-integrity tests: keep SPEC, guardrails, the semantic model and the ADR index consistent.

These guard the "one source of truth per rule" decision (ADR-007): if a guardrail points at a
SPEC invariant that doesn't exist, or a metric is defined twice, CI fails.
"""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SEVERITIES = {"hard", "soft", "warn"}


def _load(rel: str) -> dict:
    return yaml.safe_load((ROOT / rel).read_text())


def _spec_ids() -> set[str]:
    return {inv["id"] for inv in _load("docs/SPEC.yaml")["invariants"]}


def test_spec_invariants_are_unique_and_complete():
    invariants = _load("docs/SPEC.yaml")["invariants"]
    ids = [inv["id"] for inv in invariants]
    assert len(ids) == len(set(ids)), "duplicate SPEC invariant ids"
    for inv in invariants:
        assert inv.get("rule") and inv.get("on_violation"), f"{inv['id']} needs rule + on_violation"


def test_guardrails_reference_existing_spec_rules_and_valid_severities():
    guardrails = _load("config/guardrails.yaml")
    spec_ids = _spec_ids()
    for layer, rules in guardrails.items():
        for rule in rules:
            assert rule.get("severity") in SEVERITIES, f"{layer}/{rule['name']}: bad severity"
            ref = rule.get("spec_ref")
            if ref is not None:
                assert ref in spec_ids, f"{layer}/{rule['name']}: unknown spec_ref {ref}"


def test_semantic_model_names_are_unique():
    model = _load("semantic/metrics.yml")["semantic_model"]
    for section in ("entities", "dimensions", "measures", "metrics"):
        names = [item["name"] for item in model[section]]
        assert len(names) == len(set(names)), f"duplicate names in {section}"
    assert all(entity.get("key") for entity in model["entities"]), "every entity needs a join key"


def test_every_adr_file_is_listed_in_the_index():
    adr_dir = ROOT / "docs" / "adr"
    index = (adr_dir / "README.md").read_text()
    for adr in adr_dir.glob("ADR-*.md"):
        assert adr.name in index, f"{adr.name} missing from docs/adr/README.md"
