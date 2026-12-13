# Deploying CredResolve to Azure

One script creates everything and ships the app. Infrastructure is Bicep (`deploy/azure/main.bicep`); later code
changes ship from GitHub Actions (`.github/workflows/deploy.yml`).

```
                ┌──────────────── resource group: credresolve-rg ────────────────┐
  browser ──►   │  Container App (1 replica, HTTPS ingress, port 8000)             │
                │     ├─ image from Azure Container Registry (pulled with a managed identity)
                │     ├─ secrets from Key Vault (Key Vault references, same identity)
                │     └─ logs to Log Analytics                                     │
                │  Azure Database for PostgreSQL Flexible Server 16 (B1ms, TLS)    │
                └──────────────────────────────────────────────────────────────────┘
                     │                                   ▲
                Gemini API                     GitHub webhook (pull_request)
```

| Resource | Why | Rough monthly cost* |
| --- | --- | --- |
| Container Apps (consumption, 1 vCPU / 2 GiB, always 1 replica) | API, agent runs, follow-up scheduler and the built web app in one container | ~$35-70 (idle time is billed at a lower rate) |
| PostgreSQL Flexible Server, Burstable B1ms, 32 GB | Cases, trace, audit chain, eval results | ~$15-20 |
| Container Registry, Basic | Image storage; `az acr build` builds in the cloud, no local Docker | ~$5 |
| Key Vault, Log Analytics, managed identity | Secrets, logs, keyless access | < $3 |

