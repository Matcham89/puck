#!/bin/sh
# Usage: deployment/kubernetes/kagent/install.sh   One-time bootstrap of Agent Substrate (ate-system) and the first kagent install, via the pinned kagent CLI.
# The CLI also generates Substrate's prerequisites (Postgres, RustFS, JWT authority, CA material), which have no Helm-only equivalent, so this stays a script.
# Flux (deployment/flux/platform/kagent.yaml) then adopts the kagent releases and owns their values from there. Idempotent.
set -eu
cd "$(dirname "$0")/../../.."; ROOT=$PWD; V=$ROOT/vendor
# shellcheck source=../lib.sh
. "$ROOT/deployment/kubernetes/lib.sh"; anon_env     # public charts: no stored registry credentials (see lib.sh)
mkdir -p /tmp/eda-helm; echo '{}' > /tmp/eda-helm/kagent-config.yaml    # empty config: nothing from the user's own kagent config leaks in
# The gateway holds the real Anthropic key; this one is a placeholder.
PATH=$ANON_PATH DOCKER_CONFIG=$ANON_DOCKER_CONFIG HELM_REGISTRY_CONFIG=$ANON_HELM_REGISTRY_CONFIG ANTHROPIC_API_KEY=placeholder-gateway-holds-the-real-key \
  "$V/bin/kagent" --config /tmp/eda-helm/kagent-config.yaml install --provider Anthropic --timeout 20m
# The CLI's rustfs-bucket-init Job keeps a trailing newline in its script that Flux's render drops; a Job's pod template is immutable, so Flux could not
# adopt the substrate release. The Job has already run and is idempotent (it checks for the bucket first), so delete it and let Flux recreate it.
kubectl --context kind-event-driven-ai -n ate-system delete job rustfs-bucket-init --ignore-not-found
