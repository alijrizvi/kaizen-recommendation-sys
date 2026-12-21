"""Demand analytics (ADR-012): is a surge normal for the season, and is the seasonal shape stable?

Public interface:
- ``assess_surges(gold_dir, week_start)``: per-product Negative Binomial label for one week
  (normal / unusual / spurious / not_enough_history), per SPEC INV-09.
- ``seasonal_shape_test(gold_dir, year, category=None)``: chi-squared goodness of fit of a
  year's monthly review shape vs prior years, with Cohen's w, per SPEC INV-11.
- ``estimate_elasticity(gold_dir, start, end)``: cross-sectional log-log price elasticity per
  category with confidence intervals, per SPEC INV-14.
"""

from kaizen.demand._elasticity import estimate_elasticity
from kaizen.demand._seasonal import assess_surges
from kaizen.demand._shape import seasonal_shape_test

__all__ = ["assess_surges", "estimate_elasticity", "seasonal_shape_test"]
