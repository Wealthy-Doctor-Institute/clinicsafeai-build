// PHI de-identification service on Azure Container Apps.
//
// Deploys into ONE resource group in the clinic's own subscription (the covered entity's tenant):
//   - Virtual network: an app subnet (Container Apps) and a private-endpoint subnet
//   - Network security group on the app subnet: outbound limited to what the platform needs,
//     everything else to the internet denied
//   - Log Analytics workspace (application audit events + platform logs)
//   - User-assigned managed identity (pulls the image, reads Key Vault secrets; no passwords)
//   - Key Vault (RBAC, purge protection, private endpoint) holding the surrogate key and the
//     Entra client secret used by built-in authentication
//   - Azure Container Registry, Premium (required for private endpoints), private endpoint
//   - Container Apps environment (workload profiles, VNet-integrated, internal or external ingress)
//   - The container app with Microsoft Entra ID built-in authentication, IP restrictions,
//     sticky sessions, health probes, and secrets referenced from Key Vault
//
// Not deployed here (done once by an Entra administrator, see docs/DEPLOYMENT.md):
//   - The Entra app registration (app roles Deid.User and Deid.Admin, assignment required)
//
// Validated with `bicep build` and `bicep lint` only. It has not been deployed by the author;
// run the pilot validation steps in docs/DEPLOYMENT.md before production use.

targetScope = 'resourceGroup'

@description('Azure region. Use a region where every service below is available.')
param location string = resourceGroup().location

@description('Short lowercase prefix for resource names, e.g. "clinicdeid".')
@minLength(3)
@maxLength(12)
param prefix string

@description('Container image reference, e.g. <acr>.azurecr.io/phi-deid:1.0.0. Leave empty for the first deployment (a placeholder image is used until the real image is pushed).')
param image string = ''

@description('Application (client) ID of the Entra app registration used for sign-in.')
param entraClientId string

@description('Entra client secret for built-in authentication. Stored in Key Vault, never in the app.')
@secure()
param entraClientSecret string

@description('Surrogate/fingerprint HMAC key: a random value of at least 32 characters (e.g. openssl rand -hex 32). Rotating it changes every surrogate.')
@secure()
@minLength(32)
param deidSecret string

@description('true: the app has a public HTTPS endpoint (restricted by allowedIpRanges and Entra sign-in). false: reachable only from the virtual network (VPN/ExpressRoute required).')
param externalIngress bool = true

@description('CIDR ranges allowed to reach the app, e.g. the clinic\'s public egress IPs. Empty = no IP restriction (sign-in still required).')
param allowedIpRanges array = []

@description('Address space for the virtual network.')
param vnetAddressPrefix string = '10.60.0.0/16'

@description('Container Apps subnet (workload profiles environments need at least /27).')
param appSubnetPrefix string = '10.60.0.0/23'

@description('Private endpoint subnet.')
param peSubnetPrefix string = '10.60.2.0/27'

@description('vCPU per replica (Consumption profile allows up to 4; memory must be twice the vCPU).')
param cpu string = '3.0'

@description('Memory per replica (Consumption profile allows up to 8Gi). The default engines (rules + GLiNER2-PII, OpenMed verifier) peaked at about 3.3 GB in one process; 6Gi leaves room for concurrent sessions. Use 8Gi if NVIDIA GLiNER-PII is enabled.')
param memory string = '6Gi'

@description('Minimum replicas. 1 avoids a cold start that reloads the models.')
@minValue(1)
param minReplicas int = 1

@minValue(1)
param maxReplicas int = 2

@description('Detection engines users may select.')
param allowedEngines string = 'rules,gliner2,openmed'

@description('Verifier engines that re-scan every output before the release gate (a model family different from the default detectors). Empty = rules-only verification.')
param verifyEngines string = 'openmed'

@description('Minutes of inactivity before the app clears a session.')
@minValue(1)
@maxValue(60)
param idleTimeoutMinutes int = 15

@description('Session cookie lifetime for built-in authentication (hh:mm:ss).')
param sessionLifetime string = '08:00:00'

@description('Log Analytics interactive retention in days (30-730). Long-term retention for the audit table is set separately; see docs/DEPLOYMENT.md.')
@minValue(30)
@maxValue(730)
param logRetentionDays int = 365

