#!/usr/bin/env bash
# One-time setup, run by the owner in Azure Cloud Shell (Bash) in the browser. ~2 minutes.
# It lets GitHub Actions deploy to ONE resource group with no stored key (OIDC).
#
#   1. Open https://shell.azure.com (choose Bash; "No storage account required" is fine)
#   2. Paste this whole file and press Enter
#   3. Copy the three ids it prints into GitHub: Settings > Secrets and variables > Actions >
#      Variables tab > New repository variable (they are ids, not secrets)
#
# Safe to re-run: every step checks or overwrites the same names.
set -euo pipefail

RG="rg-kaizen"
LOCATION="southcentralus"                       # San Antonio
REPO="alijrizvi/kaizen-recommendation-sys"
DEPLOYER="id-kaizen-github"                     # the identity GitHub Actions signs in as

SUB_ID="$(az account show --query id -o tsv)"
TENANT_ID="$(az account show --query tenantId -o tsv)"
SCOPE="/subscriptions/${SUB_ID}/resourceGroups/${RG}"

echo "Creating resource group ${RG} in ${LOCATION}..."
az group create --name "$RG" --location "$LOCATION" --tags project=kaizen owner=ali -o none

echo "Creating the deploy identity ${DEPLOYER}..."
az identity create --resource-group "$RG" --name "$DEPLOYER" --tags project=kaizen -o none
CLIENT_ID="$(az identity show -g "$RG" -n "$DEPLOYER" --query clientId -o tsv)"
PRINCIPAL_ID="$(az identity show -g "$RG" -n "$DEPLOYER" --query principalId -o tsv)"

echo "Trusting GitHub Actions on the main branch only (keyless OIDC)..."
az identity federated-credential create \
  --resource-group "$RG" --identity-name "$DEPLOYER" --name github-main \
  --issuer "https://token.actions.githubusercontent.com" \
  --subject "repo:${REPO}:ref:refs/heads/main" \
  --audiences "api://AzureADTokenExchange" -o none

echo "Granting roles on ${RG} only (not the subscription)..."
sleep 20   # a new identity takes a few seconds to appear to role assignments
az role assignment create --assignee-object-id "$PRINCIPAL_ID" --assignee-principal-type ServicePrincipal \
  --role "Contributor" --scope "$SCOPE" -o none

# It may hand out ONLY the narrow data roles main.bicep needs, never Owner or anything broad:
#   ba92f5b4... Storage Blob Data Contributor · 4633458b... Key Vault Secrets User · 7f951dda... AcrPull
ALLOWED="ba92f5b4-2d11-453d-a403-e96b0029c9fe, 4633458b-17de-408a-b874-0445c86b69e6, 7f951dda-4ed3-4680-a7ca-43fe172d538d"
CONDITION="((!(ActionMatches{'Microsoft.Authorization/roleAssignments/write'})) OR (@Request[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {${ALLOWED}})) AND ((!(ActionMatches{'Microsoft.Authorization/roleAssignments/delete'})) OR (@Resource[Microsoft.Authorization/roleAssignments:RoleDefinitionId] ForAnyOfAnyValues:GuidEquals {${ALLOWED}}))"
az role assignment create --assignee-object-id "$PRINCIPAL_ID" --assignee-principal-type ServicePrincipal \
  --role "Role Based Access Control Administrator" --scope "$SCOPE" \
  --condition "$CONDITION" --condition-version "2.0" -o none

cat <<EOF

Done. Add these three as GitHub repository VARIABLES (not secrets):
  AZURE_CLIENT_ID       = ${CLIENT_ID}
  AZURE_TENANT_ID       = ${TENANT_ID}
  AZURE_SUBSCRIPTION_ID = ${SUB_ID}
Then run Actions > "Azure infrastructure" > Run workflow.
EOF
