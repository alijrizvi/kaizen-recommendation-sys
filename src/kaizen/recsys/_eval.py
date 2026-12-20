from __future__ import annotations

import math
from datetime import date
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from scipy import sparse

RELEVANT_RATING = 4.0


def ndcg_at_k(ranked: list[str], relevant: set[str], k: int = 5) -> float:
    """Binary-relevance NDCG@k: rewards hits, more so near the top of the list."""
    dcg = sum(1.0 / math.log2(i + 2) for i, item in enumerate(ranked[:k]) if item in relevant)
    ideal = sum(1.0 / math.log2(i + 2) for i in range(min(len(relevant), k)))
    return dcg / ideal if ideal else 0.0


def temporal_split(gold_dir: Path, cutoff: date) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Clean, real, unflagged reviews split by time (train < cutoff <= test)."""
    df = duckdb.sql(f"""
        SELECT r.user_id, r.product_id, r.rating, r.review_ts, r.is_clean
        FROM read_parquet('{gold_dir}/fact_review.parquet') AS r
        JOIN read_parquet('{gold_dir}/dim_product.parquet') AS p USING (product_id)
        WHERE r.is_clean AND NOT r.is_synthetic AND NOT p.is_flagged
    """).df()
    ts = pd.Timestamp(cutoff)
    return df[df["review_ts"] < ts].copy(), df[df["review_ts"] >= ts].copy()


def _popularity(train: pd.DataFrame) -> list[str]:
    liked = train[train["rating"] >= RELEVANT_RATING]
    return liked["product_id"].value_counts().sort_index().sort_values(ascending=False, kind="stable").index.tolist()


def _item_similarity(train: pd.DataFrame) -> tuple[sparse.csr_matrix, np.ndarray, dict, list[str]]:
    """User x item matrix and cosine item-item similarity (items x items, dense: ~2.8k x 2.8k)."""
    users = train["user_id"].unique()
    items = sorted(train["product_id"].unique())
    u_idx = {u: i for i, u in enumerate(users)}
    i_idx = {p: j for j, p in enumerate(items)}
    weights = np.where(train["rating"] >= RELEVANT_RATING, 1.0, 0.5)
    m = sparse.csr_matrix(
        (weights, (train["user_id"].map(u_idx), train["product_id"].map(i_idx))),
        shape=(len(users), len(items)),
    )
    m.sum_duplicates()
    norms = np.sqrt(np.asarray(m.multiply(m).sum(axis=0))).ravel()
    norms[norms == 0] = 1.0
    sim = (m.T @ m).toarray() / np.outer(norms, norms)
    np.fill_diagonal(sim, 0.0)
    return m, sim, u_idx, items


def _knn_rankings(train: pd.DataFrame, users: list[str], depth: int, batch: int = 2000) -> dict[str, list[str]]:
    """Item-kNN candidates (score > 0, best first) for the given users only, scored in batches.

    Only the users being ranked are scored: scoring every training user would need a dense
    (n_users x n_items) matrix, which does not fit in memory on the real data.
    """
    m, sim, u_idx, items = _item_similarity(train)
    rows = np.array([u_idx[u] for u in users], dtype=np.int64)
    out: dict[str, list[str]] = {}
    for start in range(0, len(rows), batch):
        scores = np.asarray(m[rows[start : start + batch]] @ sim)
        for offset, row in enumerate(scores):
            order = np.argsort(-row, kind="stable")[:depth]
            out[users[start + offset]] = [items[j] for j in order if row[j] > 0]
    return out


def _top_k(candidates: list[str], seen: set[str], k: int) -> list[str]:
    return [c for c in candidates if c not in seen][:k]


def evaluate_models(gold_dir: Path, cutoff: date, k: int = 5) -> dict:
    """Compare popularity vs item-kNN on NDCG@k, precision@k and catalog coverage."""
    train, test = temporal_split(Path(gold_dir), cutoff)
    relevant = (
        test[test["rating"] >= RELEVANT_RATING].groupby("user_id")["product_id"].apply(set).to_dict()
    )
    seen = train.groupby("user_id")["product_id"].apply(set).to_dict()
    eval_users = sorted(u for u in relevant if u in seen)
    catalog = duckdb.sql(
        f"SELECT count(*) FROM read_parquet('{gold_dir}/dim_product.parquet') WHERE NOT is_flagged"
    ).fetchall()[0][0]

    popular = _popularity(train)
    depth = k + max((len(seen[u]) for u in eval_users), default=0)  # enough to survive "seen" removal
    knn = _knn_rankings(train, eval_users, depth)
    results = {}
    for name in ("popularity", "item_knn"):
        ndcgs, precisions, shown = [], [], set()
        for u in eval_users:
            if name == "popularity":
                ranked = _top_k(popular, seen[u], k)
            else:
                ranked = _top_k(knn[u] + popular, seen[u], k)  # popularity fills gaps
            shown.update(ranked)
            ndcgs.append(ndcg_at_k(ranked, relevant[u], k))
            precisions.append(len(set(ranked) & relevant[u]) / k)
        results[name] = {
            f"ndcg@{k}": float(np.mean(ndcgs)) if ndcgs else 0.0,
            f"precision@{k}": float(np.mean(precisions)) if precisions else 0.0,
            "coverage": len(shown) / catalog if catalog else 0.0,
        }
    pop = results["popularity"][f"ndcg@{k}"]
    results["n_eval_users"] = len(eval_users)
    results["ndcg_lift_vs_popularity"] = (results["item_knn"][f"ndcg@{k}"] - pop) / pop if pop else None
    return results
