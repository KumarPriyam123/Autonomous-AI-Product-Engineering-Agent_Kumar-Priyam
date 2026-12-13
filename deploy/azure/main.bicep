// CredResolve on Azure: Container Apps + PostgreSQL Flexible Server + Key Vault + Container Registry.
//
// Deployed by deploy/azure/deploy.sh in two passes:
//   1. deployApp=false  -> registry, vault, database, logs, Container Apps environment
//   2. (az acr build pushes the image; or a public GHCR image is used via externalImage)
//   3. deployApp=true   -> the container app itself, pulling the image with a managed identity
// Secrets live in Key Vault; the app reads them through Key Vault references, never as plain values.

targetScope = 'resourceGroup'

@description('Short name used in every resource name.')
@minLength(3)
@maxLength(12)
param prefix string = 'credresolve'

param location string = resourceGroup().location

@description('Create the container app (needs the image in the registry already).')
param deployApp bool = false

@description('Image tag in the registry, e.g. the git commit SHA.')
param imageTag string = 'latest'

@description('Full public image reference to run instead of the registry image, e.g. ghcr.io/owner/credresolve:abc1234. Used when ACR Tasks are blocked (Azure for Students and other free-credit subscriptions).')
param externalImage string = ''

@description('Have the app read its secrets through Key Vault references. Not supported on Container Apps express environments.')
param keyVaultReferences bool = false

@secure()
@description('Gemini API key used by the agent at runtime.')
param geminiApiKey string

@secure()
param postgresPassword string

@secure()
param jwtSecret string

@secure()
@description('HMAC secret for POST /api/webhooks/github.')
param githubWebhookSecret string

@secure()
@description('Optional: lets the agent open real PRs against sandbox/collectx. Empty = save patches instead.')
param githubToken string = ''

@secure()
@description('Optional: NVIDIA NIM key (build.nvidia.com) for the "nim:" fallback models. Empty = Gemini only.')
param nvidiaApiKey string = ''

param githubRepo string = 'KumarPriyam123/Autonomous-AI-Product-Engineering-Agent_Kumar-Priyam'

@description('Gemini models; override if your tier lacks one.')
param modelAgent string = 'gemini-4-hydrogen'
param modelStrong string = 'gemini-4-neon'
param modelCheap string = 'gemini-3.5-flash-lite'

param postgresSku string = 'Standard_B1ms'
param postgresTier string = 'Burstable'
param postgresAdmin string = 'credresolve'

@description('Container size. The sandbox test runner needs about 1 GiB headroom.')
param cpu string = '1.0'
param memory string = '2Gi'

var suffix = uniqueString(resourceGroup().id, prefix)
var names = {
  logs: '${prefix}-logs'
  acr: toLower(replace('${prefix}${suffix}', '-', ''))
  identity: '${prefix}-id'
  vault: take('${prefix}-kv-${suffix}', 24)
  postgres: '${prefix}-pg-${suffix}'
  env: '${prefix}-env'
  app: '${prefix}-app'
}
var dbName = 'credresolve'
var acrPull = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '7f951dda-4ed3-4680-a7ca-43fe172d538d')
var kvSecretsUser = subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4633458b-17de-408a-b874-0445c86b69e6')
var tags = { app: 'credresolve' }

// ------------------------------------------------------------------ observability
resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: names.logs
  location: location
  tags: tags
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
  }
}

// ------------------------------------------------------------------ identity, registry, vault
resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: names.identity
  location: location
  tags: tags
}

resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: names.acr
  location: location
  tags: tags
  sku: { name: 'Basic' }
  properties: { adminUserEnabled: false }
}

resource acrPullRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(acr.id, identity.id, acrPull)
  scope: acr
  properties: {
    roleDefinitionId: acrPull
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

resource vault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: names.vault
  location: location
  tags: tags
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 7
  }
}

resource vaultRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(vault.id, identity.id, kvSecretsUser)
  scope: vault
  properties: {
    roleDefinitionId: kvSecretsUser
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
  }
}

// ------------------------------------------------------------------ database
resource postgres 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: names.postgres
  location: location
  tags: tags
  sku: { name: postgresSku, tier: postgresTier }
  properties: {
    version: '16'
    administratorLogin: postgresAdmin
    administratorLoginPassword: postgresPassword
    storage: { storageSizeGB: 32 }
    backup: { backupRetentionDays: 7, geoRedundantBackup: 'Disabled' }
    highAvailability: { mode: 'Disabled' }
    network: { publicNetworkAccess: 'Enabled' }
    authConfig: { passwordAuth: 'Enabled', activeDirectoryAuth: 'Disabled' }
  }
}

resource database 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2024-08-01' = {
  parent: postgres
  name: dbName
  properties: { charset: 'UTF8', collation: 'en_US.utf8' }
}

