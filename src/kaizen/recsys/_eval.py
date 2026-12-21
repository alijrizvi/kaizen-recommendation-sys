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


def clean_reviews(gold_dir: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Clean, real reviews of unflagged products, plus those products' attributes."""
    reviews = duckdb.sql(f"""
        SELECT r.user_id, r.product_id, r.rating, r.review_ts, r.is_clean
        FROM read_parquet('{gold_dir}/fact_review.parquet') AS r
        JOIN read_parquet('{gold_dir}/dim_product.parquet') AS p USING (product_id)
        WHERE r.is_clean AND NOT r.is_synthetic AND NOT p.is_flagged
    """).df()
    products = duckdb.sql(f"""
        SELECT product_id, category, CAST(price AS DOUBLE) AS price
        FROM read_parquet('{gold_dir}/dim_product.parquet') WHERE NOT is_flagged
    """).df()
    return reviews, products


def temporal_split(gold_dir: Path, cutoff: date) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Clean, real, unflagged reviews split by time (train < cutoff <= test)."""
    df, _ = clean_reviews(Path(gold_dir))
    ts = pd.Timestamp(cutoff)
    return df[df["review_ts"] < ts].copy(), df[df["review_ts"] >= ts].copy()


def _popularity(train: pd.DataFrame) -> list[str]:
    liked = train[train["rating"] >= RELEVANT_RATING]
    return liked["product_id"].value_counts().sort_index().sort_values(ascending=False, kind="stable").index.tolist()


def item_similarity(train: pd.DataFrame) -> tuple[sparse.csr_matrix, np.ndarray, dict, list[str]]:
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
    """Top-``depth`` unseen item-kNN products (score > 0, best first) for the given users only.

    Memory stays flat as the data grows: only the users being ranked are scored, in batches,
    and already-reviewed products are masked *before* taking the top, so each user's list has
    at most ``depth`` entries (not depth + their whole history).
    """
    m, sim, u_idx, items = item_similarity(train)
    item_arr = np.array(items)
    rows = np.array([u_idx[u] for u in users], dtype=np.int64)
    out: dict[str, list[str]] = {}
    for start in range(0, len(rows), batch):
        block = m[rows[start : start + batch]]
        scores = np.asarray(block @ sim)
        r, c = block.nonzero()
        scores[r, c] = 0.0                                  # seen products never come back
        top = np.argsort(-scores, axis=1, kind="stable")[:, :depth]
        picked = np.take_along_axis(scores, top, axis=1)
        for offset in range(len(top)):
            out[users[start + offset]] = item_arr[top[offset][picked[offset] > 0]].tolist()
    return out


def _top_k(candidates: list[str], seen: set[str], k: int) -> list[str]:
    return [c for c in candidates if c not in seen][:k]


def _score(rankings: dict[str, list[str]], relevant: dict[str, set[str]], k: int, catalog: int) -> dict:
    ndcgs = [ndcg_at_k(r, relevant[u], k) for u, r in rankings.items()]
    precisions = [len(set(r) & relevant[u]) / k for u, r in rankings.items()]
    shown = {p for r in rankings.values() for p in r}
    return {
        f"ndcg@{k}": float(np.mean(ndcgs)) if ndcgs else 0.0,
        f"precision@{k}": float(np.mean(precisions)) if precisions else 0.0,
        "coverage": len(shown) / catalog if catalog else 0.0,
    }


def _rerank(gold_dir: Path, cutoff: date, eval_users: list[str], k: int, chunk: int = 20_000) -> tuple[dict[str, list[str]], dict] | None:
    """Rank kNN candidates with the calibrated forest; returns rankings + calibration report."""
    from kaizen.recsys._reranker import calibration_report, candidates, features, train_reranker
    from kaizen.spec import invariant_params

    params = invariant_params("INV-10")
    reviews, products = clean_reviews(Path(gold_dir))
    t = pd.Timestamp(cutoff)
    model = train_reranker(reviews, products, fit_time=t - pd.Timedelta(days=params["horizon_days"]))
    if model is None:
        return None
    history = reviews[reviews["review_ts"] < t]
    window = reviews[(reviews["review_ts"] >= t) & (reviews["review_ts"] < t + pd.Timedelta(days=params["horizon_days"]))]
    bought = set(zip(window["user_id"], window["product_id"]))
    shoppers = set(window["user_id"])
    rankings: dict[str, list[str]] = {}
    probs, labels = [], []
    for start in range(0, len(eval_users), chunk):        # bounded memory: 20k users x 50 rows at a time
        cands = candidates(history, eval_users[start : start + chunk], params["candidates_per_user"])
        x = features(reviews, products, cands, t)
        x["p"] = model.predict(x)
        # Calibrate on the population the % is defined for: users who shop in the horizon
        # (training uses the same conditioning). Ranking quality still uses every eval user.
        active = x["user_id"].isin(shoppers).to_numpy()
        probs.append(x.loc[active, "p"].to_numpy())
        labels.append(np.array([pair in bought for pair in zip(x.loc[active, "user_id"], x.loc[active, "product_id"])]))
        ranked = x.sort_values(["user_id", "p", "knn_rank"], ascending=[True, False, True], kind="stable")
        rankings.update(ranked.groupby("user_id").head(k).groupby("user_id")["product_id"].agg(list).to_dict())
    p_all = np.concatenate(probs) if probs else np.array([])
    y_all = np.concatenate(labels) if labels else np.array([])
    info = {**calibration_report(p_all, y_all), "train_rows": model.n_train_rows,
            "train_base_rate": model.train_base_rate}
    return {u: rankings.get(u, []) for u in eval_users}, info


def evaluate_models(gold_dir: Path, cutoff: date, k: int = 5, include_reranker: bool = True) -> dict:
    """Compare popularity, item-kNN and the calibrated forest re-ranker on NDCG@k,
    precision@k and catalog coverage (same users, same relevant items for every model)."""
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
    knn = _knn_rankings(train, eval_users, k)
    results = {
        "popularity": _score({u: _top_k(popular, seen[u], k) for u in eval_users}, relevant, k, catalog),
        # popularity fills gaps when a user has fewer than k kNN candidates
        "item_knn": _score({u: _top_k(knn[u] + popular, seen[u], k) for u in eval_users}, relevant, k, catalog),
    }
    pop, knn_ndcg = results["popularity"][f"ndcg@{k}"], results["item_knn"][f"ndcg@{k}"]
    results["n_eval_users"] = len(eval_users)
    results["ndcg_lift_vs_popularity"] = (knn_ndcg - pop) / pop if pop else None
    if include_reranker:
        reranked = _rerank(Path(gold_dir), cutoff, eval_users, k)
        if reranked is None:
            results["rf_reranker"] = {"status": "insufficient_data"}
        else:
            rankings, calibration = reranked
            results["rf_reranker"] = {**_score(rankings, relevant, k, catalog), "calibration": calibration}
            rf = results["rf_reranker"][f"ndcg@{k}"]
            results["ndcg_lift_rf_vs_knn"] = (rf - knn_ndcg) / knn_ndcg if knn_ndcg else None
            results["ndcg_lift_rf_vs_popularity"] = (rf - pop) / pop if pop else None
    return results


def ablation_study(
    gold_dir: Path, cutoff: date, k: int = 5, max_eval_users: int = 20_000, max_train_users: int = 8_000, seed: int = 42
) -> dict:
    """Why does the re-ranker win? Retrain without each feature group and re-measure NDCG@k.

    Same users, candidates and relevant items as ``evaluate_models``. The drop when a group
    is removed is how much the model relies on it (groups can substitute for each other, so
    drops need not add up to the total). Evaluation uses a seeded sample of at most
    ``max_eval_users`` users and trains on ``max_train_users`` users with 100 trees: ablation
    compares groups, and every variant shares the same samples, so the comparison stays fair
    while the cost stays a few minutes at any scale (the full model is not rebuilt here).
    """
    from kaizen.recsys._reranker import FEATURE_GROUPS, FEATURES, candidates, features, ranking_forest, training_data
    from kaizen.spec import invariant_params

    params = invariant_params("INV-10")
    reviews, products = clean_reviews(Path(gold_dir))
    t = pd.Timestamp(cutoff)
    train, test = reviews[reviews["review_ts"] < t], reviews[reviews["review_ts"] >= t]
    relevant = test[test["rating"] >= RELEVANT_RATING].groupby("user_id")["product_id"].apply(set).to_dict()
    seen = train.groupby("user_id")["product_id"].apply(set).to_dict()
    eval_users = sorted(u for u in relevant if u in seen)
    if len(eval_users) > max_eval_users:
        eval_users = sorted(np.random.default_rng(seed).choice(eval_users, max_eval_users, replace=False).tolist())
    data = training_data(reviews, products, fit_time=t - pd.Timedelta(days=params["horizon_days"]),
                         max_users=max_train_users, seed=seed)
    if data is None or not eval_users:
        return {"status": "insufficient_data"}
    x_train, y_train = data
    x_eval = features(reviews, products, candidates(train, eval_users, params["candidates_per_user"]), t)
    catalog = int(products["product_id"].nunique())

    def ndcg_with(feature_names: list[str]) -> float:
        model = ranking_forest(x_train, y_train, feature_names, n_estimators=100)
        scored = x_eval.assign(p=model.predict_proba(x_eval[feature_names].to_numpy())[:, 1])
        ranked = scored.sort_values(["user_id", "p", "knn_rank"], ascending=[True, False, True], kind="stable")
        rankings = ranked.groupby("user_id").head(k).groupby("user_id")["product_id"].agg(list).to_dict()
        return _score({u: rankings.get(u, []) for u in eval_users}, relevant, k, catalog)[f"ndcg@{k}"]

    full = ndcg_with(FEATURES)
    without = {}
    for group, cols in FEATURE_GROUPS.items():
        score = ndcg_with([f for f in FEATURES if f not in cols])
        without[group] = {"ndcg": round(score, 5), "drop_pct": round((full - score) / full * 100, 1) if full else None}
    return {
        "k": k,
        "n_eval_users": len(eval_users),
        "full_ndcg": round(full, 5),
        "without_group": without,
        "n_train_rows": len(x_train),
        "note": "Uncalibrated forests (ranking only); same users and relevant items as evaluate_models.",
    }
