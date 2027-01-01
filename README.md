# Kaizen

**A tech-buying copilot that tells you what to buy, when to buy it, and when not to.**

Kaizen (改善, "continuous improvement") ranks products for a shopper, labels each one
**Strong Buy, Buy, Wait or Skip** with a reason, warns about suspicious listings, and answers
questions in plain English with every number checked against the data.

### [▶ Try the live demo](https://alijrizvi.github.io/kaizen-recommendation-sys/)

![Home page with ranked picks and their labels](docs/images/home.png)

| Product page | Ask page |
|---|---|
| ![Product page with ratings and a reviews chart](docs/images/product.png) | ![Ask page with an answer and its source](docs/images/ask.png) |

*The live demo and screenshots use made-up products and prepared AI answers, so they're free to explore.*

## Run it yourself in two minutes

The same demo with its real API, label rules and answer checker running. No data, API key or cost. You need [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node 24.15+.

```bash
uv sync
cd web && npm ci && npm run build && cd ..
uv run python scripts/demo_site.py      # then open http://127.0.0.1:8100
```

## How it works

```
Amazon Reviews '23 ─▶ Bronze ─▶ Silver ─▶ anomaly gate ─▶ Gold ─┬─▶ recommender (weekly batch)
                                                                ├─▶ semantic layer (one definition per metric)
                                                                └─▶ review search index
                                                                          │
              React web app ◀── FastAPI ◀── label rules + AI agent + Receipt Auditor
```

- **Recommender:** item-based nearest neighbours pick candidates, and a calibrated random forest ranks them.
- **Anomaly gate:** rules and an Isolation Forest flag suspicious listings, which never reach the picks.
- **Labels:** fixed, readable rules over governed metrics. They're advice; the shopper decides.
- **AI agent:** the language model picks tools and writes. SQL and Python compute every number, and the
  **Receipt Auditor** blocks any answer whose numbers don't match the evidence.
- **Cloud:** a weekly Azure job refreshes the data. A new model that gets worse by more than 10% is held back.

## Results

| What | Result | Measured on |
|---|---|---|
| Ranking quality (NDCG@5), nearest-neighbour model | **+12.9%** vs recommending the most popular (target: 10%) | Real reviews, 2026-12-20 run |
| Numbers in AI answers backed by data | **30 of 30** questions | Recorded golden questions, real models |
| AI chose the right tool | 24 of 25 | Same recordings |
| Fake-listing detection | Caught 100%, with 2.1% false alarms | Synthetic attacks, 5 seeds |
| Cost per AI question | $0.005 on average | Same recordings |

**Read these with care.** The data has reviews, not purchases, so a review stands in for a purchase.
Detection was measured on attacks we made up. The ranking figure is for the
nearest-neighbour step; each pipeline run reports the final random-forest ranker separately. There is no price history, so "Wait" never promises
a lower price.

## Status

The pipeline, models, AI agent, Azure job and web app are built and tested. The web app has run on demo
data only: a public version with real picks and live AI is planned, with its launch checklist in
[ADR-016](docs/adr/ADR-016-web-hosting.md).

## Built with

Python · DuckDB · scikit-learn · statsmodels · LanceDB · MCP · FastAPI · React · TypeScript · Vite ·
Azure (Bicep, Container Apps, ADLS) · GitHub Actions

## Work on it

```bash
uv run pytest && uv run ruff check .                  # Python tests and lint
cd web && npm test && npm run lint && npm run e2e     # web, browser and accessibility tests
```

To use real data: download it with `scripts/download_amazon.py` (streams several GB), run
`scripts/run_pipeline.py`, then `scripts/score_recommendations.py`. Each file's header shows its options.
Real AI answers also need `OPENAI_API_KEY` in your environment.

| Folder | What's inside |
|---|---|
| `src/kaizen/` | All the logic, one package per job |
| `web/` | The React app |
| `scripts/` | Thin commands that call `src/` |
| `semantic/` | The only place metrics are defined |
| `evals/` | Golden questions and recorded answers |
| `infra/` | Azure as code |
| `docs/` | [Architecture](docs/ARCHITECTURE.md) · [product requirements](docs/PRD.md) · [decisions](docs/adr/README.md) · [business rules](docs/SPEC.yaml) · [runbook](docs/RUNBOOK.md) |

## Credits

Built by Ali Rizvi with Claude Code. Data: [Amazon Reviews '23](https://amazon-reviews-2023.github.io)
(McAuley Lab, UC San Diego). Started from Andres Vourakis's
[MLOps project template](https://github.com/Future-Proof-DS/mlops-project-structure-for-data-scientists).
[MIT License](LICENSE). Informational only, not financial advice.
