"""Causal analysis (ADR-012 slice 3.8, SPEC INV-15).

Public interface:
- ``star_rating_rdd(gold_dir, start, end)``: regression discontinuity at the half-star
  rounding thresholds: does *showing* an extra half-star cause more demand next month?
"""

from kaizen.causal._rdd import star_rating_rdd

__all__ = ["star_rating_rdd"]