@description('Allow outbound HTTPS to regional Azure Storage. Only needed if image layers fail to pull through the registry private endpoint.')
param allowStorageEgress bool = false

@description('Container registry public network access. Enabled lets CI push images (authentication still required); set Disabled once pushes run from inside the network.')
@allowed(['Enabled', 'Disabled'])
param acrPublicNetworkAccess string = 'Enabled'

param tags object = {
  workload: 'phi-deid'
  dataClassification: 'PHI'
}

var tenantId = subscription().tenantId
var suffix = uniqueString(resourceGroup().id, prefix)
var names = {
  vnet: '${prefix}-vnet'
  nsg: '${prefix}-app-nsg'
  law: '${prefix}-law'
  identity: '${prefix}-id'
  kv: take('${prefix}kv${suffix}', 24)
  acr: take('${prefix}acr${suffix}', 50)
  env: '${prefix}-env'
  app: '${prefix}-app'
}
var placeholderImage = 'mcr.microsoft.com/k8se/quickstart:latest'
var useAcrImage = !empty(image)
var roleIds = {
  acrPull: '7f951dda-4ed3-4680-a7ca-43fe172d538d'
  keyVaultSecretsUser: '4633458b-17de-408a-b874-0445c86b69e6'
}
var ipRules = [for (cidr, i) in allowedIpRanges: {
  name: 'allow-${i}'
  description: 'Clinic egress range'
  ipAddressRange: cidr
  action: 'Allow'
}]

// ---------------------------------------------------------------- network
resource nsg 'Microsoft.Network/networkSecurityGroups@2024-05-01' = {
  name: names.nsg
  location: location
  tags: tags
  properties: {
    securityRules: concat([
      {
        name: 'out-allow-mcr'
        properties: {
          description: 'Platform system containers (Microsoft Artifact Registry)'
          priority: 100
          direction: 'Outbound'
          access: 'Allow'
          protocol: 'Tcp'
          sourceAddressPrefix: 'VirtualNetwork'
          sourcePortRange: '*'
          destinationAddressPrefix: 'MicrosoftContainerRegistry'
          destinationPortRange: '443'
        }
      }
      {
        name: 'out-allow-afd-firstparty'
        properties: {
          description: 'Dependency of MicrosoftContainerRegistry'
          priority: 110
          direction: 'Outbound'
          access: 'Allow'
          protocol: 'Tcp'
          sourceAddressPrefix: 'VirtualNetwork'
          sourcePortRange: '*'
          destinationAddressPrefix: 'AzureFrontDoor.FirstParty'
          destinationPortRange: '443'
        }
      }
      {
        name: 'out-allow-entra'
        properties: {
          description: 'Managed identity tokens and Entra sign-in (built-in authentication)'
          priority: 120
          direction: 'Outbound'
          access: 'Allow'
          protocol: 'Tcp'
          sourceAddressPrefix: 'VirtualNetwork'
          sourcePortRange: '*'
          destinationAddressPrefix: 'AzureActiveDirectory'
          destinationPortRange: '443'
        }
      }
      {
        name: 'out-allow-monitor'
        properties: {
          description: 'Log and metric ingestion'
          priority: 130
          direction: 'Outbound'
          access: 'Allow'
          protocol: 'Tcp'
          sourceAddressPrefix: 'VirtualNetwork'
          sourcePortRange: '*'
          destinationAddressPrefix: 'AzureMonitor'
          destinationPortRange: '443'
        }
      }
    ], allowStorageEgress ? [
      {
        name: 'out-allow-storage-region'
        properties: {
          description: 'Image layer downloads (only if required)'
          priority: 140
          direction: 'Outbound'
          access: 'Allow'
          protocol: 'Tcp'
          sourceAddressPrefix: 'VirtualNetwork'
          sourcePortRange: '*'
          destinationAddressPrefix: 'Storage.${location}'
          destinationPortRange: '443'
        }
      }
    ] : [], [
      {
        name: 'out-deny-internet'
        properties: {
          description: 'No other outbound internet access (models are baked into the image)'
          priority: 4000
          direction: 'Outbound'
          access: 'Deny'
          protocol: '*'
          sourceAddressPrefix: '*'
          sourcePortRange: '*'
          destinationAddressPrefix: 'Internet'
          destinationPortRange: '*'
        }
      }
    ])
  }
}

