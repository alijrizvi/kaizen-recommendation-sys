#!/usr/bin/env bash
# One-time setup, run by the owner in Azure Cloud Shell (Bash) in the browser. ~3 minutes.
# It lets GitHub Actions deploy to ONE resource group with no stored key (OIDC).
#
# RUN IT AS A FILE, DON'T PASTE IT. Pasted into the prompt, `set -e` applies to the Cloud Shell
# session itself, so the first error closes the session ("disconnected") and hides the message.
# In https://shell.azure.com (Bash), run this one line:
#
#   curl -fsSL https://raw.githubusercontent.com/alijrizvi/kaizen-recommendation-sys/main/infra/bootstrap.sh -o bootstrap.sh && bash bootstrap.sh
#
# Then copy the three ids it prints into GitHub: Settings > Secrets and variables > Actions >
# Variables tab > "New repository variable" (repository variables, not environment variables).
#
# Safe to re-run: every step checks first and skips what already exists.
set -euo pipefail
trap 'echo; echo "Stopped at line ${LINENO}: ${BASH_COMMAND}"; echo "Fix the error above and run: bash bootstrap.sh"' ERR

RG="rg-kaizen"
LOCATION="southcentralus"                       # San Antonio
REPO="alijrizvi/kaizen-recommendation-sys"
# GitHub's OIDC token names the repo by its permanent ids (owner@id/repo@id), so a deleted and
# re-created repo with the same name can't inherit this trust. Ids: GitHub API /repos/<owner>/<repo>.
REPO_WITH_IDS="alijrizvi@144070197/kaizen-recommendation-sys@1494598623"
DEPLOYER="id-kaizen-github"                     # the identity GitHub Actions signs in as

SUB_ID="$(az account show --query id -o tsv)"
TENANT_ID="$(az account show --query tenantId -o tsv)"
SCOPE="/subscriptions/${SUB_ID}/resourceGroups/${RG}"

# A brand-new subscription must switch on each service family before first use
# ("MissingSubscriptionRegistration" otherwise). Registering is free and idempotent.
echo "Registering the Azure services Kaizen uses (first time can take a few minutes)..."
for NS in Microsoft.ManagedIdentity Microsoft.Storage Microsoft.KeyVault \
          Microsoft.ContainerRegistry Microsoft.App Microsoft.OperationalInsights Microsoft.Insights; do
  STATE="$(az provider show --namespace "$NS" --query registrationState -o tsv 2>/dev/null || echo NotRegistered)"
  if [ "$STATE" != "Registered" ]; then
    echo "  - $NS"
    az provider register --namespace "$NS" --wait -o none
  fi
done

echo "Creating resource group ${RG} in ${LOCATION}..."
az group create --name "$RG" --location "$LOCATION" --tags project=kaizen owner=ali -o none

echo "Creating the deploy identity ${DEPLOYER}..."
if ! az identity show -g "$RG" -n "$DEPLOYER" -o none 2>/dev/null; then
  az identity create --resource-group "$RG" --name "$DEPLOYER" --tags project=kaizen -o none
fi
CLIENT_ID="$(az identity show -g "$RG" -n "$DEPLOYER" --query clientId -o tsv)"
PRINCIPAL_ID="$(az identity show -g "$RG" -n "$DEPLOYER" --query principalId -o tsv)"

echo "Trusting GitHub Actions on the main branch only (keyless OIDC)..."
if ! az identity federated-credential show -g "$RG" --identity-name "$DEPLOYER" --name github-main-ids -o none 2>/dev/null; then
  az identity federated-credential create \
    --resource-group "$RG" --identity-name "$DEPLOYER" --name github-main-ids \
    --issuer "https://token.actions.githubusercontent.com" \
    --subject "repo:${REPO_WITH_IDS}:ref:refs/heads/main" \
    --audiences "api://AzureADTokenExchange" -o none
fi

has_role() {  # has_role "<role name>": is it already assigned on the group?
  [ -n "$(az role assignment list --assignee "$PRINCIPAL_ID" --role "$1" --scope "$SCOPE" --query '[0].id' -o tsv)" ]
}

echo "Granting roles on ${RG} only (not the subscription)..."
sleep 20   # a new identity takes a few seconds to appear to role assignments
if ! has_role "Contributor"; then
  az role assignment create --assignee-object-id "$PRINCIPAL_ID" --assignee-principal-type ServicePrincipal \
    --role "Contributor" --scope "$SCOPE" -o none
fi

# It may hand out ONLY the narrow data roles main.bicep needs, never Owner or anything broad:
#   ba92f5b4... Storage Blob Data Contributor · 4633458b... Key Vault Secrets User
#   7f951dda... AcrPull (job pulls images) · 8311e382... AcrPush (GitHub pushes images, 5.3)
ALLOWED="ba92f5b4-2d11-453d-a403-e96b0029c9fe, 4633458b-17de-408a-b874-0445c86b69e6, 7f951dda-4ed3-4680-a7ca-43fe172d538d, 8311e382-0749-4cb8-b61a-304f252e45ec"
CONDITION="((!(ActionMatches{'Microsoft.Authorization/roleAssignments/write'})) OR (@Request[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {${ALLOWED}})) AND ((!(ActionMatches{'Microsoft.Authorization/roleAssignments/delete'})) OR (@Resource[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {${ALLOWED}}))"
# An older setup may carry a narrower list (before AcrPush, 5.3): replace that assignment.
OLD_ADMIN="$(az role assignment list --assignee "$PRINCIPAL_ID" --role "Role Based Access Control Administrator" \
  --scope "$SCOPE" --query "[?!contains(condition, '8311e382-0749-4cb8-b61a-304f252e45ec')].id" -o tsv)"
if [ -n "$OLD_ADMIN" ]; then
  echo "Updating the allowed-roles list (adds AcrPush)..."
  az role assignment delete --ids $OLD_ADMIN -o none
fi
if ! has_role "Role Based Access Control Administrator"; then
  az role assignment create --assignee-object-id "$PRINCIPAL_ID" --assignee-principal-type ServicePrincipal \
    --role "Role Based Access Control Administrator" --scope "$SCOPE" \
    --condition "$CONDITION" --condition-version "2.0" -o none
fi

cat <<EOF

Done. Add these three as GitHub repository VARIABLES (not secrets, not environment variables):
  AZURE_CLIENT_ID       = ${CLIENT_ID}
  AZURE_TENANT_ID       = ${TENANT_ID}
  AZURE_SUBSCRIPTION_ID = ${SUB_ID}
Then run Actions > "Azure infrastructure" > Run workflow.
EOF
