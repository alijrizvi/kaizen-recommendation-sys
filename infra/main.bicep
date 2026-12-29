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

@description('Image tag the weekly job runs. The image workflow pins each new commit SHA after a push.')
param jobImageTag string = 'latest'

@secure()
@description('Owner email for alerts (5.6). From the ALERT_EMAIL GitHub secret; empty = no alerts.')
param alertEmail string = ''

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

// Container images for the pipeline job (5.3). No admin user: GitHub pushes with AcrPush, the job
// pulls with AcrPull (registries in RBAC mode honor only these data roles, not Contributor).
resource registry 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: 'acrkaizen${suffix}'
  location: location
  tags: tags
  sku: {
    name: 'Basic' // cheapest tier; plenty for one weekly image
  }
  properties: {
    adminUserEnabled: false // no shared registry password
  }
}

// The job may pull images, and only from this registry.
resource jobCanPullImages 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: registry
  name: guid(registry.id, jobIdentity.id, 'acr-pull')
  properties: {
    // AcrPull (built-in role id, same in every tenant)
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '7f951dda-4ed3-4680-a7ca-43fe172d538d')
    principalId: jobIdentity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

// GitHub Actions may push images, and only to this registry (5.3).
resource deployerCanPushImages 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(deployerPrincipalId)) {
  scope: registry
  name: guid(registry.id, deployerPrincipalId, 'acr-push')
  properties: {
    // AcrPush (built-in role id, same in every tenant)
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '8311e382-0749-4cb8-b61a-304f252e45ec')
    principalId: deployerPrincipalId
    principalType: 'ServicePrincipal'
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

// --- 5.4: the weekly job (lean refresh), its building and its black-box recorder ---

// Where the job's logs land. Capped twice: 30-day retention and a 0.1 GB daily ingestion limit.
resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'log-kaizen-${suffix}'
  location: location
  tags: tags
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: 30
    workspaceCapping: {
      dailyQuotaGb: json('0.1')
    }
  }
}

// The "building" jobs run in. Workload profiles + the Consumption profile: pay per second, free grant,
// and up to 4 vCPU / 8 GiB (consumption-only environments stop at 2 / 4).
resource jobsEnv 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: 'cae-kaizen-${suffix}'
  location: location
  tags: tags
  properties: {
    appLogsConfiguration: {
      destination: 'azure-monitor' // routed by the diagnostic setting below; no workspace key involved
    }
    workloadProfiles: [
      {
        name: 'Consumption'
        workloadProfileType: 'Consumption'
      }
    ]
  }
}

resource jobsEnvLogs 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  scope: jobsEnv
  name: 'to-log-analytics'
  properties: {
    workspaceId: logs.id
    logAnalyticsDestinationType: 'Dedicated' // own tables (ContainerAppConsoleLogs), not the legacy AzureDiagnostics
    logs: [
      {
        categoryGroup: 'allLogs'
        enabled: true
      }
    ]
  }
}

// The weekly lean refresh: Sunday 09:00 UTC = 3 AM in Chicago (CST). Runs our image with the job's
// own identity (pull from the registry, read/write the lake). No secrets, no passwords.
resource weeklyJob 'Microsoft.App/jobs@2024-03-01' = {
  name: 'job-kaizen-weekly'
  location: location
  tags: tags
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${jobIdentity.id}': {}
    }
  }
  properties: {
    environmentId: jobsEnv.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Schedule'
      replicaTimeout: 5400 // 90 minutes, then it's stopped (cost and hang guard)
      replicaRetryLimit: 0 // a failure is reported, not silently retried
      scheduleTriggerConfig: {
        cronExpression: '0 9 * * 0'
        parallelism: 1
        replicaCompletionCount: 1
      }
      registries: [
        {
          server: registry.properties.loginServer
          identity: jobIdentity.id
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'pipeline'
          image: '${registry.properties.loginServer}/kaizen-pipeline:${jobImageTag}'
          command: [
            'python'
            'scripts/weekly_job.py'
          ]
          resources: {
            cpu: json('4.0')
            memory: '8Gi'
          }
          env: [
            {
              name: 'AZURE_STORAGE_ACCOUNT'
              value: lake.name
            }
            {
              name: 'AZURE_CLIENT_ID' // tells the Azure SDK which managed identity to sign in as
              value: jobIdentity.properties.clientId
            }
          ]
        }
      ]
    }
  }
  dependsOn: [
    jobCanPullImages
    jobCanUseLake
  ]
}

// --- 5.6: an email when the weekly job fails or a model is held (exit 3 also counts as Failed) ---

resource ownerEmail 'Microsoft.Insights/actionGroups@2023-01-01' = if (!empty(alertEmail)) {
  name: 'ag-kaizen-owner'
  location: 'global'
  tags: tags
  properties: {
    groupShortName: 'kaizen'
    enabled: true
    emailReceivers: [
      {
        name: 'owner'
        emailAddress: alertEmail
        useCommonAlertSchema: true
      }
    ]
  }
}

// One metric time series (failed executions of one job): inside the free monthly allowance.
resource jobFailedAlert 'Microsoft.Insights/metricAlerts@2018-03-01' = if (!empty(alertEmail)) {
  name: 'alert-kaizen-weekly-failed'
  location: 'global'
  tags: tags
  properties: {
    description: 'Weekly job failed or the promotion gate held the model. See docs/RUNBOOK.md.'
    severity: 2
    enabled: true
    scopes: [
      weeklyJob.id
    ]
    evaluationFrequency: 'PT15M'
    windowSize: 'PT1H'
    autoMitigate: true
    criteria: {
      'odata.type': 'Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria'
      allOf: [
        {
          name: 'failed-executions'
          criterionType: 'StaticThresholdCriterion'
          metricNamespace: 'Microsoft.App/jobs'
          metricName: 'Executions'
          dimensions: [
            {
              name: 'state'
              operator: 'Include'
              values: [
                'Failed'
              ]
            }
          ]
          operator: 'GreaterThan'
          threshold: 0
          timeAggregation: 'Total'
        }
      ]
    }
    actions: [
      {
        actionGroupId: ownerEmail.id
      }
    ]
  }
}

output storageAccountName string = lake.name
output keyVaultName string = vault.name
output jobIdentityClientId string = jobIdentity.properties.clientId
output registryName string = registry.name
output registryLoginServer string = registry.properties.loginServer
output weeklyJobName string = weeklyJob.name
output logWorkspaceId string = logs.properties.customerId
