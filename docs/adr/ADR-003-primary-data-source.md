# ADR-003 · Primary data source

- **Status:** Accepted
- **Context:** Kaizen needs products, prices over time, interactions (for CF) and
  review text. Constraints found during research (Dec 2026):
  - Amazon's PA-API has been retired; the Creators API is for Associates (affiliate)
    members.
  - Temu has no public product API; scraping retail sites breaks their terms.
  - Best Buy's free Developer API covers tech products (prices, sale flags, best-selling
    rank, reviews) but restricts caching to temporary use, which limits building a
    stored price history.
  - Amazon Reviews '23 (McAuley Lab, UCSD) is a large research dataset with
    electronics reviews (user–item interactions) and item metadata, including price at
    crawl time. Static, no live refresh.
- **Options:**
  1. **Amazon Reviews '23 (Electronics) + live Best Buy lookups at serving time.**
     CF + anomaly on reviews; live "on sale now" checks without storing price history.
     Elasticity is weaker (cross-sectional).
  2. **Option 1 + a paid price-history API (e.g., Keepa)** for real elasticity.
     Small monthly cost; verify terms.
  3. **Static retail dataset with real prices and quantities** (e.g., Olist
     e-commerce, electronics categories). Good elasticity, weak CF, not tech-focused,
     non-commercial license.
- **Decision (2026-12-16):** **Option 1.** Amazon Reviews '23 (Electronics) is the
  historical backbone for interactions, review text and anomaly detection. Best Buy's
  Developer API provides live price and sale checks at serving time, cached only
  temporarily per its terms. A paid price-history API (Option 2) stays available as DLC
  if elasticity estimates are too weak.
- **Why:** Free, legal, tech-focused, and covers recommendations, anomaly detection and
  RAG well.
- **Trade-offs:** Elasticity is cross-sectional (across similar products) rather than a
  true price time series; the historical data is static, so the weekly refresh mainly
  covers live prices.
- **Scope note:** Fashion and other non-tech categories are DLC (PRD §9).
- **Constraint (any option):** No scraping of sites whose terms forbid it; every source
  and license is recorded in `docs/LEGAL.md`.
- **Amendment (2026-12-19):** Best Buy dropped for v1: new API keys require a company
  email. v1 uses Amazon Reviews '23 only, via the replay feed (ADR-009). Live prices and
  1Y/3Y/5Y price-trend charts move to DLC (paid price-history source).
