"""Calibrated Random Forest re-ranker: the "best match %" (ADR-012 slice 3.6, SPEC INV-10).

Two stages, the standard industry pattern: item-kNN shortlists unseen products per user,
then a Random Forest *classifier* estimates P(user reviews the product within the horizon),
our proxy for buying. Probabilities are calibrated (isotonic, user-grouped folds) because
raw forest scores are overconfident; a % is shown only if calibration passes (INV-10).

Interpretation: reviews only exist for people who shopped, so the % reads as
"if you buy something in the next 90 days, the chance it is this product".
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import GroupKFold

from kaizen.recsys._eval import RELEVANT_RATING, item_similarity
from kaizen.spec import invariant_params

FEATURES = [
    "knn_score",             # collaborative signal: similarity to what the user reviewed
    "knn_rank",              # position in the kNN shortlist
    "item_log_n_365",        # product popularity over the last year
    "item_trend",            # last 90 days vs the 90 before (log ratio)
    "item_avg_rating",
    "item_age_days",         # days since the product's first review
    "log_price",
    "user_log_n",            # how much history the user has
    "user_days_since_last",  # recency of the user's last review
    "user_cat_share",        # share of the user's reviews in this product's category
    "log_price_vs_user",     # price vs the median price the user usually pays
]


# Groups for ablation: each feature belongs to exactly one (checked by a test).
FEATURE_GROUPS = {
    "collaborative": ["knn_score", "knn_rank"],
    "popularity_trend": ["item_log_n_365", "item_trend", "item_age_days"],
    "quality": ["item_avg_rating"],
    "price": ["log_price", "log_price_vs_user"],
    "user_context": ["user_log_n", "user_days_since_last", "user_cat_share"],
}


def candidates(history: pd.DataFrame, users: list[str], n: int, batch: int = 2000) -> pd.DataFrame:
    """Top-``n`` unseen products per user by kNN score; popularity breaks ties and fills gaps."""
    m, sim, u_idx, items = item_similarity(history)
    item_arr = np.array(items)
    liked = history.loc[history["rating"] >= RELEVANT_RATING, "product_id"].value_counts()
    pop = liked.reindex(items, fill_value=0).to_numpy(dtype=float)
    pop_norm = pop / pop.max() if pop.max() > 0 else pop
    known = [u for u in users if u in u_idx]
    frames = []
    for start in range(0, len(known), batch):
        chunk = known[start : start + batch]
        rows = m[[u_idx[u] for u in chunk]]
        scores = np.asarray(rows @ sim)
        adjusted = scores + pop_norm * 1e-9          # tiny tie-breaker, never beats a real kNN score
        r, c = rows.nonzero()
        adjusted[r, c] = -np.inf                     # never recommend what they already reviewed
        top = min(n, len(items))
        idx = np.argsort(-adjusted, axis=1, kind="stable")[:, :top]
        picked = np.take_along_axis(adjusted, idx, axis=1)
        keep = np.isfinite(picked)
        frames.append(pd.DataFrame({
            "user_id": np.repeat(chunk, top)[keep.ravel()],
            "product_id": item_arr[idx][keep],
            "knn_score": np.take_along_axis(scores, idx, axis=1)[keep],
            "knn_rank": np.tile(np.arange(1, top + 1), len(chunk))[keep.ravel()].astype(float),
        }))
    if not frames:
        return pd.DataFrame(columns=["user_id", "product_id", "knn_score", "knn_rank"])
    return pd.concat(frames, ignore_index=True)


def features(reviews: pd.DataFrame, products: pd.DataFrame, cands: pd.DataFrame, t: pd.Timestamp) -> pd.DataFrame:
    """Feature rows for (user, product) candidates using only reviews before ``t`` (INV-06)."""
    h = reviews[reviews["review_ts"] < t].merge(products[["product_id", "category", "price"]], on="product_id", how="left")
    age = (t - h["review_ts"]).dt.days
    item = h.assign(n365=age <= 365, n90=age <= 90, prev90=(age > 90) & (age <= 180)).groupby("product_id").agg(
        n365=("n365", "sum"), n90=("n90", "sum"), prev90=("prev90", "sum"),
        item_avg_rating=("rating", "mean"), first=("review_ts", "min"),
    )
    item["item_log_n_365"] = np.log1p(item["n365"])
    item["item_trend"] = np.log1p(item["n90"]) - np.log1p(item["prev90"])
    item["item_age_days"] = (t - item["first"]).dt.days.astype(float)
    user = h.groupby("user_id").agg(user_n=("product_id", "size"), last=("review_ts", "max"), user_price=("price", "median"))
    user["user_log_n"] = np.log1p(user["user_n"])
    user["user_days_since_last"] = (t - user["last"]).dt.days.astype(float)
    cat_share = (h.groupby(["user_id", "category"]).size() / h.groupby("user_id").size()).rename("user_cat_share")

    prod = products[["product_id", "category", "price"]].copy()
    prod["price"] = prod["price"].fillna(prod.groupby("category")["price"].transform("median"))
    out = (
        cands.merge(prod, on="product_id", how="left")
        .merge(item[["item_log_n_365", "item_trend", "item_avg_rating", "item_age_days"]], on="product_id", how="left")
        .merge(user[["user_log_n", "user_days_since_last", "user_price"]], on="user_id", how="left")
        .merge(cat_share.reset_index(), on=["user_id", "category"], how="left")
    )
    global_rating = float(h["rating"].mean()) if len(h) else 4.0
    out["item_avg_rating"] = out["item_avg_rating"].fillna(global_rating)
    out["log_price"] = np.log1p(out["price"].astype(float))
    out["log_price_vs_user"] = np.log(out["price"].astype(float) / out["user_price"].astype(float))
    out[FEATURES] = out[FEATURES].astype(float).replace([np.inf, -np.inf], np.nan).fillna(0.0)
    return out


def _labels(reviews: pd.DataFrame, cands: pd.DataFrame, start: pd.Timestamp, horizon_days: int) -> np.ndarray:
    window = reviews[(reviews["review_ts"] >= start) & (reviews["review_ts"] < start + pd.Timedelta(days=horizon_days))]
    bought = set(zip(window["user_id"], window["product_id"]))
    return np.array([pair in bought for pair in zip(cands["user_id"], cands["product_id"])])


@dataclass
class Reranker:
    model: CalibratedClassifierCV
    fit_time: pd.Timestamp
    n_train_rows: int
    train_base_rate: float

    def predict(self, x: pd.DataFrame) -> np.ndarray:
        return self.model.predict_proba(x[FEATURES].to_numpy())[:, 1]


def training_data(
    reviews: pd.DataFrame,
    products: pd.DataFrame,
    fit_time: pd.Timestamp,
    max_users: int = 20_000,
    seed: int = 42,
) -> tuple[pd.DataFrame, np.ndarray] | None:
    """Rows of "features before fit_time" with label "reviewed within the horizon after it".

    Only users who review something in that window are used, matching how the model is
    evaluated and read ("if you buy, which product?"). None if there is too little data.
    """
    params = invariant_params("INV-10")
    horizon, n_cands = params["horizon_days"], params["candidates_per_user"]
    history = reviews[reviews["review_ts"] < fit_time]
    window = reviews[(reviews["review_ts"] >= fit_time) & (reviews["review_ts"] < fit_time + pd.Timedelta(days=horizon))]
    users = sorted(set(window["user_id"]) & set(history["user_id"]))
    if len(users) > max_users:
        users = sorted(np.random.default_rng(seed).choice(users, max_users, replace=False).tolist())
    if len(users) < 6:
        return None
    cands = candidates(history, users, n_cands)
    x = features(reviews, products, cands, fit_time)
    y = _labels(reviews, cands, fit_time, horizon)
    if y.sum() < 3 or y.all():
        return None
    return x, y


def _forest(seed: int, n_estimators: int = 150) -> RandomForestClassifier:
    return RandomForestClassifier(
        n_estimators=n_estimators, max_depth=12, min_samples_leaf=20, max_samples=0.5, n_jobs=-1, random_state=seed,
    )


def train_reranker(
    reviews: pd.DataFrame,
    products: pd.DataFrame,
    fit_time: pd.Timestamp,
    max_users: int = 20_000,
    seed: int = 42,
) -> Reranker | None:
    """Calibrated forest trained on ``training_data``; None if there is too little data."""
    data = training_data(reviews, products, fit_time, max_users, seed)
    if data is None:
        return None
    x, y = data
    folds = list(GroupKFold(n_splits=3).split(x, y, groups=x["user_id"]))
    if any(len(set(y[train])) < 2 for train, _ in folds):
        return None
    model = CalibratedClassifierCV(_forest(seed), method="isotonic", cv=folds).fit(x[FEATURES].to_numpy(), y)
    return Reranker(model=model, fit_time=fit_time, n_train_rows=len(x), train_base_rate=float(y.mean()))


def ranking_forest(
    x: pd.DataFrame, y: np.ndarray, feature_names: list[str], seed: int = 42, n_estimators: int = 150
) -> RandomForestClassifier:
    """Uncalibrated forest on a feature subset, for ablation. Ranking only: calibration is a
    monotone rescale per fold, so the ranking signal is the forest's, and one fit is ~3x cheaper."""
    return _forest(seed, n_estimators).fit(x[feature_names].to_numpy(), y)


