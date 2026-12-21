# ADR-012 · Model lineup: one job per model, common industry methods only

- **Status:** Accepted (2026-12-19)
- **Context:** Kaizen answers Buy / Wait / Skip. That needs a ranking ("what fits you"), a
  trust check ("is this listing or surge real?") and a price view ("is now a good time?").
  The owner wants mainstream methods a hiring manager recognises, not niche models.
- **Decision:**
  | # | Model / test | Job | Library | Slice |
  |---|---|---|---|---|
  | 1 | Popularity | Baseline every recommender must beat | pandas | 3.1 ✅ |
  | 2 | Item-kNN (cosine CF) | Candidate generation: ~50 products per user | scipy | 3.1 ✅ |
  | 3 | Rules + Isolation Forest | Anomaly gate: suspicious reviews and prices (ADR-011) | scikit-learn | 3.4 |
  | 4 | Chi-squared test of independence | Is the unverified-review share tied to burst days? | scipy | 3.4 |
  | 5 | Negative Binomial GLM (+ OLS on log counts as baseline) | Seasonal check: is a demand surge normal for the season? | statsmodels | 3.5 |
  | 6 | Chi-squared goodness of fit | Does this year's monthly review shape match prior years? | scipy | 3.5 |
  | 7 | Random Forest **Classifier**, calibrated | Re-rank candidates; "best match %" = chance of buying within 90 days | scikit-learn | 3.6 |
  | 8 | Log-log OLS | Price elasticity of demand per category | statsmodels | 3.7 |
  | 9 | Causal analysis (method chosen in 3.8) | Did a price drop *cause* the demand change? | statsmodels | 3.8 |
- **Why:**
  - **Negative Binomial, not ANOVA/OLS/Poisson:** weekly review counts are skewed, have many
    zeros and vary more than Poisson allows (overdispersion). It is a GLM like logistic
    regression, standard in retail and insurance. OLS on log(count + 1) stays as the simple
    baseline for comparison.
  - **Classifier, not Regressor:** "will they buy in 90 days?" is yes/no; `predict_proba`
    gives the %. Raw forest probabilities are overconfident, so they are calibrated
    (isotonic, `CalibratedClassifierCV`) before being shown as a percentage.
  - **Two-stage ranking (kNN → forest):** the standard industry pattern; the forest only
    scores a shortlist, which keeps it fast and lets it use item and user features.
  - **Chi-squared with effect sizes:** with large counts almost every test is "significant",
    so results always carry Cramér's V and n.
- **Trade-offs:**
  - Amazon data has reviews, not purchases: the label is "reviewed within 90 days", a proxy
    for buying. The app must say so.
  - Per-user repeat interest is not observable in Amazon data; the seasonal check works at
    product level. User-level interest needs the app's own watchlist events (later).
  - Nine components to maintain; each has one job and its own test.
- **Constraint:**
  - No model is added to the lineup without an ADR amendment (bare minimum first).
  - Thresholds live in `docs/SPEC.yaml` (INV-09 to INV-12), never hard-coded in `src/`.
  - The LLM never computes any of these numbers (CLAUDE.md rule 2).
- **Amendment (2026-12-21): slice 3.8 = star-rating regression discontinuity.** The first
  real elasticity run (2022, 1,623 products) gave positive or zero cross-product slopes in
  every category (e.g. Headphones +0.30, CI 0.15-0.46) even with controls: the catalog is
  the 700 most-reviewed products per category (selection on the outcome) and brand/quality
  drive both price and sales. With no price history, "did a price drop cause the change?"
  has no variation to study, so it moves to the price-history DLC. Instead 3.8 estimates
  the causal effect of the *displayed* star rating on demand, using the half-star rounding
  thresholds as a natural experiment (SPEC INV-15). Owner decision, 2026-12-21.

