"""Batch-level data quality (ADR-011 middle gate, SPEC INV-13).

Public interface:
- ``psi(baseline, latest)``: Population Stability Index of one feature.
- ``drift_report(gold_dir, as_of)``: latest window vs baseline window, per monitored feature,
  plus a review-volume check. Alerts mark the run for review; they never stop training.
- ``category_audit(bronze_dir, silver_dir)``: what landed in each Kaizen category (catches
  taxonomy leaks such as Kindle novels in Tablets & E-readers).
"""

from kaizen.quality._audit import category_audit
from kaizen.quality._drift import drift_report, psi

__all__ = ["category_audit", "drift_report", "psi"]
