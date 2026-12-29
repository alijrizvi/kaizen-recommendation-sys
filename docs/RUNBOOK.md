# Runbook: what to do when Kaizen pings you

One page, one section per alert. Each says **how you'll know**, **what to check** and **what to do**.
Azure details: [ADR-014](adr/ADR-014-azure-phase5-architecture.md) · setup: [infra/README.md](../infra/README.md).

All the commands below run in **Azure Cloud Shell** (portal → `>_` icon) or from GitHub Actions. You never
need a key: Cloud Shell signs in as you, and Actions signs in with OIDC.

---

## 1. Weekly job failed (email: "alert-kaizen-weekly-failed")

**How you'll know:** an email from Azure Monitor, usually within 15 minutes of a failed Sunday run.
A model held by the promotion gate also fails the run, so read the log to tell the two apart.

**Check:**
1. Find the run's name: portal → `job-kaizen-weekly` → *Execution history* (e.g. `job-kaizen-weekly-abc123`).
2. Actions → **Weekly job (run now)** → Run workflow, with `execution` = that name. It prints one line per
   step: `step`, `ok`, `exit_code`, `seconds`, `peak_child_rss_mb`, `disk_free_gb`.
3. The first line with `"ok": false` is the failed step:

| Failed step / clue | Likely cause | Fix |
|---|---|---|
| `download` | Dataset host down or moved | Wait a day and run again; the script already falls back to a mirror |
| `peak_child_rss_mb` near 8192 | Out of memory (8 GiB limit) | Lower `max_users` in scoring, or move the step to GitHub (lean scope) |
| `disk_free_gb` near 0 | Ephemeral disk full (8 GiB) | Clear caches between steps, or shrink what's downloaded |
| `push_*` or `pull_*` with an auth error | The job identity lost a role | Re-run the **Azure infrastructure** workflow (it restores the roles) |
| `promotion_gate` with **exit code 3** | The model was held: see section 2 | |
| Anything else | A code bug | Reproduce locally with the same dates, fix in a PR (tests first) |

**Then:** after the fix is merged, run **Weekly job (run now)** to confirm a green run.

---

## 2. Model held (promotion gate, exit code 3)

**How you'll know:** the same failure email, with `promotion_gate` as the failed step (exit code 3). On
GitHub, the pipeline shows an error annotation "Model held (INV-02)".

**What already happened (nothing to undo):** the champion kept serving, nothing live changed that week,
and the candidate's scores and picks went to `gold/quarantine/<time>/` in the lake.

**Check:** `promotion.json` in that folder (also printed in the log) lists `violations` (which metric
dropped) and `drops` (by how much, as a fraction of the champion's score).

**Decide:**
- **The drop is a real problem** (most common): find what changed, usually a code change in the merged PR
  or a data issue that drift also flagged. Fix it in a PR; the next run passes the gate normally.
- **The drop is a trade-off you accept** (e.g. a fairer but slightly less accurate model): record the
  decision in an ADR or PR first. Then retire the old champion, so the next run crowns the new model:
  ```
  # grant yourself data access once (your Owner role covers management, not the data itself)
  az role assignment create --assignee "$(az ad signed-in-user show --query id -o tsv)" \
    --role "Storage Blob Data Contributor" \
    --scope "$(az storage account list -g rg-kaizen --query '[0].id' -o tsv)"
  az storage blob delete --auth-mode login -c gold -n registry/champion.json \
    --account-name "$(az storage account list -g rg-kaizen --query '[0].name' -o tsv)"
  ```
  Then run **Weekly job (run now)**.

---

## 3. Drift warning (GitHub run page, never an email)

**How you'll know:** a yellow "Data drift" annotation on a **Data pipeline (replay)** run.
**What it means:** this month's inputs look different from last year's (PSI per feature, or the review
volume fell). It never blocks a run, so it's a reason to look before trusting a new model.
**Do:** open `reports/drift.json` in the run's artifact. A volume drop usually means the dataset is
fading out (the 2023 coverage trap), not shoppers changing. If a model is also held, read section 2 with
the drift in mind.

---

## 4. Cost alert (budget "smoke_detector", $1)

**How you'll know:** a budget email from Azure Cost Management (actual or forecast spend passed 1% of $1).
**Check:** portal → *Cost Management* → *Cost analysis*, grouped by **resource**. Expected: almost
everything is $0. The registry (ACR Basic, ~$0.17/day) is the one known small cost.
**Do:** if anything else is spending, look at what changed in the last merged infra PR. If in doubt,
run the teardown (section 5); everything can be rebuilt from code.

---

## 5. Teardown (before the free credit ends, ~Jan 23, 2027)

1. Actions → **Azure teardown** → Run workflow → type `rg-kaizen` to confirm. It deletes the whole
   resource group (lake, registry, job, logs, vault, alert, both identities) and then checks it's gone.
2. Settings → Secrets and variables → Actions → *Variables* → delete the `AZURE_CLIENT_ID` repository variable.
   Every Azure step in every workflow is gated on it (a test checks this), so the pipeline, image
   and CI keep running on GitHub only. The `ALERT_EMAIL` secret can go too.
3. The next day, Cost Management should show no new charges. The Key Vault stays recoverable for
   7 days and the log workspace for 14; nothing runs in either.

To rebuild later: run `infra/bootstrap.sh` in Cloud Shell, re-add the variables, merge or re-run
**Azure infrastructure**. Everything is code, so the same resources come back.

---

## Fire drill (test the alert, any time)

Actions → **Weekly job (run now)** → tick **drill** → Run workflow. It starts a run that fails on purpose
in a few seconds (almost no compute). The workflow passes if the run failed, and the alert email should
arrive within about 15 minutes. No email means the alert or the `ALERT_EMAIL` secret needs a look.
