#!/bin/sh
# Usage: deployment/kubernetes/gateway/install.sh   Installs the Kubernetes Gateway API CRDs and the Agent Gateway CONTROLLER (GatewayClass `agentgateway`). Idempotent.
# This is separate from deployment/kubernetes/agentgateway (the standalone LLM gateway that holds the Anthropic key): that one stays untouched and is not used for ingress.
# Same versions as home-cluster: Gateway API standard channel v1.6.0; the controller charts follow the standalone gateway (v1.7.0).
set -eu
cd "$(dirname "$0")/../../.."; CTX=kind-event-driven-ai
# shellcheck source=../lib.sh
. deployment/kubernetes/lib.sh; anon_env
kubectl --context "$CTX" apply --server-side -f https://github.com/kubernetes-sigs/gateway-api/releases/download/v1.6.0/standard-install.yaml >/dev/null
h() { PATH=$ANON_PATH DOCKER_CONFIG=$ANON_DOCKER_CONFIG HELM_REGISTRY_CONFIG=$ANON_HELM_REGISTRY_CONFIG helm --kube-context "$CTX" "$@"; }
h upgrade --install agentgateway-crds oci://cr.agentgateway.dev/charts/agentgateway-crds --version v1.7.0 -n agentgateway-system --create-namespace --wait --timeout 5m
h upgrade --install agentgateway-controller oci://cr.agentgateway.dev/charts/agentgateway --version v1.7.0 -n agentgateway-system --wait --timeout 5m
kubectl --context "$CTX" get gatewayclass agentgateway
