#!/bin/sh
# One command from nothing: kind cluster, Agent Substrate + kagent (CLI), then the image/secrets/catalog, then Flux, which installs everything else
# (Agent Gateway, the app, the agent, Plane) and takes over kagent. Idempotent (safe to rerun).
# Needs GITHUB_TOKEN (and BRANCH, default main) for flux/bootstrap.sh; that branch must already contain deployment/flux.
set -eu
cd "$(dirname "$0")/../.."; CTX=kind-event-driven-ai
sh deployment/kubernetes/cluster/install.sh        # kind cluster
sh deployment/kubernetes/kagent/install.sh         # Agent Substrate + first kagent install (Flux adopts kagent afterwards)
sh deployment/kubernetes/app/install.sh           # services image, secrets, target catalog
sh deployment/flux/bootstrap.sh                    # Flux; it then reconciles platform, app and agent in order
echo "flux is reconciling: flux --context $CTX get kustomizations --watch"
echo "then send an event: kubectl --context $CTX -n eda port-forward svc/intake 18080:8080  and POST /events"
