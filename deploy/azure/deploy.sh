#!/usr/bin/env bash
# Deploy CredResolve to Azure Container Apps.
#
#   export GEMINI_API_KEY=...            # required (asked for if missing)
#   ./deploy/azure/deploy.sh             # from the repo root, after `az login`
#
# Optional environment variables:
#   AZ_SUBSCRIPTION   subscription id or name (default: the CLI's current one)
#   AZ_RESOURCE_GROUP resource group           (default: credresolve-rg)
#   AZ_LOCATION       region                   (default: centralindia, or the first allowed region when the
#                                               subscription restricts regions, as Azure for Students does)
#   AZ_PREFIX         name prefix, 3-12 chars  (default: credresolve)
#   IMAGE_TAG         image tag                (default: git short SHA)
#   GHCR_IMAGE        public image to run when `az acr build` is blocked
#                     (default: ghcr.io/<repo owner>/credresolve, published by .github/workflows/publish-image.yml)
#   NVIDIA_API_KEY    NVIDIA NIM key for the "nim:" fallback models (optional; asked for if missing, Enter skips)
#   GITHUB_TOKEN      lets the agent open real PRs on sandbox/collectx (optional; asked for if missing, Enter skips)
#                     Optional keys are not saved anywhere: give them on every run, or the app runs without them.
#   POSTGRES_PASSWORD / JWT_SECRET / GITHUB_WEBHOOK_SECRET
#                     reuse existing values; otherwise new random ones are generated and saved to
#                     deploy/azure/.secrets.env (git-ignored) so a re-run keeps them stable.
#
# Re-running is safe: Bicep is idempotent and only the image tag and changed settings roll out.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(cd "$here/../.." && pwd)"
secrets_file="$here/.secrets.env"

say() { printf '\n\033[1;35m▸ %s\033[0m\n' "$*"; }
die() { printf '\033[1;31m✗ %s\033[0m\n' "$*" >&2; exit 1; }

say "Checking the Azure CLI and your sign-in"
command -v az >/dev/null || die "Azure CLI not found. Install it: https://learn.microsoft.com/cli/azure/install-azure-cli"
az account show >/dev/null 2>&1 || die "Not signed in. Run: az login"
if [[ -n "${AZ_SUBSCRIPTION:-}" ]]; then az account set --subscription "$AZ_SUBSCRIPTION"; fi
printf '  Subscription: %s\n' "$(az account show --query name -o tsv)"

RG="${AZ_RESOURCE_GROUP:-credresolve-rg}"
LOCATION="${AZ_LOCATION:-}"
PREFIX="${AZ_PREFIX:-credresolve}"
TAG="${IMAGE_TAG:-$(git -C "$root" rev-parse --short HEAD 2>/dev/null || date +%Y%m%d%H%M%S)}"

# ---------------------------------------------------------------- region
# Azure for Students (and some other offers) only allow a handful of regions, set by a policy assignment.
say "Choosing a region"
allowed="$(az policy assignment list --disable-scope-strict-match \
  --query "[].parameters.listOfAllowedLocations.value[]" -o tsv 2>/dev/null | tr -d '\r' | sort -u || true)"
existing_rg_location="$(az group show -n "$RG" --query location -o tsv 2>/dev/null || true)"
is_allowed() { [[ -z "$allowed" ]] || grep -qx "$1" <<<"$allowed"; }
if [[ -n "$existing_rg_location" && -z "$LOCATION" ]]; then
  LOCATION="$existing_rg_location"            # keep an earlier run's group where it is
elif [[ -z "$LOCATION" ]]; then
  # eastasia (Hong Kong) comes last: the Gemini API refuses calls from there ("User location is not supported").
  for candidate in centralindia southindia westindia koreacentral japaneast southeastasia uaenorth eastus2 eastus eastasia; do
    if is_allowed "$candidate"; then LOCATION="$candidate"; break; fi
  done
  [[ -n "$LOCATION" ]] || LOCATION="$(head -n1 <<<"$allowed")"
