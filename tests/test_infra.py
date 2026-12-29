"""Phase 5.1: Azure foundations as code (ADR-014). The Bicep is compiled to ARM JSON and checked
against the ADR's security and cost rules, so a careless edit can't open storage, add keys or
widen roles. Skips locally when the Bicep CLI is missing; CI installs it.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
INFRA = ROOT / "infra"
BICEP = os.environ.get("KAIZEN_BICEP") or shutil.which("bicep")

BLOB_DATA_CONTRIBUTOR = "ba92f5b4-2d11-453d-a403-e96b0029c9fe"
KV_SECRETS_USER = "4633458b-17de-408a-b874-0445c86b69e6"
ACR_PUSH = "8311e382-0749-4cb8-b61a-304f252e45ec"
BROAD_ROLES = {"8e3af657-a8ff-443c-a75c-2fe8c4bcb635",   # Owner
               "b24988ac-6180-42a0-ab88-20f7382dd24c",   # Contributor
               "18d7d88d-d35e-4fb5-a5c3-7773c20a72d9"}   # User Access Administrator


@pytest.fixture(scope="module")
def arm(tmp_path_factory):
    if not BICEP:
        pytest.skip("Bicep CLI not installed (CI installs it; or set KAIZEN_BICEP)")
    out = tmp_path_factory.mktemp("arm") / "main.json"
    subprocess.run([BICEP, "build", str(INFRA / "main.bicep"), "--outfile", str(out)], check=True)
    return json.loads(out.read_text())


def _of(arm, rtype):
    res = arm["resources"]
    items = res.values() if isinstance(res, dict) else res
    return [r for r in items if r["type"].lower() == rtype.lower()]


def test_storage_is_a_private_keyless_data_lake(arm):
    (sa,) = _of(arm, "Microsoft.Storage/storageAccounts")
    p = sa["properties"]
    assert p["isHnsEnabled"] is True                       # ADLS Gen2
    assert p["allowSharedKeyAccess"] is False              # Entra sign-in only, no account keys
    assert p["allowBlobPublicAccess"] is False
    assert p["minimumTlsVersion"] == "TLS1_2" and p["supportsHttpsTrafficOnly"] is True
    assert sa["sku"]["name"] == "Standard_LRS"             # cheapest redundancy (cost pillar)


def test_lake_containers_and_soft_delete(arm):
    names = [c["name"] for c in _of(arm, "Microsoft.Storage/storageAccounts/blobServices/containers")]
    assert len(names) == 3 and all(any(f"'{layer}'" in n for n in names) for layer in ("bronze", "silver", "gold"))
    for c in _of(arm, "Microsoft.Storage/storageAccounts/blobServices/containers"):
        assert c["properties"]["publicAccess"] == "None"
    (svc,) = _of(arm, "Microsoft.Storage/storageAccounts/blobServices")
    assert svc["properties"]["deleteRetentionPolicy"]["enabled"] is True
    assert svc["properties"]["deleteRetentionPolicy"]["days"] >= 7


def test_key_vault_uses_rbac_not_access_policies(arm):
    (kv,) = _of(arm, "Microsoft.KeyVault/vaults")
    p = kv["properties"]
    assert p["enableRbacAuthorization"] is True and not p.get("accessPolicies")
    assert p["softDeleteRetentionInDays"] == 7             # short, so teardown frees the name sooner


def test_job_identity_gets_only_two_narrow_roles(arm):
    roles = _of(arm, "Microsoft.Authorization/roleAssignments")
    defs = sorted(r["properties"]["roleDefinitionId"] for r in roles)
    # job: lake + secrets + image pull; deployer (only if its id is given): lake + image push
    assert len(roles) == 5
    assert sum(BLOB_DATA_CONTRIBUTOR in d for d in defs) == 2 and sum(KV_SECRETS_USER in d for d in defs) == 1
    deployer = [r for r in roles if "deployerPrincipalId" in r["properties"]["principalId"]]
    assert sorted(BLOB_DATA_CONTRIBUTOR in r["properties"]["roleDefinitionId"] for r in deployer) == [False, True]
    assert sum(ACR_PUSH in r["properties"]["roleDefinitionId"] for r in deployer) == 1
    assert all("empty(parameters('deployerPrincipalId'))" in r["condition"] for r in deployer)
    assert not any(b in d for d in defs for b in BROAD_ROLES)
    assert all(r["properties"]["principalType"] == "ServicePrincipal" for r in roles)
    scopes = {r.get("scope", "") for r in roles}
    assert all("storageAccounts" in s or "vaults" in s or "registries" in s for s in scopes)   # one resource each


def test_defaults_tags_and_outputs(arm):
    assert arm["parameters"]["location"]["defaultValue"] == "southcentralus"   # San Antonio region
    tagged = [r for r in _of(arm, "Microsoft.Storage/storageAccounts") + _of(arm, "Microsoft.KeyVault/vaults")
              + _of(arm, "Microsoft.ManagedIdentity/userAssignedIdentities")]
    assert len(tagged) == 3 and all(r.get("tags") == "[parameters('tags')]" for r in tagged)
    assert arm["parameters"]["tags"]["defaultValue"]["project"] == "kaizen"
    assert {"storageAccountName", "keyVaultName", "jobIdentityClientId"} <= set(arm["outputs"])


def test_bootstrap_scopes_github_to_one_resource_group():
    script = (INFRA / "bootstrap.sh").read_text()
    # GitHub's token names the repo by permanent ids (first real sign-in, 2026-12-28: AADSTS700213)
    assert 'REPO_WITH_IDS="alijrizvi@144070197/kaizen-recommendation-sys@1494598623"' in script
    assert 'repo:${REPO_WITH_IDS}:ref:refs/heads/main' in script                       # only main can deploy
    assert 'RG="rg-kaizen"' in script and 'resourceGroups/${RG}' in script and "--role Owner" not in script
    assert "--scope \"$SCOPE\"" in script and "/subscriptions/${SUB_ID}\"" not in script
    assert "client-secret" not in script and "password" not in script.lower()       # keyless


def test_deployer_can_only_grant_the_narrow_data_roles():
    """Review finding: unconditioned 'RBAC Administrator' could grant Owner inside the group."""
    script = (INFRA / "bootstrap.sh").read_text()
    assert '--role "Role Based Access Control Administrator"' in script and "--condition-version \"2.0\"" in script
    allowed = script.split('ALLOWED="')[1].split('"')[0]
    assert {g.strip() for g in allowed.split(",")} == {BLOB_DATA_CONTRIBUTOR, KV_SECRETS_USER,
                                                       "7f951dda-4ed3-4680-a7ca-43fe172d538d", ACR_PUSH}
    assert not any(b in allowed for b in BROAD_ROLES)


def test_infra_workflow_is_keyless_previews_first_and_skips_without_setup():
    wf = yaml.safe_load((ROOT / ".github/workflows/infra.yml").read_text())
    job = next(iter(wf["jobs"].values()))
    assert job["permissions"] == {"id-token": "write", "contents": "read"}
    assert "vars.AZURE_CLIENT_ID" in job["if"]                            # no setup yet → skipped, not failed
    runs = " ".join(s.get("run", "") for s in job["steps"])
    assert "what-if" in runs and runs.index("what-if") < runs.index("deployment group create")
    login = next(s for s in job["steps"] if "azure/login" in s.get("uses", ""))
    assert "secrets." not in json.dumps(login)                           # ids are variables, not secrets


def test_teardown_needs_typed_confirmation():
    wf = yaml.safe_load((ROOT / ".github/workflows/infra-teardown.yml").read_text())
    trigger = wf.get("on", wf.get(True))
    assert set(trigger) == {"workflow_dispatch"}                           # never automatic
    job = next(iter(wf["jobs"].values()))
    assert "inputs.confirm == 'rg-kaizen'" in job["if"]


def test_bootstrap_is_run_as_a_file_and_is_rerunnable():
    """Cloud Shell, 2026-12-28: pasted with `set -e`, the first error closed the session."""
    script = (INFRA / "bootstrap.sh").read_text()
    assert "bash bootstrap.sh" in script and "trap " in script                 # run as a file, show the error
    assert "az provider register" in script                                   # new subscriptions need it
    lines = script.splitlines()
    assert "az role assignment delete --ids $OLD_ADMIN" in script                  # self-heals an older list
    for create in ("az identity create", "az identity federated-credential create", "az role assignment create"):
        for i, line in enumerate(lines):
            if line.strip().startswith(create):
                assert lines[i - 1].strip().startswith("if ! "), f"unguarded: {create}"   # skip if it exists


# --- 5.3: container registry -----------------------------------------------------------
ACR_PULL = "7f951dda-4ed3-4680-a7ca-43fe172d538d"


def test_registry_has_no_admin_password_and_is_pulled_by_identity(arm):
    (acr,) = _of(arm, "Microsoft.ContainerRegistry/registries")
    assert acr["sku"]["name"] == "Basic" and acr["properties"]["adminUserEnabled"] is False
    pulls = [r for r in _of(arm, "Microsoft.Authorization/roleAssignments")
             if ACR_PULL in r["properties"]["roleDefinitionId"]]
    assert len(pulls) == 1 and "registries" in pulls[0]["scope"]
    assert "id-kaizen-job" in pulls[0]["properties"]["principalId"]           # the job's identity, nobody else
    assert {"registryName", "registryLoginServer"} <= set(arm["outputs"])


# --- 5.4: weekly Container Apps Job (ADR-014) ---

def test_logs_are_capped_and_keyless(arm):
    (ws,) = _of(arm, "Microsoft.OperationalInsights/workspaces")
    assert ws["properties"]["retentionInDays"] == 30
    quota = ws["properties"]["workspaceCapping"]["dailyQuotaGb"]                 # Bicep compiles 0.1 as json('0.1')
    assert float(str(quota).removeprefix("[json('").removesuffix("')]")) <= 0.1   # well under the free 5 GB/month
    (env,) = _of(arm, "Microsoft.App/managedEnvironments")
    assert env["properties"]["appLogsConfiguration"]["destination"] == "azure-monitor"   # no workspace shared key
    assert "listKeys" not in json.dumps(arm)
    (diag,) = _of(arm, "Microsoft.Insights/diagnosticSettings")
    assert diag["properties"]["logs"][0]["categoryGroup"] == "allLogs"
    assert diag["properties"]["logAnalyticsDestinationType"] == "Dedicated"     # queryable tables, not AzureDiagnostics


def test_environment_can_give_the_job_8_gib(arm):
    # consumption-only environments stop at 2 vCPU / 4 GiB; the workload-profiles Consumption profile allows 4 / 8
    (env,) = _of(arm, "Microsoft.App/managedEnvironments")
    assert env["properties"]["workloadProfiles"] == [{"name": "Consumption", "workloadProfileType": "Consumption"}]


def test_weekly_job_is_scheduled_bounded_and_keyless(arm):
    (job,) = _of(arm, "Microsoft.App/jobs")
    conf = job["properties"]["configuration"]
    assert conf["triggerType"] == "Schedule"
    assert conf["scheduleTriggerConfig"]["cronExpression"] == "0 9 * * 0"   # Sunday 3 AM Chicago (CST), UTC cron
    assert conf["replicaTimeout"] == 5400 and conf["replicaRetryLimit"] == 0   # 90 min cap; no silent re-runs
    (reg,) = conf["registries"]
    assert "id-kaizen-job" in reg["identity"] and "passwordSecretRef" not in reg  # pulls with its identity
    assert "secrets" not in conf                                               # no secrets in 5.4 (owner)
    assert "id-kaizen-job" in json.dumps(job["identity"]["userAssignedIdentities"])
    (box,) = job["properties"]["template"]["containers"]
    assert box["resources"] == {"cpu": "[json('4.0')]", "memory": "8Gi"}
    assert box["command"] == ["python", "scripts/weekly_job.py"]
    names = {e["name"] for e in box["env"]}
    assert names == {"AZURE_STORAGE_ACCOUNT", "AZURE_CLIENT_ID"}               # identity + lake, nothing secret
    assert "kaizen-pipeline:" in box["image"]
    assert "weeklyJobName" in arm["outputs"] and "logWorkspaceId" in arm["outputs"]


def test_image_workflow_pins_the_job_to_the_pushed_sha():
    wf = (ROOT / ".github/workflows/image.yml").read_text()
    assert "az containerapp job update" in wf and '--image "$SERVER/$IMAGE:$IMAGE_TAG"' in wf


def test_run_now_workflow_is_manual_keyless_and_waits():
    wf = (ROOT / ".github/workflows/weekly-job.yml").read_text()
    doc = __import__("yaml").safe_load(wf)
    assert set(doc[True]) == {"workflow_dispatch"}                             # never on push
    assert doc["jobs"]["run"]["permissions"] == {"id-token": "write", "contents": "read"}
    assert "az containerapp job start" in wf and "az containerapp job execution show" in wf
    assert "secrets." not in wf
    # OIDC tokens expire after 5 min: a fresh sign-in must come right before the log query (live failure, 5.4)
    steps = doc["jobs"]["run"]["steps"]
    logins = [i for i, s in enumerate(steps) if str(s.get("uses", "")).startswith("azure/login")]
    query = next(i for i, s in enumerate(steps) if "log-analytics query" in s.get("run", ""))
    assert len(logins) == 2 and logins[-1] == query - 1
    assert "execution" in doc[True]["workflow_dispatch"]["inputs"]               # re-read a past run's log
    assert "ContainerAppConsoleLogs, AzureDiagnostics" in wf                     # first live query found 0 rows


# --- 5.6: alerts + runbook ---

def test_failed_or_held_weekly_job_emails_the_owner(arm):
    (group,) = _of(arm, "Microsoft.Insights/actionGroups")
    (alert,) = _of(arm, "Microsoft.Insights/metricAlerts")
    for r in (group, alert):
        assert "empty(parameters('alertEmail'))" in r["condition"]       # no email given -> no alert resources
    assert arm["parameters"]["alertEmail"]["type"] == "securestring"     # kept out of deployment history
    (receiver,) = group["properties"]["emailReceivers"]
    assert receiver["emailAddress"] == "[parameters('alertEmail')]"
    assert "smsReceivers" not in group["properties"] and "webhookReceivers" not in group["properties"]
    (crit,) = alert["properties"]["criteria"]["allOf"]
    assert crit["metricName"] == "Executions" and crit["metricNamespace"] == "Microsoft.App/jobs"
    assert crit["dimensions"] == [{"name": "state", "operator": "Include", "values": ["Failed"]}]
    assert crit["operator"] == "GreaterThan" and crit["threshold"] == 0 and crit["timeAggregation"] == "Total"
    assert "job-kaizen-weekly" in json.dumps(alert["properties"]["scopes"]) or "weeklyJob" in json.dumps(alert)


def test_alert_email_comes_from_a_secret_never_the_repo():
    wf = (ROOT / ".github/workflows/infra.yml").read_text()
    assert "secrets.ALERT_EMAIL" in wf and wf.count('alertEmail="$ALERT_EMAIL"') == 2   # what-if and deploy
    assert "@" not in (ROOT / "infra/main.bicep").read_text().split("param alertEmail")[1].split("\n")[0]


def test_fire_drill_fails_on_purpose_and_expects_it():
    doc = __import__("yaml").safe_load((ROOT / ".github/workflows/weekly-job.yml").read_text())
    assert "drill" in doc[True]["workflow_dispatch"]["inputs"]
    wf = (ROOT / ".github/workflows/weekly-job.yml").read_text()
    assert "fire drill" in wf and "--command /bin/false" in wf
    assert "--args -c" not in wf          # live failure: az's parser read "-c" as one of its own flags


def test_runbook_covers_every_alert():
    book = (ROOT / "docs/RUNBOOK.md").read_text().lower()
    for case in ("weekly job failed", "model held", "drift", "cost", "teardown", "exit code 3", "fire drill"):
        assert case in book, case


def test_deploy_failures_cannot_hide_behind_a_pipe():
    # live: `az deployment group create ... | tee` exited 0 for 3 runs while Azure reported DeploymentFailed
    doc = __import__("yaml").safe_load((ROOT / ".github/workflows/infra.yml").read_text())
    assert doc["defaults"]["run"]["shell"] == "bash"       # GitHub's `bash` = bash -eo pipefail


def test_bootstrap_registers_every_provider_main_bicep_uses():
    # live: Microsoft.Insights (diagnostic settings, alerts) was never registered -> no logs, no alert
    script = (ROOT / "infra/bootstrap.sh").read_text()
    used = {t.split("/")[0] for t in __import__("re").findall(r"'(Microsoft\.[A-Za-z]+/[A-Za-z]+)@", (ROOT / "infra/main.bicep").read_text())}
    used.discard("Microsoft.Authorization")               # always registered
    for ns in used:
        assert ns in script, ns


# --- 5.7: teardown + "still runs without Azure" ---

def _azure_steps():
    import re

    import yaml
    for wf in sorted((ROOT / ".github/workflows").glob("*.yml")):
        doc = yaml.safe_load(wf.read_text())
        for job_name, job in doc["jobs"].items():
            for step in job.get("steps", []):
                run, uses = step.get("run") or "", step.get("uses") or ""
                if "azure/login" in uses or re.search(r"(^|\s|\()az\s", run) or "lake_sync.py" in run:
                    yield wf.name, job, step


def test_every_azure_step_is_skipped_when_azure_is_not_configured():
    # after teardown (and in any fork) removing the AZURE_CLIENT_ID variable must switch Azure off cleanly
    steps = list(_azure_steps())
    assert len(steps) >= 15                                                  # the audit saw the real steps
    gates = ("AZURE_CLIENT_ID", "AZURE_STORAGE_ACCOUNT", "inputs.confirm", "env.RUN")
    for name, job, step in steps:
        guard = f"{job.get('if', '')} {step.get('if', '')}"
        assert any(g in guard for g in gates) or "AZURE_STORAGE_ACCOUNT" in (step.get("run") or ""), \
            f"{name}: {step.get('name')}"


def test_teardown_confirms_deletion_and_says_what_to_switch_off():
    wf = (ROOT / ".github/workflows/infra-teardown.yml").read_text()
    assert "az group exists --name rg-kaizen" in wf                          # proves it's gone, not just asked
    doc = __import__("yaml").safe_load(wf)
    last = doc["jobs"]["teardown"]["steps"][-1]["run"]
    assert "GITHUB_STEP_SUMMARY" in last and "delete AZURE_CLIENT_ID" in last   # next step for the owner
    book = (ROOT / "docs/RUNBOOK.md").read_text()
    assert "delete the `AZURE_CLIENT_ID` repository variable" in book


def test_no_secrets_in_history_scan_is_configured():
    # owner's done check 1: gitleaks over the whole history; only documented false positives ignored
    ignore = (ROOT / ".gitleaksignore").read_text()
    entries = [ln for ln in ignore.splitlines() if ln and not ln.startswith("#")]
    assert entries and all(":generic-api-key:" in e for e in entries)
