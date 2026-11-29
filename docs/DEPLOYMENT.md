# Deployment runbook: Azure Container Apps

This runbook deploys the service into the clinic's own Azure subscription. Commands use Azure CLI with Bash. Every step was written against current Microsoft documentation, but the template has only been compiled and linted (`bicep build`, `bicep lint`), not deployed. Complete the pilot validation gates in Phase 4 before any real PHI is entered.

## Prerequisites

| Item | Who | Notes |
|---|---|---|
| Azure subscription owned by the clinic | Clinic IT | The Microsoft BAA applies through the Product Terms; confirm the services used are in HIPAA audit scope (Azure Compliance Offerings appendix) |
| Owner, or Contributor plus User Access Administrator, on the resource group | Deployer | The template creates role assignments |
| Entra role: Application Administrator (or Cloud Application Administrator) | Entra admin | Creates the app registration and assigns roles |
| Entra ID P1 or higher | Clinic | Needed to assign groups (rather than individual users) to the app, and for Conditional Access |
| Azure CLI 2.60+, Bicep, Docker | Deployer | |

## Phase 1: Entra app registration (once)

```bash
APP_NAME="PHI De-identification"
APP_ID=$(az ad app create --display-name "$APP_NAME" --sign-in-audience AzureADMyOrg \
  --app-roles @infra/entra-app-roles.json --enable-id-token-issuance true --query appId -o tsv)
az ad app update --id "$APP_ID" --identifier-uris "api://$APP_ID"
az ad sp create --id "$APP_ID"
SP_ID=$(az ad sp show --id "$APP_ID" --query id -o tsv)

# Only assigned users or groups can sign in at all.
az ad sp update --id "$SP_ID" --set appRoleAssignmentRequired=true

# Client secret used by Container Apps authentication. It goes straight into Key Vault via the template.
ENTRA_SECRET=$(az ad app credential reset --id "$APP_ID" --display-name easyauth --years 1 --query password -o tsv)

# Surrogate / fingerprint key. Store a copy in the clinic's password manager: losing it means
# surrogates can no longer be reproduced consistently.
DEID_SECRET=$(openssl rand -hex 32)
```

Assign roles to security groups (role ids are in `infra/entra-app-roles.json`):

```bash
USERS_GROUP_ID=<object id of the de-identification users group>
ADMINS_GROUP_ID=<object id of the privacy/IT admins group>
for pair in "$USERS_GROUP_ID:0d3c6b6e-6a51-4d7a-9a0e-5b1f2b7c8d01" "$ADMINS_GROUP_ID:0d3c6b6e-6a51-4d7a-9a0e-5b1f2b7c8d02"; do
  az rest --method POST --uri "https://graph.microsoft.com/v1.0/servicePrincipals/$SP_ID/appRoleAssignedTo" \
    --body "{\"principalId\":\"${pair%%:*}\",\"resourceId\":\"$SP_ID\",\"appRoleId\":\"${pair##*:}\"}"
done
```

Create a Conditional Access policy that requires MFA (and, if available, a compliant device) for this app.

## Phase 2: Infrastructure

```bash
RG=rg-phi-deid
LOCATION=eastus2
PREFIX=clinicdeid
az group create -n "$RG" -l "$LOCATION" --tags workload=phi-deid dataClassification=PHI

az deployment group create -g "$RG" -f infra/main.bicep -n infra-1 \
  -p prefix="$PREFIX" entraClientId="$APP_ID" entraClientSecret="$ENTRA_SECRET" deidSecret="$DEID_SECRET" \
     externalIngress=true allowedIpRanges='["<clinic egress IP>/32"]'

OUT=$(az deployment group show -g "$RG" -n infra-1 --query properties.outputs -o json)
ACR=$(echo "$OUT" | jq -r .acrLoginServer.value)
REDIRECT=$(echo "$OUT" | jq -r .redirectUri.value)
az ad app update --id "$APP_ID" --web-redirect-uris "$REDIRECT"
```

The first deployment runs a Microsoft placeholder image so the environment, identity and secrets can be verified before the real image exists.

For internal-only ingress (`externalIngress=false`), users reach the app over the clinic's VPN or ExpressRoute; create a private DNS zone for the environment's default domain pointing at its static IP (both are template outputs).

## Phase 3: Image

```bash
az acr login -n "${ACR%%.*}"
docker build -t "$ACR/phi-deid:1.0.0" .
docker push "$ACR/phi-deid:1.0.0"
DIGEST=$(az acr repository show -n "${ACR%%.*}" --image phi-deid:1.0.0 --query digest -o tsv)

az deployment group create -g "$RG" -f infra/main.bicep -n app-1 \
  -p prefix="$PREFIX" entraClientId="$APP_ID" entraClientSecret="$ENTRA_SECRET" deidSecret="$DEID_SECRET" \
     externalIngress=true allowedIpRanges='["<clinic egress IP>/32"]' image="$ACR/phi-deid@$DIGEST"
```

Deploy by digest, not tag, so the running revision is exactly the image that was reviewed.