\* Pay-as-you-go list prices, December 2026; check the [Azure pricing calculator](https://azure.microsoft.com/pricing/calculator/)
for your region. Gemini usage is billed by Google separately. To save money between reviews, set the container to
0.5 vCPU / 1 GiB (`cpu` / `memory` parameters) or stop it: `az containerapp update -g credresolve-rg -n credresolve-app --min-replicas 0`.

## What you need

- An Azure subscription where you can create resource groups (Owner or Contributor + User Access Administrator,
  because the template assigns roles to the app's identity).
- The Gemini API key.
- Either **Azure Cloud Shell** (bash, Azure CLI already signed in; easiest from Windows) or a machine with the Azure
  CLI 2.60+ and bash (macOS, Linux, WSL or Git Bash).

## Deploy (about 15 minutes the first time)

```bash
# Cloud Shell: https://shell.azure.com (choose Bash)
git clone https://github.com/KumarPriyam123/Autonomous-AI-Product-Engineering-Agent_Kumar-Priyam.git credresolve
cd credresolve
az login                                  # skip in Cloud Shell
export GEMINI_API_KEY='...'               # or leave unset and paste it when asked (hidden input)
./deploy/azure/deploy.sh
```

The script:

1. registers the resource providers it needs (Container Apps, Postgres, Key Vault, registry, logs);
2. creates the resource group (`AZ_RESOURCE_GROUP`, default `credresolve-rg`) in `AZ_LOCATION` (default `centralindia`);
3. deploys the infrastructure (registry, Key Vault with the secrets, Postgres + database + firewall rule,
   Container Apps environment, managed identity and its two role assignments);
4. builds the image in the registry (`az acr build`, tagged with the git commit);
5. deploys the container app pointing at that image, with one replica and health probes on `/api/health`;
6. waits until the app answers and prints its URL.

It generates the Postgres password, the JWT secret and the GitHub webhook secret on the first run and saves them in
`deploy/azure/.secrets.env` (git-ignored, mode 600) so re-runs keep them. Re-running the script is how you change
settings; it is idempotent.

Options (environment variables): `AZ_SUBSCRIPTION`, `AZ_RESOURCE_GROUP`, `AZ_LOCATION`, `AZ_PREFIX` (3-12 chars),
`IMAGE_TAG`, `NVIDIA_API_KEY` (NVIDIA NIM fallback models; without it the app uses Gemini only), `GITHUB_TOKEN`
(lets the agent open real PRs on `sandbox/collectx`; without it fixes are saved as patches). The script asks for both
keys with hidden input when they are not set (Enter skips) and does not save them, so give them on every run, `LLM_MODEL_AGENT` / `LLM_MODEL_STRONG` / `LLM_MODEL_CHEAP`.

On first start the app creates its tables, seeds the demo personas (password `demo1234`), the knowledge base and
CR-1004, and imports the committed eval results so the Evaluations screen is not empty.

## After the deploy

1. Open the printed URL, sign in as **Platform Admin**, go to **Evaluations** and start a **Live run** (or run
   `python -m evals run --mode live --report` locally against the same key). The first live run is also the
   first real Gemini run of the five scenarios.
2. Optional, merged-PR tracking: in the GitHub repo, *Settings → Webhooks → Add webhook*. Payload URL
   `https://<app>/api/webhooks/github`, content type `application/json`, secret = `GITHUB_WEBHOOK_SECRET` from
   `deploy/azure/.secrets.env`, events: *Pull requests*. Without it, engineers use "Mark merged" in the app.

## Continuous deployment from GitHub (optional)

`deploy.yml` runs after CI succeeds on `main` (or by hand) and only ships a new image; it skips itself until the
variables below exist. It signs in with OpenID Connect, so no Azure password is stored in GitHub.

```bash
RG=credresolve-rg
REPO=KumarPriyam123/Autonomous-AI-Product-Engineering-Agent_Kumar-Priyam
SUB=$(az account show --query id -o tsv)
APP_ID=$(az ad app create --display-name credresolve-deploy --query appId -o tsv)
az ad sp create --id "$APP_ID" -o none
az role assignment create --assignee "$APP_ID" --role Contributor \
  --scope "/subscriptions/$SUB/resourceGroups/$RG" -o none
az ad app federated-credential create --id "$APP_ID" --parameters "{
  \"name\": \"github-production\", \"issuer\": \"https://token.actions.githubusercontent.com\",
  \"subject\": \"repo:$REPO:environment:production\", \"audiences\": [\"api://AzureADTokenExchange\"]}"
echo "AZURE_CLIENT_ID=$APP_ID  AZURE_TENANT_ID=$(az account show --query tenantId -o tsv)  AZURE_SUBSCRIPTION_ID=$SUB"
az acr list -g $RG --query "[0].name" -o tsv     # -> AZURE_ACR_NAME
```

In GitHub, *Settings → Secrets and variables → Actions*: secrets `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`,
`AZURE_SUBSCRIPTION_ID`; variables `AZURE_RESOURCE_GROUP` (`credresolve-rg`), `AZURE_ACR_NAME`,
`AZURE_CONTAINERAPP_NAME` (`credresolve-app`). The job uses the `production` environment, where you can add a
required reviewer.

## Operating it

| Task | Command |
| --- | --- |
| Live logs | `az containerapp logs show -g credresolve-rg -n credresolve-app --follow` |
| Rotate the Gemini key | `az keyvault secret set --vault-name <vault> -n gemini-api-key --value '...'` then `az containerapp revision restart -g credresolve-rg -n credresolve-app --revision $(az containerapp revision list -g credresolve-rg -n credresolve-app --query "[0].name" -o tsv)` |
| Change models | re-run `deploy.sh` with `LLM_MODEL_AGENT=...` etc. |
| Change agent rules | edit `backend/app/agent/policy.yaml`, push; CI + deploy ship it (or re-run `deploy.sh`) |
| Connect to the database | allow your IP: `az postgres flexible-server firewall-rule create -g credresolve-rg -n <server> -r me --start-ip-address <ip> --end-ip-address <ip>`, then `psql "host=<server>.postgres.database.azure.com dbname=credresolve user=credresolve sslmode=require"` |
| Tear everything down | `az group delete -n credresolve-rg --yes` then `az keyvault purge -n <vault>` (soft-deleted for 7 days otherwise) |

## Troubleshooting

- **Azure for Students / free-credit subscriptions**: these block ACR Tasks (`az acr build` fails with
  `TasksOperationsNotAllowed`). The script then runs the image that `.github/workflows/publish-image.yml` pushes to
  `ghcr.io/<owner>/credresolve` on every push to `main` (it waits up to 15 minutes for the current commit's image).
  The package must be public: GitHub profile > *Packages* > `credresolve` > *Package settings* > *Change visibility*.
  The script also reads the subscription's allowed-regions policy and picks an allowed region by itself.
- **`ExpressKeyVaultSecretsNotSupported`**: the app's secrets are plain Container Apps secrets by default (Key Vault
  still holds a copy), because express environments refuse Key Vault references. On a regular environment you can
  pass `keyVaultReferences=true` to the template. To rotate the Gemini key in the default mode:
  `az containerapp secret set -g credresolve-rg -n credresolve-app --secrets gemini-api-key='...'`, then restart the revision.
- **`LocationIsOfferRestricted` / Postgres not available in the region** (common on Azure for Students): re-run with
  `AZ_LOCATION=southindia` or `eastus`. Delete the half-created group first if the vault or server name is taken.
- **`AuthorizationFailed` on role assignments**: your account needs Owner (or User Access Administrator) on the
  subscription or resource group.
- **App starts then restarts**: `az containerapp logs show ... --type system` shows probe failures; the usual cause is
  a wrong database URL or the Postgres firewall rule missing.
- **Gemini 429s**: the free tier rate-limits; the agent retries with backoff and escalates if it keeps failing. Use a
  paid key for live evals of all 25 scenarios.

## Why this shape

Container Apps gives HTTPS, revisions and managed identity without running a VM or a Kubernetes cluster; Postgres
Flexible Server gives managed backups; Key Vault keeps secrets out of the app definition and out of git. The app
runs as **one replica** on purpose: live updates (SSE), the agent run queue and the follow-up scheduler are
in-process (see [LIMITATIONS.md](LIMITATIONS.md) for what scaling out would need). Tables are created on start-up
(`create_all`), which is right for a fresh database; schema migrations (Alembic) are listed as the first thing to add
before changing the schema of a database that holds real data.
