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
  predicted/actual next to ECE (now part of INV-10).
- **Real data (2026-12-20):** NDCG@5 0.059 vs kNN 0.033 (**+81%**) and popularity 0.029
  (+104%); coverage 49%; calibration ratio 0.89, ECE 0.0006, so the % is shown. A jump
  this big gets an ablation (drop one feature at a time) before we celebrate it.

## Reliability guards (scale, drift, noise)
- **Noise floor for surges:** real Cyber Week "surges" were 0 -> 1 review. INV-09 now needs
  at least 5 reviews in the week before anything is called unusual or spurious.
- **Calibration needs two checks:** INV-10 now requires predicted/actual within 0.8-1.25
  next to ECE.
- **Drift check built (INV-13):** PSI per feature + volume ratio, latest 4 weeks vs prior
  year, warnings on the run page. First design hid the coverage fade: its "too few rows"
  rule silenced exactly the data loss it should raise. Fix: volume needs only a solid
  baseline. Lesson: a noise filter can swallow the signal it exists to protect.

## Slice 3.7: price elasticity (log-log OLS)
- **log(demand) ~ log(price):** the price coefficient *is* the elasticity ("1% pricier ->
  b% demand"), the standard reading in pricing teams.
- **Cross-sectional, said plainly:** no price history in v1, so we compare products, not
  price changes. INV-14 forbids reading a positive slope as "higher prices raise demand".
- **Controls from before the window** (pre-window rating, product age): so demand in the
  window cannot feed back into its own controls.
- **Robust (HC3) standard errors + 95% CI + minimum n (30 products):** product data has
  uneven noise; a number without uncertainty is a guess; tiny categories are suppressed.
- **Validated on a planted answer (-1.5) with a built-in confounder** (better products cost
  more and sell more): naive estimate -0.04, "indistinguishable from zero"; with controls
  about -1.35. **Honest limit:** the rating is a noisy proxy for quality, so some bias
  remains; the 95% CI covered the truth only 3/10 seeds, because it measures sampling noise
  and not leftover confounding. The first test passed on a lucky seed; we rewrote it to
  claim only what holds across seeds. This is the motivation for 3.8 (causal).

---

# Practices & why (the article's backbone)

## The positioning: a full-stack AI Data Scientist
**Data science and ML are the core.** Kaizen exists to answer data-science questions: *what
fits this person, is this listing or surge real, is now a good price?* Everything else
serves that core:

- **Data engineering is part of data science.** Models are only as trustworthy as the data
  feeding them, so the data scientist owns the supply chain, from raw files to a tested star
  schema.
- **Software engineering is the multiplier.** It turns one good analysis into a system that
  keeps giving the right answer every week, at 10x the data, without the author watching.

**The thesis: from solving problems to building systems that make problems obsolete.**
A notebook answers a question once. A system answers it every week and *refuses to answer*
when the data can't support it (noise floors, calibration checks, drift alerts).

## Every bug became a rule
The proof of the thesis: each failure we hit was fixed once *and* turned into a permanent
guard, so that class of problem cannot come back silently.

| What went wrong | One-time fix | Permanent rule (so it can't recur) |
|---|---|---|
| Evaluation hung for 3 hours on real data | Score only evaluated users, in batches | Benchmark at 10x before merging; timeout on every step |
| Out of memory at 14x scale | Mask seen items first; chunk users | "Never all-users x all-items" in the DE standards |
| Forest flagged 10% of real products; lift fell below the bar | Cap at 2% | `forest_flag_share` in SPEC INV-12 + a budget test |
| Every 2023 trend looked "huge" (dataset fading out) | Analyse full years | Volume check in the drift monitor (INV-13), alerts every run |
| Drift check's noise filter hid that same data loss | Volume needs only a baseline | Test: "coverage fade is caught" |
| Cyber Week "surges" of 0 -> 1 review | Ignore tiny weeks | `min_observed_reviews` in SPEC INV-09 |
| Calibration "passed" while over-predicting 2.4x | Calibrate on the right population | Predicted/actual ratio required in INV-10 |
| Tests passed on a lucky seed / too-easy attacks | Multi-seed checks, harder attacks | "Suspicious of green" in the working method |
| Dataset URL moved (404) | New URL | Fallback mirror in the download script |
| Duplicate workflow runs, manual clicking | Cancel / re-run by hand | Auto-run on merge + concurrency group |

## 1. The core: data science, ML & statistics
| Practice | Why | In Kaizen |
|---|---|---|
| **Baseline first** (popularity) | A model is only good relative to the simplest thing | Lift bars vs popularity |
| **Temporal split, no future leakage** | Random splits let models peek at the future | All recsys evaluation, INV-06 |
| **Two-stage retrieval + ranking** | Standard at scale: cheap shortlist, expensive re-rank | kNN -> Random Forest |
| **Probability calibration (isotonic, grouped folds)** | A "72%" must mean 72 in 100 | INV-10 |
| **Judge rare-event metrics against the base rate** | Absolute error hides 2x relative error | Predicted/actual ratio |
| **Match the evaluation population to the claim** | Wrong population = right number, wrong answer | Calibration on horizon shoppers |
| **Right model for the data type** | Counts are skewed and overdispersed, so Negative Binomial over OLS/ANOVA | Seasonal check |
| **Effect sizes with every test** | With millions of rows everything is "significant" | Cramér's V, Cohen's w (INV-11) |
| **Minimum sample rules / noise floors** | Don't report what noise can produce | INV-09, INV-11, INV-13, INV-14 |
| **Confidence intervals, robust SEs** | Uncertainty is part of the answer | Elasticity (HC3) |
| **Controls for confounding, measured before the outcome** | Correlation across products is not causation | Elasticity, -0.04 vs -1.35 |
| **Validate methods on planted answers** | The only way to know an estimator works | Attacks, surges, elasticity |
| **Check coverage before believing a "significant" change** | Collection artifacts look like real shifts | The 2023 fade |
| **Ablation before celebrating** | A big win needs an explanation | Planned for the +81% re-ranker |
| **Fairness / budget on anomaly flags** | Over-flagging removes good products and hurts users | 2% forest flag budget |

## 2. Data engineering *for* data science (the supply chain)
| Practice | Why | In Kaizen |
|---|---|---|
| **Medallion architecture** (Bronze/Silver/Gold) | Raw stays replayable; cleaning is auditable; analytics get a stable star schema | `01_raw` / `02_interim` / `03_processed` |
| **Quarantine, never silently drop** | Bad rows are evidence, and counting them is a quality metric | `quarantine.parquet` with reasons |
| **Dedup with QUALIFY ROW_NUMBER, keep latest** | Retries and edits must not double-count | Silver SQL |
| **Hash user IDs** | Privacy by design | INV-05 |
| **Star schema with the grain written down** | Every metric knows what one row means | `fact_review`: one row per review |
| **Three quality gates (row, batch, model)** | Each level fails differently; separate gates make failures traceable | ADR-011 |
| **Drift monitoring with PSI + volume ratio** | Models silently rot when inputs shift; volume catches data loss | INV-13 (caught the 2023 fade) |
| **Synthetic data only in isolated scenarios, flagged** | Known answers for testing without polluting real metrics | `is_synthetic`, INV-08 |

## 3. Software engineering *for* data science (the multiplier)
| Practice | Why | In Kaizen |
|---|---|---|
| **Spec-driven development** (`SPEC.yaml` invariants) | Business rules live in one file a human owns; code and tests read them, so nobody quietly moves a bar | Every threshold (lift, calibration, drift, flag budget) |
| **Architecture Decision Records** | Future-you and AI agents see *why*, not just *what*; stops decisions being silently undone | ADR-001..012 + amendments |
| **Test-driven development** (red -> green -> refactor) | The test states the claim before the code exists; it caught 3 real design bugs | Every slice |
| **"Suspicious of green"** | A first-try pass is a reason to look harder: two "passes" were luck or too-easy tests | Anomaly recall 100%; elasticity CI seed |
| **Vertical slices, small PRs** | Each PR is reviewable in minutes and safe to revert | ~15 PRs, one concern each |
| **Deep modules** (small public interface, private internals) | Callers depend on 2-3 functions, internals can change freely | `kaizen.pipeline`, `recsys`, `anomaly`, `demand`, `quality` |
| **CI on every PR + auto-run pipeline on merge, concurrency group** | Machines do the busywork; newer runs cancel older duplicates | GitHub Actions |
| **Step timeouts** | A hang fails in minutes, not 3 hours | Every workflow step |
| **Idempotent, stateless replay** | Re-running gives the same result, so automatic reruns are safe | Bronze content hashes, watermarks |
| **Benchmark at 10x real size before merging** | Fixtures prove logic; only volume proves scale | Found the 3-hour hang and the OOM |
| **Batching / chunking, never all-users x all-items** | Memory stays flat as data grows | kNN scoring, re-ranker evaluation |
| **Secrets and data never in git** | Licence, privacy (INV-05) and repo size | `.gitignore`, deny rules for agents |
| **Fallbacks for external dependencies** | Hosts move (our 404) | Official host -> Hugging Face mirror |

## Main changes and why, in plain words
| Main change | Why | Real-world analogy |
|---|---|---|
| Medallion lake (Bronze/Silver/Gold) | Keep raw data replayable, cleaning auditable, analytics stable | Raw groceries, prepped ingredients, plated dish |
| Quarantine bad rows with reasons | Bad data is evidence, not trash | A lost-and-found box, not the bin |
| Weekly replay of a static dataset | Practise a real incremental feed without a live API | Rehearsing a play with the real script before opening night |
| Three quality gates (row, batch, model) | Each level fails differently | Airport: ID check, baggage scan, final boarding call |
| Anomaly gate: rules + Isolation Forest | Rules catch the obvious, the forest catches the odd | A bouncer checking IDs plus a guard who notices odd behaviour |
| 2% flag budget for the forest | Over-flagging removes good products | Tuning a smoke alarm so toast doesn't set it off |
| Item-kNN beats popularity | Personal, not just the bestseller list | A friend's tips vs the top-10 chart |
| Random Forest re-ranker ("best match %") | Adds price, timing, taste; +81% on real data | A shortlist from friends, then a sharp advisor picks the best 5 |
| Calibration + predicted/actual ratio | A "70%" must really mean 7 in 10 | A weather app whose "30% rain" is actually right |
| Negative Binomial seasonal check | Holiday spikes are normal; others may not be | Comparing this December's crowd to past Decembers |
| Noise floor for surges | 0 -> 1 review is not a trend | One extra customer isn't a rush |
| Chi-squared with effect sizes | With millions of rows, everything is "significant" | A scale so precise it notices a feather: real, but does it matter? |
| Drift monitor (PSI + volume) | Data shifts silently; models rot | A heart-rate monitor with an alarm |
| Log-log elasticity with controls | Pricier products are often better; controls separate price from quality | Judging wine price by taste, not just the label |
| Spec-first thresholds in SPEC.yaml | One owner, no silent bar-moving | A referee's rulebook, not rules made up mid-game |
| Tests first, suspicious of green | A pass should be earned, not lucky | Re-checking a test answer that came too easily |
| Benchmark at 10x | Small tests prove logic, only volume proves scale | Load-testing a bridge beyond normal traffic |
| Auto-run on merge + timeouts | Machines do the busywork; hangs fail fast | A dishwasher on a timer with an auto shut-off |