resource vnet 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: names.vnet
  location: location
  tags: tags
  properties: {
    addressSpace: {
      addressPrefixes: [vnetAddressPrefix]
    }
    subnets: [
      {
        name: 'snet-app'
        properties: {
          addressPrefix: appSubnetPrefix
          networkSecurityGroup: { id: nsg.id }
          delegations: [
            {
              name: 'aca'
              properties: { serviceName: 'Microsoft.App/environments' }
            }
          ]
        }
      }
      {
        name: 'snet-pe'
        properties: {
          addressPrefix: peSubnetPrefix
          privateEndpointNetworkPolicies: 'Enabled'
        }
      }
    ]
  }
}

var appSubnetId = '${vnet.id}/subnets/snet-app'
var peSubnetId = '${vnet.id}/subnets/snet-pe'

// ---------------------------------------------------------------- logging
resource law 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: names.law
  location: location
  tags: tags
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: logRetentionDays
    features: {
      enableLogAccessUsingOnlyResourcePermissions: true
    }
  }
}

// ---------------------------------------------------------------- identity
resource uami 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: names.identity
  location: location
  tags: tags
}

// ---------------------------------------------------------------- key vault
resource kv 'Microsoft.KeyVault/vaults@2024-11-01' = {
  name: names.kv
  location: location
  tags: tags
  properties: {
    tenantId: tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 90
    enablePurgeProtection: true
    // Data-plane access only through the private endpoint; the deployment writes secrets
    // through Azure Resource Manager (trusted service bypass).
    publicNetworkAccess: 'Enabled'
    networkAcls: {
      defaultAction: 'Deny'
      bypass: 'AzureServices'
      ipRules: []
      virtualNetworkRules: []
    }
  }
}

resource secretDeid 'Microsoft.KeyVault/vaults/secrets@2024-11-01' = {
  parent: kv
  name: 'deid-secret'
  properties: {
    value: deidSecret
    contentType: 'HMAC key for surrogates and audit fingerprints'
  }
}

resource secretEntra 'Microsoft.KeyVault/vaults/secrets@2024-11-01' = {
  parent: kv
  name: 'entra-client-secret'
  properties: {
    value: entraClientSecret
    contentType: 'Entra app client secret for Container Apps authentication'
  }
}

resource kvRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(kv.id, uami.id, roleIds.keyVaultSecretsUser)
  scope: kv
  properties: {
    principalId: uami.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleIds.keyVaultSecretsUser)
  }
}

resource kvDiag 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'to-law'
  scope: kv
  properties: {
    workspaceId: law.id
    logs: [
      {
        categoryGroup: 'audit'
        enabled: true
      }
    ]
  }
}

// ---------------------------------------------------------------- container registry
resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: names.acr
  location: location
  tags: tags
  sku: { name: 'Premium' }
  properties: {
    adminUserEnabled: false
    publicNetworkAccess: acrPublicNetworkAccess
    networkRuleBypassOptions: 'AzureServices'
    dataEndpointEnabled: false
  }
}

resource acrRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(acr.id, uami.id, roleIds.acrPull)
  scope: acr
  properties: {
    principalId: uami.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleIds.acrPull)
  }
}

// ---------------------------------------------------------------- private endpoints + DNS
module peKv 'modules/private-endpoint.bicep' = {
  name: 'pe-kv'
  params: {
    location: location
    tags: tags
    name: '${prefix}-pe-kv'
    subnetId: peSubnetId
    targetId: kv.id
    groupId: 'vault'
    dnsZoneName: 'privatelink.vaultcore.azure.net'
    vnetId: vnet.id
  }
}

module peAcr 'modules/private-endpoint.bicep' = {
  name: 'pe-acr'
  params: {
    location: location
    tags: tags
    name: '${prefix}-pe-acr'
    subnetId: peSubnetId
    targetId: acr.id
    groupId: 'registry'
    dnsZoneName: 'privatelink.azurecr.io'
    vnetId: vnet.id
  }
}