fi
if [[ -n "$allowed" ]]; then
  printf '  Regions your subscription allows: %s\n' "$(tr '\n' ' ' <<<"$allowed")"
  is_allowed "$LOCATION" || die "Region $LOCATION is not allowed on this subscription. Re-run with AZ_LOCATION set to one of the regions above."
fi
printf '  Using region: %s\n' "$LOCATION"

# ---------------------------------------------------------------- secrets
[[ -f "$secrets_file" ]] && source "$secrets_file"
if [[ -z "${GEMINI_API_KEY:-}" ]]; then
  printf '\n  Paste your Gemini API key and press Enter. Nothing will appear while you paste: that is normal.\n'
  read -rsp "  Gemini API key (input hidden): " GEMINI_API_KEY; echo
  printf '  Key received (%s characters).\n' "${#GEMINI_API_KEY}"
fi
[[ -n "${GEMINI_API_KEY:-}" ]] || die "GEMINI_API_KEY is required."
ask_optional() {   # $1 variable name, $2 label
  local value="${!1:-}"
  if [[ -z "$value" ]]; then
    printf '\n  Optional: paste your %s and press Enter, or just press Enter to skip.\n' "$2"
    read -rsp "  $2 (input hidden): " value; echo
    printf -v "$1" '%s' "$value"
  fi
  if [[ -n "$value" ]]; then printf '  %s received (%s characters).\n' "$2" "${#value}"; else printf '  Skipped %s.\n' "$2"; fi
}
ask_optional NVIDIA_API_KEY "NVIDIA API key"
ask_optional GITHUB_TOKEN "GitHub token (lets the agent open real PRs)"
# `tr` is killed by SIGPIPE once `head` has enough; with pipefail that used to end the script silently here.
rand() { (set +o pipefail; LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom 2>/dev/null | head -c "$1"); }
POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-Pg$(rand 30)}"   # letters+digits only: safe inside a URL
JWT_SECRET="${JWT_SECRET:-$(rand 48)}"
GITHUB_WEBHOOK_SECRET="${GITHUB_WEBHOOK_SECRET:-$(rand 40)}"
umask 077
cat > "$secrets_file" <<SECRETS
# Generated by deploy.sh. Never commit this file.
POSTGRES_PASSWORD=$POSTGRES_PASSWORD
JWT_SECRET=$JWT_SECRET
GITHUB_WEBHOOK_SECRET=$GITHUB_WEBHOOK_SECRET
SECRETS

params=(
  prefix="$PREFIX" location="$LOCATION"
  geminiApiKey="$GEMINI_API_KEY" postgresPassword="$POSTGRES_PASSWORD" jwtSecret="$JWT_SECRET"
  githubWebhookSecret="$GITHUB_WEBHOOK_SECRET" githubToken="${GITHUB_TOKEN:-}"
  nvidiaApiKey="${NVIDIA_API_KEY:-}"
)
[[ -n "${LLM_MODEL_AGENT:-}" ]] && params+=(modelAgent="$LLM_MODEL_AGENT")
[[ -n "${LLM_MODEL_STRONG:-}" ]] && params+=(modelStrong="$LLM_MODEL_STRONG")
[[ -n "${LLM_MODEL_CHEAP:-}" ]] && params+=(modelCheap="$LLM_MODEL_CHEAP")

# ---------------------------------------------------------------- 1. infrastructure
say "Registering resource providers (first run only takes a minute)"
for ns in Microsoft.App Microsoft.OperationalInsights Microsoft.ContainerRegistry Microsoft.DBforPostgreSQL Microsoft.KeyVault Microsoft.ManagedIdentity; do
  printf '  %s\n' "$ns"
  az provider register --namespace "$ns" --wait >/dev/null
done

say "Resource group $RG in $LOCATION"
[[ -n "$existing_rg_location" ]] || az group create -n "$RG" -l "$LOCATION" -o none

