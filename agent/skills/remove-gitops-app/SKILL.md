---
name: remove-gitops-app
description: Use when asked to remove, decommission or uninstall an app from a Flux/GitOps repository. Covers finding every leftover reference and stating what pruning will delete.
---
1. Find the app's own files first (base and per-environment dirs, HelmRelease, HelmRepository, namespace, child Kustomizations), then its entry in the parent kustomization.
2. Search the WHOLE repo for leftovers, not just the app dirs: `rg -n -i '<app>|<namespace>|<service-name>' .` Check each of these and remove or justify:
   - monitoring: ServiceMonitor, PodMonitor, Prometheus scrape configs, alert rules, dashboards
   - NetworkPolicies and CiliumNetworkPolicies in other namespaces that allow traffic to or from it
   - `dependsOn` and `healthChecks` in other Kustomizations/HelmReleases
   - ingress/route/DNS/certificate entries, RBAC bindings, image or chart lists, secrets references (SOPS, ExternalSecret)
   - docs, READMEs, runbooks and diagrams
3. If the app provides a cluster-level API or service others consume (APIService, CRDs, webhooks, ClusterIssuer, StorageClass), find the consumers (e.g. HPA, `kubectl top`, certificates) and say whether a replacement exists in the repo. Do not accept "another source" unverified: name the replacement if you can find it, otherwise list it under "Not verified" in PR.md and continue; do not block the run.
4. Check the parent Kustomization's `prune` setting (Flux has no `deletionPolicy`/`retain` option for it). In PR.md add a section "What pruning will delete", stating plainly it is irreversible: namespace, PVCs/PVs (check the StorageClass reclaimPolicy if visible), data, CRDs and their custom resources, cluster-scoped objects, and Secrets. If data matters, say a backup, or the `kustomize.toolkit.fluxcd.io/prune: disabled` annotation on the objects to keep, must be committed in git and reconciled by Flux BEFORE the removal merges (a manual kubectl edit is overwritten); the annotation is documented Flux behaviour, confirm it for your Flux version.
5. If something cannot be seen in the repo (live volumes, data), put it under "Not verified".
6. In PR.md list every file searched-and-cleaned and each reference deliberately kept with the reason.