// 0.0.0.0-0.0.0.0 is Azure's "allow Azure services" rule: the container app has no fixed outbound IP on the
// consumption plan. TLS is enforced by the server (sslmode=require below).
resource allowAzure 'Microsoft.DBforPostgreSQL/flexibleServers/firewallRules@2024-08-01' = {
  parent: postgres
  name: 'AllowAzureServices'
  properties: { startIpAddress: '0.0.0.0', endIpAddress: '0.0.0.0' }
}

// ------------------------------------------------------------------ secrets
// Both host names are deterministic, which lets the secret list be computed at the start of the deployment.
var postgresHost = '${names.postgres}.postgres.database.azure.com'
var vaultUri = 'https://${names.vault}${environment().suffixes.keyvaultDns}/'
var databaseUrl = 'postgresql+psycopg://${postgresAdmin}:${postgresPassword}@${postgresHost}:5432/${dbName}?sslmode=require'
var secretValues = union({
  'gemini-api-key': geminiApiKey
  'jwt-secret': jwtSecret
  'database-url': databaseUrl
  'github-webhook-secret': githubWebhookSecret
}, empty(githubToken) ? {} : { 'github-token': githubToken }, empty(nvidiaApiKey) ? {} : { 'nvidia-api-key': nvidiaApiKey })

resource secrets 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = [for s in items(secretValues): {
  parent: vault
  name: s.key
  properties: { value: s.value }
}]

// ------------------------------------------------------------------ container apps
resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: names.env
  location: location
  tags: tags
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logs.properties.customerId
        sharedKey: logs.listKeys().primarySharedKey
      }
    }
  }
}

// Key Vault references are not supported on Container Apps "express" environments, which some subscriptions
// (Azure for Students) get. By default the app therefore holds the secret values itself (encrypted at rest by
// Container Apps); Key Vault keeps the source copy. Set keyVaultReferences=true on a regular environment.
var secretRefs = [for s in items(secretValues): keyVaultReferences ? {
  name: s.key
  keyVaultUrl: '${vaultUri}secrets/${s.key}'
  identity: identity.id
} : {
  name: s.key
  value: s.value
}]

var baseEnv = [
  { name: 'APP_ENV', value: 'prod' }
  { name: 'LLM_PROVIDER', value: 'gemini' }
  { name: 'LLM_MODEL_AGENT', value: modelAgent }
  { name: 'LLM_MODEL_STRONG', value: modelStrong }
  { name: 'LLM_MODEL_CHEAP', value: modelCheap }
  { name: 'GITHUB_REPO', value: githubRepo }
  { name: 'GEMINI_API_KEY', secretRef: 'gemini-api-key' }
  { name: 'JWT_SECRET', secretRef: 'jwt-secret' }
  { name: 'DATABASE_URL', secretRef: 'database-url' }
  { name: 'GITHUB_WEBHOOK_SECRET', secretRef: 'github-webhook-secret' }
  { name: 'FOLLOWUP_SCHEDULER', value: 'true' }
]
var appEnv = concat(baseEnv,
  empty(githubToken) ? [] : [{ name: 'GITHUB_TOKEN', secretRef: 'github-token' }],
  empty(nvidiaApiKey) ? [] : [{ name: 'NVIDIA_API_KEY', secretRef: 'nvidia-api-key' }])

resource app 'Microsoft.App/containerApps@2024-03-01' = if (deployApp) {
  name: names.app
  location: location
  tags: tags
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${identity.id}': {} }
  }
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 8000
        transport: 'auto'
        allowInsecure: false
      }
      registries: empty(externalImage) ? [{ server: acr.properties.loginServer, identity: identity.id }] : []
      secrets: secretRefs
    }
    template: {
      containers: [{
        name: 'credresolve'
        image: empty(externalImage) ? '${acr.properties.loginServer}/credresolve:${imageTag}' : externalImage
        resources: { cpu: json(cpu), memory: memory }
        env: appEnv
        probes: [
          {
            type: 'Startup'
            httpGet: { path: '/api/health', port: 8000 }
            initialDelaySeconds: 5
            periodSeconds: 5
            failureThreshold: 24
          }
          {
            type: 'Liveness'
            httpGet: { path: '/api/health', port: 8000 }
            periodSeconds: 30
          }
        ]
      }]
      // One replica on purpose: live updates (SSE), the agent run queue and the follow-up scheduler are
      // in-process. See docs/LIMITATIONS.md before scaling out.
      scale: { minReplicas: 1, maxReplicas: 1 }
    }
  }
  dependsOn: [acrPullRole, vaultRole, secrets, database, allowAzure]
}

output acrName string = acr.name
output acrLoginServer string = acr.properties.loginServer
output vaultName string = vault.name
output postgresHost string = postgres.properties.fullyQualifiedDomainName
output appName string = names.app
output appUrl string = deployApp ? 'https://${app!.properties.configuration.ingress.fqdn}' : ''
