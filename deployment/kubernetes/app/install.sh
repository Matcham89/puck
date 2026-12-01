#!/bin/sh
# Usage: deployment/kubernetes/app/install.sh   LOCAL KIND ONLY. The parts Flux cannot hold in git: builds the services image and pushes it to the
# kind registry (localhost:5001), creates the secrets from ./secrets and the target catalog from app/catalog.json. Idempotent.
# The workloads themselves are Flux's (deployment/flux). Run this BEFORE flux/bootstrap.sh, and again after a code or catalog change.
set -eu
cd "$(dirname "$0")/../../.."; C="--context kind-event-driven-ai"
IMG=localhost:5001/eda-services:dev
[ -f deployment/kubernetes/app/catalog.json ] || { echo "missing deployment/kubernetes/app/catalog.json (the repos the bot may work in): run 'sh setup.sh'" >&2; exit 1; }
[ -s secrets/anthropic_api_key ] || { echo "missing secrets/anthropic_api_key: run 'sh setup.sh'" >&2; exit 1; }
docker build -q -f application/Dockerfile -t "$IMG" . && docker push -q "$IMG"
# Namespaces first (Flux adopts them), because the secrets live in them.
kubectl $C apply -f deployment/kubernetes/app/00-namespace.yaml -f deployment/flux/platform/namespaces.yaml
umask 077; tmp=$(mktemp); trap 'rm -f "$tmp"' EXIT
tr -d '\n' < secrets/anthropic_api_key > "$tmp"           # a trailing newline would be sent as part of the key
kubectl $C -n agentgateway create secret generic anthropic-api-key --from-file=api_key="$tmp" --dry-run=client -o yaml | kubectl $C apply -f -
kubectl $C -n eda create configmap eda-catalog --from-file=catalog.json=deployment/kubernetes/app/catalog.json --dry-run=client -o yaml | kubectl $C apply -f -
# One key per owner: secrets/git_token.<owner> -> key <owner>; plain secrets/git_token -> key "token" (fallback for any owner).
set --
for f in secrets/git_token secrets/git_token.*; do
  [ -s "$f" ] || continue; k=${f#secrets/git_token}; k=${k#.}; set -- "$@" "--from-file=$(printf '%s' "${k:-token}" | tr A-Z a-z)=$f"
done
[ $# -gt 0 ] || { echo "missing secrets/git_token.<owner>: run 'sh setup.sh'" >&2; exit 1; }
kubectl $C -n eda create secret generic git-token "$@" --dry-run=client -o yaml | kubectl $C apply -f -
[ -f secrets/publish_key ] || { umask 077; head -c 24 /dev/urandom | base64 > secrets/publish_key; }
[ -f secrets/jira_webhook_secret ] || { umask 077; head -c 24 /dev/urandom | base64 > secrets/jira_webhook_secret; }
kubectl $C -n eda create secret generic jira-webhook --from-file=secret=secrets/jira_webhook_secret --dry-run=client -o yaml | kubectl $C apply -f -
kubectl $C -n eda create secret generic publish-key --from-file=key=secrets/publish_key --dry-run=client -o yaml | kubectl $C apply -f -
[ -s secrets/plane_api_key ] && kubectl $C -n eda create secret generic plane-api --from-file=key=secrets/plane_api_key --dry-run=client -o yaml | kubectl $C apply -f -
[ -s secrets/linear_api_key ] && kubectl $C -n eda create secret generic linear-api --from-file=key=secrets/linear_api_key --dry-run=client -o yaml | kubectl $C apply -f -
# The services read the catalog at startup and the image tag never changes, so Flux cannot see a rebuild or a new catalog: restart them here.
# shortcut: :dev tag, so this restart stands in for a rollout; use a CI-built version tag on a real cluster. A no-op before Flux has created them.
kubectl $C -n eda rollout restart deploy/gate deploy/intake deploy/worker >/dev/null 2>&1 || true
