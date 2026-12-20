from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import duckdb

from kaizen.spec import invariant_params

_RULE_REASONS = {"review_burst", "suspicious_low_price"}


def evaluate_gate(gold_dir: Path, labels: dict[str, str]) -> dict:
    """Score the whole anomaly gate (rules + forest) against known synthetic attacks.

    ``labels`` maps attacked product ids to their attack type; every other product in Gold
    is treated as clean. Recall = attacks flagged / attacks; FPR = clean flagged / clean.
    """
    gold_dir = Path(gold_dir)
    products = duckdb.sql(f"SELECT product_id, is_flagged FROM '{gold_dir}/dim_product.parquet'").fetchall()
    reasons: dict[str, set[str]] = defaultdict(set)
    for pid, reason in duckdb.sql(f"SELECT product_id, reason FROM '{gold_dir}/fact_anomaly_flag.parquet'").fetchall():
        reasons[pid].add(reason)

    flagged = {pid for pid, is_flagged in products if is_flagged}
    attacks = {pid for pid, _ in products if pid in labels}
    clean = {pid for pid, _ in products if pid not in labels}
    by_type: dict[str, list[bool]] = defaultdict(list)
    for pid in attacks:
        by_type[labels[pid]].append(pid in flagged)

    recall = len(attacks & flagged) / len(attacks) if attacks else 0.0
    fpr = len(clean & flagged) / len(clean) if clean else 0.0
    bar = invariant_params("INV-12")
    return {
        "n_attacks": len(attacks),
        "n_clean": len(clean),
        "recall": recall,
        "false_positive_rate": fpr,
        "recall_by_attack": {k: sum(v) / len(v) for k, v in sorted(by_type.items())},
        "caught_only_by_isolation_forest": sum(
            1 for pid in attacks & flagged if reasons[pid] and not (reasons[pid] & _RULE_REASONS)
        ),
        "passes_inv12": recall >= bar["min_recall_on_synthetic_attacks"]
        and fpr <= bar["max_false_positive_rate"],
    }
