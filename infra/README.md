# Azure infrastructure (Phase 5, ADR-014)

Everything Kaizen runs in Azure is defined here as code and deployed by GitHub Actions without any
stored key. Nothing to install on your laptop.

| File | What it does |
|---|---|
| `main.bicep` | The resources: ADLS Gen2 lake (bronze/silver/gold), Key Vault, the pipeline job's identity + its two roles |
| `bootstrap.sh` | One-time owner setup in Azure Cloud Shell: resource group, GitHub's deploy identity, OIDC trust, roles on the group only |
| `../.github/workflows/infra.yml` | Previews (what-if), then deploys `main.bicep`; runs on merge when `infra/` changes, or by hand |
| `../.github/workflows/infra-teardown.yml` | Deletes `rg-kaizen` and everything in it; manual, and only if you type `rg-kaizen` |

**First time (about 10 minutes):**
1. Open https://shell.azure.com in the browser, choose **Bash**.
2. Run it as a file (don't paste the script itself):
   `curl -fsSL https://raw.githubusercontent.com/alijrizvi/kaizen-recommendation-sys/main/infra/bootstrap.sh -o bootstrap.sh && bash bootstrap.sh`
3. Copy the 3 ids it prints to GitHub → Settings → Secrets and variables → Actions → **Variables** tab →
   **New repository variable** (repository variables, not environment variables).
4. Actions → **Azure infrastructure** → Run workflow.

**Tests:** `tests/test_infra.py` compiles `main.bicep` and checks ADR-014's rules (keyless storage,
no public access, soft delete, RBAC Key Vault, only two narrow roles, tags, region).

**Lake persistence (5.2):** after a successful pipeline run, Silver, Gold and the review index are
pushed to the lake (`scripts/lake_sync.py`, keyless); the next run pulls the index back and reuses it.
The GitHub deploy identity gets Storage Blob Data Contributor on the lake only.

**Pipeline image (5.3):** `Dockerfile` + `.github/workflows/image.yml` build and smoke-test the image on
every PR; on main it's pushed to the registry (`acrkaizen…`) tagged with the commit SHA and `latest`.
GitHub pushes with **AcrPush**, the job pulls with **AcrPull**: registries in RBAC mode honor only these
data roles, so Contributor alone can't push. No registry admin password exists.

**Weekly job (5.4):** `job-kaizen-weekly` runs the lean refresh (`scripts/weekly_job.py`) every Sunday
at 09:00 UTC (3 AM in Chicago in winter, 4 AM in summer), 4 vCPU / 8 GiB, stopped after 90 minutes,
never retried silently. Logs go to `log-kaizen-…` (30 days, 0.1 GB/day cap). To run it now:
Actions → **Weekly job (run now)** → Run workflow; it waits and prints each step's time, peak memory
and free disk. Cost: the Consumption free grant (180,000 vCPU-s / month) covers ~50 runs.

**Alerts (5.6):** add a repository **secret** (Settings → Secrets and variables → Actions → *Secrets*)
named `ALERT_EMAIL` with your personal email, then re-run **Azure infrastructure**. Azure then emails you
when the weekly job fails or a model is held (one metric alert, inside the free allowance). Without the
secret, no alert is created. What to do when it fires: [docs/RUNBOOK.md](../docs/RUNBOOK.md).

