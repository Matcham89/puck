#!/bin/sh
# Usage: deployment/kubernetes/plane/install.sh   Installs/updates self-hosted Plane (plane-enterprise chart, free plan) in the plane namespace. Idempotent.
# Used as an issue tracker next to Linear and Jira (application/plane.py). Heavy: Postgres, Valkey, RabbitMQ, MinIO plus the web, api and worker services.
set -eu
cd "$(dirname "$0")/../../.."; CTX=kind-event-driven-ai
# shellcheck source=../lib.sh
. deployment/kubernetes/lib.sh; anon_env     # public chart: no stored registry credentials (see lib.sh)
PATH=$ANON_PATH DOCKER_CONFIG=$ANON_DOCKER_CONFIG HELM_REGISTRY_CONFIG=$ANON_HELM_REGISTRY_CONFIG helm --kube-context "$CTX" repo add plane https://helm.plane.so/ >/dev/null 2>&1 || true
PATH=$ANON_PATH DOCKER_CONFIG=$ANON_DOCKER_CONFIG HELM_REGISTRY_CONFIG=$ANON_HELM_REGISTRY_CONFIG helm --kube-context "$CTX" repo update plane >/dev/null
PATH=$ANON_PATH DOCKER_CONFIG=$ANON_DOCKER_CONFIG HELM_REGISTRY_CONFIG=$ANON_HELM_REGISTRY_CONFIG helm --kube-context "$CTX" upgrade --install plane-app plane/plane-enterprise \
  --version 3.13.9 -n plane --create-namespace -f deployment/kubernetes/plane/values.yaml --wait --timeout 15m
kubectl --context "$CTX" get gatewayclass agentgateway >/dev/null 2>&1 || { echo "run deployment/kubernetes/gateway/install.sh first (the Agent Gateway controller routes Plane)" >&2; exit 1; }
kubectl --context "$CTX" apply -f deployment/kubernetes/plane/gateway.yaml >/dev/null
echo "plane up. UI: kubectl --context $CTX -n plane port-forward svc/plane 8090:80  then open http://localhost:8090/  (run bootstrap.py first for the admin, workspace and project)"
