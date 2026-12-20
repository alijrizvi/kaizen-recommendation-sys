"""Anomaly gate v2 (ADR-011 row level, ADR-012 slice 3.4).

Public interface:
- ``score_products(silver_dir, ...)``: Isolation Forest over product features; writes
  ``anomaly_scores.parquet`` next to Silver so ``gold.sql`` can merge it with the rules.
- ``burst_independence_test(gold_dir, ...)``: chi-squared test, verified share vs high-volume days.
- ``write_attack_scenario(source_dir, ...)``: synthetic attacks with known labels (ADR-009).
- ``evaluate_gate(gold_dir, labels)``: recall and false-positive rate vs SPEC INV-12.
"""

from kaizen.anomaly._evaluate import evaluate_gate
from kaizen.anomaly._forest import score_products
from kaizen.anomaly._stats import burst_independence_test
from kaizen.anomaly._synthetic import write_attack_scenario

__all__ = ["burst_independence_test", "evaluate_gate", "score_products", "write_attack_scenario"]
