# ADR-006 · Keep the Vourakis template conventions

- **Status:** Accepted
- **Decision:** Keep the template's `src/` package layout, thin `scripts/`, notebooks
  that import from `src/`, and numbered data folders, mapped to Medallion:
  `data/01_raw` = Bronze · `data/02_interim` = Silver · `data/03_processed` = Gold ·
  `data/04_predictions` = model outputs.
- **Why:** Proven MLOps structure; avoids reinventing conventions.
- **Constraint:** `data/01_raw` is immutable.