say "Infrastructure: registry, Key Vault, PostgreSQL, Container Apps environment (5-10 min on first run)"
az deployment group create -g "$RG" -n credresolve-infra -f "$here/main.bicep" \
  -p "${params[@]}" deployApp=false imageTag="$TAG" -o none
ACR=$(az deployment group show -g "$RG" -n credresolve-infra --query properties.outputs.acrName.value -o tsv)

# ---------------------------------------------------------------- 2. image
image_params=()
say "Building the image in Azure Container Registry ($ACR, tag $TAG). No local Docker needed."
if ! az acr build -r "$ACR" -t "credresolve:$TAG" -t "credresolve:latest" "$root" -o none; then
  # Free-credit subscriptions (Azure for Students, free trial) get TasksOperationsNotAllowed here.
  # Fall back to the public image GitHub Actions publishes on every push to main.
  owner="$(git -C "$root" remote get-url origin 2>/dev/null | sed -E 's#.*github\.com[:/]([^/]+)/.*#\1#' | tr '[:upper:]' '[:lower:]')"
  GHCR="${GHCR_IMAGE:-ghcr.io/${owner:-kumarpriyam123}/credresolve}"
  repo_path="${GHCR#ghcr.io/}"
  say "Azure would not build the image here (normal on Azure for Students). Using the GitHub-built image $GHCR instead."
  ghcr_has() {
    local token
    token="$(curl -fsS "https://ghcr.io/token?scope=repository:${repo_path}:pull" 2>/dev/null | sed -E 's/.*"token":"([^"]+)".*/\1/')" || return 1
    [[ -n "$token" ]] && curl -fsS -o /dev/null -H "Authorization: Bearer $token" \
      -H 'Accept: application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.docker.distribution.manifest.v2+json, application/vnd.oci.image.manifest.v1+json' \
      "https://ghcr.io/v2/${repo_path}/manifests/$1"
  }
  chosen=""
  for i in $(seq 1 30); do
    if ghcr_has "$TAG"; then chosen="$TAG"; break; fi
    [[ $i == 1 ]] && printf '  Waiting for GitHub Actions to publish %s:%s (up to 15 min)...\n' "$GHCR" "$TAG"
    sleep 30
  done
  if [[ -z "$chosen" ]] && ghcr_has latest; then
    chosen="latest"; printf '  Tag %s not found, using %s:latest.\n' "$TAG" "$GHCR"
  fi
  [[ -n "$chosen" ]] || die "Could not pull $GHCR anonymously. Open https://github.com/${owner:-kumarpriyam123}?tab=packages, open 'credresolve', Package settings > Change visibility > Public, then re-run this script. (Or run the 'Publish image' workflow in the repo's Actions tab if there is no package yet.)"
  image_params=(externalImage="$GHCR:$chosen")
fi

# ---------------------------------------------------------------- 3. app
say "Container app"
az deployment group create -g "$RG" -n credresolve-app -f "$here/main.bicep" \
  -p "${params[@]}" "${image_params[@]}" deployApp=true imageTag="$TAG" -o none
URL=$(az deployment group show -g "$RG" -n credresolve-app --query properties.outputs.appUrl.value -o tsv)

say "Waiting for $URL/api/health"
for _ in $(seq 1 40); do
  if curl -fsS "$URL/api/health" >/dev/null 2>&1; then
    curl -fsS "$URL/api/health"; echo
    printf '\n\033[1;32m✓ CredResolve is live: %s\033[0m\n' "$URL"
    printf '  Sign in with any demo persona (password demo1234). GitHub webhook: %s/api/webhooks/github\n' "$URL"
    printf '  Webhook secret and other generated values: %s\n' "$secrets_file"
    exit 0
  fi
  sleep 10
done
die "The app did not answer in time. Logs: az containerapp logs show -g $RG -n ${PREFIX}-app --follow"
