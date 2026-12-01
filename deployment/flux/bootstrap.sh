#!/bin/sh
# Usage: GITHUB_TOKEN=<PAT with repo scope> [BRANCH=main] deployment/flux/bootstrap.sh
# Installs Flux in the kind cluster and points it at this repo's origin, path deployment/flux/clusters/kind. Idempotent.
# Flux commits its own flux-system/ manifests to BRANCH, so that branch must already exist on origin and contain deployment/flux.
set -eu
cd "$(dirname "$0")/../.."
# shellcheck source=../kubernetes/lib.sh
. deployment/kubernetes/lib.sh; need flux kubectl git
[ -n "${GITHUB_TOKEN:-}" ] || { echo "set GITHUB_TOKEN (a PAT with repo scope); flux uses it once to push flux-system/ and register a deploy key" >&2; exit 1; }
slug=$(git remote get-url origin | sed -E 's#^.*github\.com[:/]##; s#\.git$##'); owner=${slug%/*}; repo=${slug#*/}
flux bootstrap github --context kind-event-driven-ai --owner "$owner" --repository "$repo" --branch "${BRANCH:-main}" \
  --path deployment/flux/clusters/kind --personal   # shortcut: --personal assumes a user-owned repo; drop it for an org