// ---------------------------------------------------------------- container apps
resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: names.env
  location: location
  tags: tags
  properties: {
    workloadProfiles: [
      {
        name: 'Consumption'
        workloadProfileType: 'Consumption'
      }
    ]
    vnetConfiguration: {
      infrastructureSubnetId: appSubnetId
      internal: !externalIngress
    }
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: law.properties.customerId
        sharedKey: law.listKeys().primarySharedKey
      }
    }
    zoneRedundant: false
  }
}

resource app 'Microsoft.App/containerApps@2024-03-01' = {
  name: names.app
  location: location
  tags: tags
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${uami.id}': {}
    }
  }
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true // relative to the environment; an internal environment keeps it inside the VNet
        targetPort: useAcrImage ? 8501 : 80 // the placeholder image listens on port 80
        transport: 'auto'
        allowInsecure: false
        stickySessions: {
          affinity: 'sticky' // Streamlit session state lives on one replica
        }
        ipSecurityRestrictions: ipRules
      }
      registries: useAcrImage ? [
        {
          server: acr.properties.loginServer
          identity: uami.id
        }
      ] : []
      secrets: [
        {
          name: 'deid-secret'
          keyVaultUrl: secretDeid.properties.secretUri
          identity: uami.id
        }
        {
          name: 'microsoft-provider-authentication-secret'
          keyVaultUrl: secretEntra.properties.secretUri
          identity: uami.id
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'deid'
          image: useAcrImage ? image : placeholderImage
          resources: {
            cpu: json(cpu)
            memory: memory
          }
          env: [
            { name: 'DEID_ENV', value: 'production' }
            { name: 'DEID_SECRET', secretRef: 'deid-secret' }
            { name: 'DEID_ALLOWED_ENGINES', value: allowedEngines }
            { name: 'DEID_VERIFY_ENGINES', value: verifyEngines }
            { name: 'DEID_IDLE_TIMEOUT_MIN', value: string(idleTimeoutMinutes) }
            { name: 'DEID_AUDIT_FINGERPRINTS', value: 'false' }
            { name: 'DEID_ALLOW_RAW_VIEW', value: 'false' }
            { name: 'AZURE_CLIENT_ID', value: uami.properties.clientId }
          ]
          probes: useAcrImage ? [
            {
              type: 'Startup'
              httpGet: { path: '/_stcore/health', port: 8501 }
              initialDelaySeconds: 10
              periodSeconds: 30
              failureThreshold: 10 // allowed range 1-10; up to 5 minutes for first model load
            }
            {
              type: 'Liveness'
              httpGet: { path: '/_stcore/health', port: 8501 }
              periodSeconds: 30
              failureThreshold: 3
            }
            {
              type: 'Readiness'
              httpGet: { path: '/_stcore/health', port: 8501 }
              periodSeconds: 15
              failureThreshold: 3
            }
          ] : []
        }
      ]
      scale: {
        minReplicas: minReplicas
        maxReplicas: maxReplicas
      }
    }
  }
  dependsOn: [
    kvRole
    acrRole
    peKv
    peAcr
  ]
}

resource auth 'Microsoft.App/containerApps/authConfigs@2024-03-01' = {
  parent: app
  name: 'current'
  properties: {
    platform: { enabled: true }
    globalValidation: {
      unauthenticatedClientAction: 'RedirectToLoginPage'
      redirectToProvider: 'azureactivedirectory'
    }
    httpSettings: { requireHttps: true }
    identityProviders: {
      azureActiveDirectory: {
        enabled: true
        registration: {
          clientId: entraClientId
          clientSecretSettingName: 'microsoft-provider-authentication-secret'
          openIdIssuer: '${environment().authentication.loginEndpoint}${tenantId}/v2.0'
        }
        validation: {
          allowedAudiences: [
            'api://${entraClientId}'
            entraClientId
          ]
        }
      }
    }
    login: {
      cookieExpiration: {
        convention: 'FixedTime'
        timeToExpiration: sessionLifetime
      }
      tokenStore: { enabled: false }
    }
  }
}

output appUrl string = 'https://${app.properties.configuration.ingress.fqdn}'
output redirectUri string = 'https://${app.properties.configuration.ingress.fqdn}/.auth/login/aad/callback'
output acrLoginServer string = acr.properties.loginServer
output keyVaultName string = kv.name
output logAnalyticsWorkspaceId string = law.id
output environmentDefaultDomain string = env.properties.defaultDomain
output environmentStaticIp string = env.properties.staticIp