def calibration_report(p: np.ndarray, y: np.ndarray, bins: int = 10) -> dict:
    """Expected calibration error (equal-count bins), predicted/actual ratio, Brier, INV-10 verdict.

    Equal-count bins, because with rare positives almost every prediction sits near zero and
    equal-width bins would hide miscalibration inside one huge bin.
    """
    p, y = np.asarray(p, dtype=float), np.asarray(y, dtype=float)
    order = np.argsort(p, kind="stable")
    ece = 0.0
    for chunk in np.array_split(order, bins):
        if len(chunk):
            ece += len(chunk) / len(p) * abs(p[chunk].mean() - y[chunk].mean())
    params = invariant_params("INV-10")
    limit = params["max_expected_calibration_error"]
    low, high = params["predicted_to_actual_ratio_range"]
    ratio = float(p.mean() / y.mean()) if len(y) and y.mean() > 0 else None
    return {
        "n": int(len(p)),
        "base_rate": float(y.mean()) if len(y) else 0.0,
        "mean_predicted": float(p.mean()) if len(p) else 0.0,
        "ece": float(ece),
        # Absolute ECE looks tiny when positives are rare; the ratio shows over/under-prediction.
        "predicted_to_actual_ratio": ratio,
        "brier": float(np.mean((p - y) ** 2)) if len(p) else 0.0,
        # INV-10: both checks; absolute ECE alone hides 2x over-prediction when purchases are rare
        "show_percentage": bool(ece <= limit and ratio is not None and low <= ratio <= high),
    }
