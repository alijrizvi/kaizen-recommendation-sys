// Kaizen · Phase 5.1 foundations (ADR-014). Deployed into resource group rg-kaizen by
// .github/workflows/infra.yml, keyless (GitHub OIDC). Later slices add the registry (5.3)
// and the scheduled job + logs (5.4) to this same file.
//
// What it creates, and why:
//   - a data lake (ADLS Gen2) with bronze/silver/gold containers: the lake persists between runs
//   - a Key Vault in RBAC mode: the OpenAI key lives here, never in code
//   - a user-assigned managed identity for the pipeline job, with exactly two narrow roles

@description('Azure region. South Central US is in San Antonio.')
param location string = 'southcentralus'

@description('Tags on every resource, so cost reports and teardown can find them.')
param tags object = {
  project: 'kaizen'
  owner: 'ali'
  managedBy: 'bicep'
}

@description('Object id of the GitHub deploy identity (id-kaizen-github). The pipeline on GitHub reads and writes the lake as this identity. Empty = skip.')
param deployerPrincipalId string = ''

var suffix = uniqueString(resourceGroup().id)


resource jobIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-kaizen-job'
  location: location
  tags: tags
}

resource lake 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: 'stkaizen${suffix}'
  location: location
  tags: tags
  kind: 'StorageV2'
  sku: {
    name: 'Standard_LRS' // cheapest redundancy; Bronze can be replayed, so one copy is enough
  }
  properties: {
    isHnsEnabled: true // hierarchical namespace = ADLS Gen2 (real folders for the medallion layers)
    allowSharedKeyAccess: false // no account keys: every caller signs in with Entra ID
    allowBlobPublicAccess: false
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
    accessTier: 'Hot'
  }
}

resource blobs 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: lake
  name: 'default'
  properties: {
    deleteRetentionPolicy: {
      enabled: true // an accidental delete can be undone for 7 days
      days: 7
    }
  }
}

resource bronze 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobs
  name: 'bronze'
  properties: { publicAccess: 'None' }
}

resource silver 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobs
  name: 'silver'
  properties: { publicAccess: 'None' }
}

resource gold 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobs
  name: 'gold'
  properties: { publicAccess: 'None' }
}

resource vault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: 'kv-kaizen-${suffix}'
  location: location
  tags: tags
  properties: {
    tenantId: subscription().tenantId
    sku: {
      family: 'A'
      name: 'standard'
    }
    enableRbacAuthorization: true // roles, not legacy access policies
    softDeleteRetentionInDays: 7 // shortest allowed, so a teardown frees the name sooner
    publicNetworkAccess: 'Enabled' // private endpoints are the "at 100x" step (ADR-014)
  }
}

// The job may read and write lake data, and only in this storage account.
resource jobCanUseLake 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: lake
  name: guid(lake.id, jobIdentity.id, 'blob-data-contributor')
  properties: {
    // Storage Blob Data Contributor (built-in role id, same in every tenant)
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'ba92f5b4-2d11-453d-a403-e96b0029c9fe')
    principalId: jobIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

// The job may read secret values, and only in this vault. It cannot create or delete them.
resource jobCanReadSecrets 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: vault
  name: guid(vault.id, jobIdentity.id, 'kv-secrets-user')
  properties: {
    // Key Vault Secrets User (built-in role id, same in every tenant)
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4633458b-17de-408a-b874-0445c86b69e6')
    principalId: jobIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

// GitHub Actions (the pipeline) may read and write lake data too, and only in this storage account (5.2).
resource deployerCanUseLake 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(deployerPrincipalId)) {
  scope: lake
  name: guid(lake.id, deployerPrincipalId, 'blob-data-contributor')
  properties: {
    // Storage Blob Data Contributor (built-in role id, same in every tenant)
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'ba92f5b4-2d11-453d-a403-e96b0029c9fe')
    principalId: deployerPrincipalId
    principalType: 'ServicePrincipal'
  }
}

output storageAccountName string = lake.name
output keyVaultName string = vault.name
output jobIdentityClientId string = jobIdentity.properties.clientId
