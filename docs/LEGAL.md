# Data sources, licenses & terms

> Every data source must be listed here before ingestion code is written (ADR-003).

| Source | Use | License / terms | Status |
|---|---|---|---|
| Amazon Reviews '23, Electronics (McAuley Lab, UCSD) | Historical interactions, review text, item metadata | Research dataset: verify and cite the dataset's stated terms before use | Accepted (ADR-003) |
| Best Buy Developer API | Live price and sale checks at serving time | Free API key; caching of returned content only on a temporary basis | Dropped for v1 (company-email requirement) |

## Principles
- No scraping of sites whose terms forbid it.
- Respect caching and retention limits stated in each API's terms.
- Personal data: no raw PII stored; users must be 18+ (ADR-001).
- Kaizen gives informational recommendations, not financial advice.
