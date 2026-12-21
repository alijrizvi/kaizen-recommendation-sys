"""Batch-level data quality (ADR-011 middle gate, SPEC INV-13).

Public interface:
- ``psi(baseline, latest)``: Population Stability Index of one feature.
- ``drift_report(gold_dir, as_of)``: latest window vs baseline window, per monitored feature,
  plus a review-volume check. Alerts mark the run for review; they never stop training.
"""

from kaizen.quality._drift import drift_report, psi

__all__ = ["drift_report", "psi"]
