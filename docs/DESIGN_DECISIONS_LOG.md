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