Long-term audit retention (example: 6 years total; interactive retention is the template's `logRetentionDays`):

```bash
LAW=$(az monitor log-analytics workspace list -g "$RG" --query "[0].name" -o tsv)
az monitor log-analytics workspace table update -g "$RG" --workspace-name "$LAW" \
  --name ContainerAppConsoleLogs_CL --total-retention-time 2190
```

## Phase 4: Pilot validation gates (no real PHI until all pass)

| # | Check | Pass condition |
|---|---|---|
| 1 | Unassigned user signs in | Entra blocks sign-in (assignment required) |
| 2 | Assigned user without a role claim | App shows "Access denied"; `access_denied` event logged |
| 3 | Forged `X-MS-CLIENT-PRINCIPAL` header sent by a client | Ignored; platform overwrites or strips it |
| 4 | Streamlit loads through sign-in | Page renders and WebSocket stays connected (Easy Auth in front of WebSockets) |
| 5 | Plain HTTP request | Redirected or refused; no content over HTTP |
| 6 | Request from an IP outside `allowedIpRanges` | 403 from ingress |
| 7 | Container cannot reach the internet | `python -c "import urllib.request; urllib.request.urlopen('https://huggingface.co', timeout=5)"` in the console fails |
| 8 | Remove `DEID_SECRET` from a test revision | App refuses to start; `config_error` event logged |
| 8b | Key Vault references resolve with the vault's public access denied | Revision starts and reads both secrets through the private endpoint |
| 9 | Leave the page open, untouched, for 16 minutes | Page switches to the expiry message on its own (no interaction); `idle_timeout` event logged |
| 10 | Audit query below | Every action appears with user id; no note text in any event |
| 11 | Validation on the clinic's annotated notes | Strict recall per entity type meets the threshold set by the privacy officer; report filed |
| 12 | Synthetic note with "her daughter alicia" | Gate shows REVIEW; download stays disabled until the acknowledgment box is ticked; the `download` event records `text_review` |
| 13 | Batch of synthetic notes, some with a planted near miss | Zip separates `passed_checks/` and `needs_review/`; the `batch` event counts both (`passed_gate`, `needs_review`) |
| 14 | `python -c "import os; print(os.listdir('/opt/models'))"` in the console | `gliner2`, `openmed` and `MANIFEST.json` present; `/opt/models/openmed/.openmed-integrity.json` present (the app refuses to load OpenMed without it); `OPENMED_OFFLINE=1` set |

## Audit queries (Log Analytics)

Column names follow the Container Apps console log table; confirm them in your workspace.

```kusto
// All de-identification activity, newest first
ContainerAppConsoleLogs_CL
| where Log_s has "deid_audit"
| extend e = parse_json(Log_s)
| project TimeGenerated, event = tostring(e.event), user = tostring(e.user_name), outcome = tostring(e.outcome),
          documents = toint(e.documents), residual = toint(e.residual_findings), mode = tostring(e.mode)
| order by TimeGenerated desc

// Release gate outcomes by user per day; REVIEW downloads deserve a sample check
ContainerAppConsoleLogs_CL
| where Log_s has "deid_audit"
| extend e = parse_json(Log_s)
| where tostring(e.event) in ("deidentify", "download")
| summarize runs = countif(tostring(e.event) == "deidentify"),
            review = countif(tostring(e.gate) == "REVIEW"),
            review_downloads = countif(tostring(e.reason) == "text_review")
    by user = tostring(e.user_name), day = bin(TimeGenerated, 1d)

// Denied access and raw-value views (review weekly)
ContainerAppConsoleLogs_CL
| where Log_s has "deid_audit"
| extend e = parse_json(Log_s)
| where tostring(e.event) in ("access_denied", "raw_view", "config_error", "processing_error")
| project TimeGenerated, event = tostring(e.event), user = tostring(e.user_name), reason = tostring(e.reason)

// Volume and residual findings by user per day
ContainerAppConsoleLogs_CL
| where Log_s has "deid_audit"
| extend e = parse_json(Log_s)
| where tostring(e.event) in ("deidentify", "batch")
| summarize documents = sum(toint(e.documents)), residual = sum(toint(e.residual_findings))
    by user = tostring(e.user_name), day = bin(TimeGenerated, 1d)
```

## Rotation

| Secret | How | Effect |
|---|---|---|
| Entra client secret | 1. Add a new credential without removing the old one: `az ad app credential reset --id "$APP_ID" --append --display-name easyauth-2027 --years 1`. 2. Store it: `az keyvault secret set --vault-name <kv> --name entra-client-secret --value <new>`. 3. After 30 minutes, restart: `az containerapp revision restart -g "$RG" -n <app> --revision <active revision>`. 4. Confirm sign-in works, then delete the old credential: `az ad app credential delete --id "$APP_ID" --key-id <old key id>` | No sign-in outage. The authentication secret is not an environment variable, so the explicit restart is what guarantees it is reloaded |
| `deid-secret` | Only if compromised. New value in Key Vault | All surrogates and fingerprints change; record the date, because earlier output cannot be linked to later output |

Key Vault is reachable only through its private endpoint and Azure Resource Manager. Run data-plane commands such as `az keyvault secret set` from a machine inside the virtual network, or redeploy the template with the new value.
