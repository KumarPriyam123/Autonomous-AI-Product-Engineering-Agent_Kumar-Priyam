# Deploying CredResolve to Azure

One script creates everything and ships the app. Infrastructure is Bicep (`deploy/azure/main.bicep`); later code
changes ship by themselves: every merge to `main` builds a new image and rolls the app to it
(`.github/workflows/publish-and-deploy.yml`).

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

## Automatic deploys on every merge (one-time setup, no terminal)

`.github/workflows/publish-and-deploy.yml` runs on every push to `main`. It builds the image, pushes it to
`ghcr.io/<owner>/credresolve` and then points the existing container app at the new tag. It only swaps the image, so
the app's secrets (`GEMINI_API_KEY`, `NVIDIA_API_KEY`, ...), env vars, database and URL stay as `deploy.sh` set them.
It signs in to Azure with OpenID Connect through a managed identity, so no Azure password is stored in GitHub, and it
works on Azure for Students (no Entra app registration or `az acr build` needed). Until the three secrets below exist,
the deploy job prints a notice and passes.

**1. Create the identity (Azure portal)**
1. Search **Managed Identities** → **Create**. Resource group `credresolve-rg`, region `East Asia`, name
   `credresolve-deploy` → **Review + create** → **Create** → **Go to resource**.
2. On its **Overview**, copy **Client ID**, **Subscription ID** (or from the subscription page) and note them.

**2. Let GitHub sign in as it**
1. In the identity: **Settings → Federated credentials → Add credential**.
2. Scenario **GitHub Actions deploying Azure resources**. Organization `KumarPriyam123`, Repository
   `Autonomous-AI-Product-Engineering-Agent_Kumar-Priyam`, Entity **Environment**, Environment `production`,
   name `github-production` → **Add**.

**3. Let it update the app**
1. Open resource group `credresolve-rg` → **Access control (IAM) → Add → Add role assignment**.
2. Role tab: **Privileged administrator roles** → **Contributor** → Next. Members tab: **Managed identity** →
   **Select members** → Managed identity `credresolve-deploy` → **Select** → **Review + assign** (twice).

**4. Tenant ID**: search **Microsoft Entra ID** → Overview → copy **Tenant ID**.

**5. GitHub secrets**: repo **Settings → Secrets and variables → Actions → New repository secret**, three times:
`AZURE_CLIENT_ID` (step 1), `AZURE_TENANT_ID` (step 4), `AZURE_SUBSCRIPTION_ID` (step 1).
If your resource group or app is not `credresolve-rg` / `credresolve-app`, add **Variables**
`AZURE_RESOURCE_GROUP` / `AZURE_CONTAINERAPP_NAME`.

**6. Try it**: repo **Actions → Publish and deploy → Run workflow** (branch `main`). The run summary prints the live
URL. From then on every merged PR deploys itself; you can add a required reviewer to the `production` environment
(*Settings → Environments*) if you want to approve each deploy.

If the GitHub package `credresolve` is private, Azure cannot pull it: GitHub profile → *Packages* → `credresolve` →
*Package settings* → *Change visibility* → Public. A failed rollout leaves the previous revision serving; the
container app's **Log stream** and **Revisions and replicas** pages show why.

## Operating it

| Task | Command |
| --- | --- |
| Live logs | `az containerapp logs show -g credresolve-rg -n credresolve-app --follow` |
| Rotate the Gemini key | `az keyvault secret set --vault-name <vault> -n gemini-api-key --value '...'` then `az containerapp revision restart -g credresolve-rg -n credresolve-app --revision $(az containerapp revision list -g credresolve-rg -n credresolve-app --query "[0].name" -o tsv)` |
| Change models | re-run `deploy.sh` with `LLM_MODEL_AGENT=...` etc. |
| Change agent rules | edit `backend/app/agent/policy.yaml` and merge to `main`; the deploy workflow ships it |
| Connect to the database | allow your IP: `az postgres flexible-server firewall-rule create -g credresolve-rg -n <server> -r me --start-ip-address <ip> --end-ip-address <ip>`, then `psql "host=<server>.postgres.database.azure.com dbname=credresolve user=credresolve sslmode=require"` |
| Tear everything down | `az group delete -n credresolve-rg --yes` then `az keyvault purge -n <vault>` (soft-deleted for 7 days otherwise) |

## Troubleshooting

- **Azure for Students / free-credit subscriptions**: these block ACR Tasks (`az acr build` fails with
  `TasksOperationsNotAllowed`). The script then runs the image that `.github/workflows/publish-and-deploy.yml` pushes to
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
