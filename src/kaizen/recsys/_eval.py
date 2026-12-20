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


def _item_knn_scores(train: pd.DataFrame) -> tuple[dict[str, np.ndarray], list[str]]:
    """Cosine item-item similarity on the user x item matrix; score = sum of similarities."""
    users = sorted(train["user_id"].unique())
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
    user_scores = {u: np.asarray(m[u_idx[u]] @ sim).ravel() for u in users}
    return user_scores, items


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
    knn_scores, items = _item_knn_scores(train)
    results = {}
    for name in ("popularity", "item_knn"):
        ndcgs, precisions, shown = [], [], set()
        for u in eval_users:
            if name == "popularity":
                ranked = _top_k(popular, seen[u], k)
            else:
                order = np.argsort(-knn_scores[u], kind="stable")
                knn_ranked = [items[j] for j in order if knn_scores[u][j] > 0]
                ranked = _top_k(knn_ranked + popular, seen[u], k)  # popularity fills gaps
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
