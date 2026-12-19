# ADR-011 · Three quality gates at three levels: row, batch, model

- **Status:** Accepted (2026-12-19)
- **Context:** "Bad data must not reach users" means different checks at different levels.
  Mixing them into one gate would hide which level failed.
- **Decision:**
  | Gate | Checks | Where | On failure |
  |---|---|---|---|
  | **Anomaly gate** | Each **row**: is this listing/review suspicious? (rules + Isolation Forest) | Between Silver and Gold | Row → `fact_anomaly_flag`; excluded from training and recs (INV-03) |
  | **Drift check** | Each weekly **batch**: did feature distributions shift? (PSI per key feature) | Before training | Alert; training continues but the run is marked for review |
  | **Promotion gate** | The new **model**: does NDCG@5 (or any tracked metric) drop >10% vs the champion? | After training, before deployment | Keep the champion, quarantine the batch, flag for human review (INV-02) |
- **Why:** Each level answers a different question and fails differently; separate gates
  make failures traceable.
- **Trade-offs:** Three checks to build and monitor instead of one.
- **Constraint:** No model is promoted without passing the promotion gate; no flagged row
  reaches Gold training facts.
