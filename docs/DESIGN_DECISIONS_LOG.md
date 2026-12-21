# Design decisions log (raw material for the Medium article and portfolio)

Short entries: **decision · why · evidence**. ADRs hold the formal record; this log keeps the
story, the numbers and the mistakes worth telling. Newest at the bottom.

## Data & engineering
- **The repo never stores data; the lake is rebuilt on GitHub's machines each run.** Git is
  for code: 2.5M reviews would bloat history forever, and the dataset licence forbids
  redistribution. Gold tables leave the run as a 30-day artifact. *Open:* where the lake
  persists between weekly runs (GitHub Releases vs Azure Blob vs Azure SQL), ADR pending.
- **Replay a static dataset as a weekly feed (ADR-009).** Gives a genuine incremental load
  (idempotency, watermarks, dedup) without a live API. Best Buy was dropped: its keys need a
  company email.
- **Silver rules written as SQL, tested on a fixture with planted problems.** Duplicates,
  edited retries, ratings of 7, European prices ("1.249,99"), price ranges, unmapped
  categories. Each test proves one rule catches one problem.
- **Real run:** 2,800 products (700 × 4 categories), 2.47M Gold reviews, download 6.6 min,
  pipeline 48 s.
- **Dataset host moved (404).** The download script now tries the official host, then the
  Hugging Face mirror. Lesson: external URLs are dependencies too.

## Quality gates (ADR-011)
- **Three gates, three levels:** anomaly gate (row), drift check (batch), promotion gate
  (model). Separate gates make failures traceable.
- **Anomaly gate = explainable rules + Isolation Forest.** On synthetic attacks the forest
  alone caught 6–9 attacks the rules missed (slow 5-star "drips").
- **The forest learns "normal" only from real rows** (INV-08), so attacks can later be
  injected into the real catalog without teaching the model the attack.
- **Honest caveat:** recall was 100% on our own synthetic attacks; that is circular
  validation (we designed both sides). The stronger test injects attacks into real data.

## Models & statistics (ADR-012)
- **Item-kNN beat popularity by +11.9% NDCG@5** on 11,887 real users (bar: 10%). Thin
  margin, but coverage jumped from 0.3% to 81% of the catalog: personalisation, not hits.
- **Scale bug found by the real run:** evaluation scored every training user (~1M × 2.8k
  dense), hung for 3 hours. Fix: score only evaluated users in batches, 75 s and 1.75 GB.
  Lesson: fixtures prove logic, only real volume proves scale.
- **Negative Binomial, not ANOVA/OLS,** for "is this surge normal for the season?": counts
  are skewed, zero-heavy and overdispersed. Falls back to Poisson when there is no extra
  spread (otherwise 416 of 2,800 fits failed in the benchmark). On no-surprise data the
  95% band flagged 1.7% of products: close to the ~2.5% a calibrated band should.
- **"Spurious" needs two signals** (above the band AND flagged by the gate, INV-09): a big
  clean spike is only "unusual". Avoids calling real demand fake.
- **Chi-squared results always carry an effect size** (Cramér's V, Cohen's w) and n, and
  are suppressed when expected counts are too small (INV-11). With 2.5M rows every test is
  "significant"; effect size says whether it matters.
- **Random Forest as a calibrated *classifier*, not a regressor,** for "best match %":
  buying is yes/no, and raw forest probabilities are overconfident.

## Working method
- **Spec first:** thresholds live in `docs/SPEC.yaml` and code reads them (`kaizen.spec`),
  so tests can't quietly weaken a bar.
- **Suspicious of green:** when tests passed first time, we checked the numbers behind
  them across 5 seeds and made the synthetic attacks harder.

## Real-data findings (2026-12-20)
- **Flag budget:** the forest's default threshold flagged ~10% of real products (276) and
  pushed the lift to +9.8%, below the bar. Capping it at 2% (SPEC) gave **80 flagged
  products and +12.9% lift**, with synthetic recall still 100% and FPR 2.1%.
- **Coverage trap:** every 2023 seasonal-shape test came back "huge change" (Cohen's w
  0.71–0.83). The cause was the dataset fading out during 2023 (Jan 44k → Sep 250 reviews),
  not shoppers. A statistically "significant" result can be a data artifact; check coverage
  before believing it. Analysis now uses full periods (ADR-009 amendment).
- **Surge check on real data:** 222 of 2,800 products still can't be fitted (mostly sparse
  or discontinued listings); they get "not enough history" rather than a guess.

## Slice 3.6: calibrated Random Forest re-ranker ("best match %")
- **Two stages:** item-kNN shortlists 50 unseen products per user; a Random Forest
  *classifier* re-ranks them on 11 features (kNN score/rank, popularity and trend, rating,
  product age, price, user history, recency, category affinity, price vs the user's usual).
- **No leakage by construction:** trained on "features before T-90d -> reviewed in the next
  90 days", evaluated at T. Calibration uses isotonic regression with user-grouped folds.
- **Benchmark (structured synthetic, 168k eval users = 14x real):** NDCG@5 +12.6% over kNN,
  +48.7% over popularity; 7.4 min, 2.7 GB. Trade-off: catalog coverage fell from 85% to 29%,
  since the forest leans towards proven products. Worth showing as a dial, not hiding.
- **Two hidden scaling bugs found by a 14x benchmark** (real data was fine): kNN eval kept
  lists as long as the heaviest user's history (835) for every user; re-ranker eval built
  8.4M feature rows at once. Fixes: mask seen items before taking the top; chunk users.
- **The calibration trap:** ECE was 0.005 (bar 0.05, an "easy pass") while the model
  predicted 2.4x more purchases than happened. With 0.35% positives, absolute error looks
  tiny. Cause: calibration was checked on a different population (any shopper in 9 months)
  than the % is defined for (shoppers in the next 90 days). Fixed: ratio 1.08. We now report
  predicted/actual next to ECE. *Proposal:* make INV-10 use the ratio too.

## Reliability guards (scale, drift, noise)
- **Noise floor for surges:** real Cyber Week "surges" were 0 -> 1 review. INV-09 now needs
  at least 5 reviews in the week before anything is called unusual or spurious.
- **Calibration needs two checks:** INV-10 now requires predicted/actual within 0.8-1.25
  next to ECE.
- **Drift check built (INV-13):** PSI per feature + volume ratio, latest 4 weeks vs prior
  year, warnings on the run page. First design hid the coverage fade: its "too few rows"
  rule silenced exactly the data loss it should raise. Fix: volume needs only a solid
  baseline. Lesson: a noise filter can swallow the signal it exists to protect.
