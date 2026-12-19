# ADR-004 · Local-first stack; Microsoft Fabric optional

- **Status:** Proposed
- **Context:** Fabric offers a 60-day free trial, then paid capacity billed while the
  capacity runs. It works in a browser on a Mac; Power BI Desktop is Windows-only.
- **Decision:** Build on DuckDB + Parquet + Python locally and in CI. Fabric is optional
  for a later showcase (e.g., mirroring Gold into a Fabric lakehouse during a trial).
- **Why:** Zero cost, reproducible in CI, and no lock-in.
- **Trade-offs:** Fabric on a résumé is a strong enterprise signal; local-first shows
  less "big cloud".
- **Amendment (2026-12-16):** Add an optional **cloud publish target** after local DuckDB:
  Gold tables are published to Azure SQL Database (free offer) and/or a Fabric lakehouse
  during a trial. Local DuckDB stays the system of record for development and CI.
- **Constraint:** Core pipelines must run without any paid service.
