# ADR-009 · Data feed: real weekly replay + synthetic test scenarios

- **Status:** Accepted (2026-12-19)
- **Context:** Best Buy API keys require a company email (personal emails are rejected),
  so v1 has no live price source. Amazon Reviews '23 is static but spans May 1996 –
  Sep 2023 with fine-grained timestamps.
- **Decision:**
  1. **Real replay feed (main pipeline):** starting Jan 2021, each scheduled run ingests
     the next real week(s) of reviews and metadata by timestamp. This is a genuine
     incremental load (idempotency, dedup, drift), labeled as a replay.
  2. **Synthetic test scenarios:** injected scam listings, review bursts and price shocks
     with known ground truth, used only to validate the anomaly detector and the
     elasticity method. Every synthetic row has `is_synthetic = true`.
- **Why:** Real data keeps every metric honest; synthetic data gives known answers to
  measure detection recall and estior accuracy.
- **Rejected:** Generating future weeks from historical averages and training on them.
  It's circular: models would learn our own assumptions back.
- **Trade-offs:** No "today's price" in v1; elasticity is cross-sectional.
- **Constraint:** Synthetic rows never enter business metrics, recommendations or
  model training for production (SPEC INV-08).
- **Amendment (2026-12-20): analysis window.** The first real run showed 2023 coverage
  tapering off (2023 monthly reviews for our catalog: Jan 44k → Jun 7k → Sep 250, while
  prior years are steady). That is the dataset's collection ending, not demand. Seasonal
  tests and surge checks therefore use complete periods (default: 2022, Cyber Week
  2022-11-28); 2023 stays usable as the recommender's test period, with fewer users.

