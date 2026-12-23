"""Recommender baselines + offline evaluation (Phase 3, slice 1).

Public interface: ``temporal_split``, ``evaluate_models``, ``ndcg_at_k``, ``ablation_study``, ``score_users`` (batch recommendations).
Models: popularity (the bar to beat), item-kNN collaborative filtering, and a calibrated
Random Forest re-ranker over the kNN shortlist (the "best match %", SPEC INV-10).
Evaluation: train on reviews before a cutoff date, test on reviews after it (no leakage,
INV-06); relevant items = products the user rated >= 4 after the cutoff.
"""

from kaizen.recsys._batch import score_users
from kaizen.recsys._eval import ablation_study, evaluate_models, ndcg_at_k, temporal_split

__all__ = ["ablation_study", "evaluate_models", "ndcg_at_k", "score_users", "temporal_split"]
