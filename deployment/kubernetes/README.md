# Deploying puck's services

This covers **puck's own services only**. The platform underneath is installed from its own documentation, not re-described here.

| Platform piece | Install from | What puck supplies |
|---|---|---|
| kagent (agent runtime) | [kagent installation docs](https://kagent.dev/docs/kagent/introduction/installation) | `kagent/values.yaml` (our Helm values) |
| Agent Substrate (gVisor sandbox + egress) | the Agent Substrate section of the kagent installation docs. **kagent only works with kagent's fork (`kagent-dev/substrate`, charts and images under `ghcr.io/kagent-dev/substrate`), not upstream `agent-substrate/substrate`** | nothing |
| Agent Gateway (holds the Anthropic key) | its Helm chart, pinned in `deployment/flux/platform/agentgateway.yaml` | the values (inline there), `agentgateway/netpol.yaml` |

Note: the kagent docs page I checked is the 0.10.x version; this repo pins kagent 1.0.1 (`cluster/install.sh`). Confirm commands against the 1.0 docs.

## What puck deploys

| Dir | Contents |
|---|---|
| `app/` | namespace `eda`: `redis`, `gate`, `intake`, `worker` (and `jira-sim`, a dev-only Jira stand-in), plus the target `catalog.json` |
| `plane/` | optional: Plane's `gateway.yaml` (Gateway + HTTPRoutes) and `bootstrap.py` (first-run admin, workspace, project, labels, API key). The chart and Gateway API controller are in `deployment/flux/plane` and `deployment/flux/ingress` |
| `kagent/agent.yaml` | the agent: `ModelConfig`, `EgressPolicy`, `Agent` in namespace `kagent` |
| `agent/` (repo root) | the agent's rules, cards and skills. The gate reads them from the **main branch of the catalog repo marked `"knowledge": true`** on every job (cached per commit) and puts them at the top of the task, so a merged learning PR is live on the very next run with no reload and no redeploy. If that repo is unreachable the job still runs, and a warning is logged on the job. Native kagent skills are not used: kagent pins a skill to an immutable digest and sessions pin their revision, so every merge would need a rebuild and an update, and a `git` source leaves the agent not Ready |

## Order and criteria
Each step needs the one before it to be ready.

1. **Platform ready.** kagent (CRDs and controller), Agent Substrate, and Agent Gateway serving `http://agentgateway.agentgateway.svc.cluster.local` with the `event-driven-ai/` Anthropic route. The gateway's NetworkPolicy (`agentgateway/netpol.yaml`) must allow only Substrate's `ate-system` namespace, because the gateway has no auth of its own.
2. **Namespace** `eda` (`app/00-namespace.yaml`, pod security `restricted`).
3. **Secrets in `eda`**, created out of band and never committed:

   | Secret | Key | Mounted by | Meaning |
   |---|---|---|---|
   | `git-token` | `token` | gate only | fine-grained PAT, contents + pull requests write on the catalog's repos only |
   | `publish-key` | `key` | gate and worker | shared key; only the worker may call `/publish` |
   | `jira-webhook` | `secret` | intake | HMAC secret for `/webhooks/jira`; without it the endpoint returns 503 |
4. **ConfigMap `eda-catalog`** with key `catalog.json`: the repos the bot may work in (`app/catalog.example.json` shows the shape).
5. **Services image** `eda-services` built from `application/Dockerfile`. The manifests reference `localhost:5001/eda-services:dev`; for any real cluster pin a registry reference by tag or digest instead.
6. **Workloads, in this order:** `redis`, then `gate` (needs git-token and publish-key), then `intake` and `worker` (need redis, the catalog and the gate). Skip `jira-sim` outside development and point the worker's `JIRA_BASE_URL` at real Jira (see the comment in `app/worker.yaml` for its auth secret).
7. **Agent** `kagent/agent.yaml`, once the gateway and the gate Service exist: its egress is limited to the gateway and the gate, and it holds no credentials. Wait for `agent/sre-agent` to be Ready.
8. **Verify** with a dry run (`dry_run: true`): it should reach `validated-dry-run` with nothing pushed.

Security invariants to keep in any environment: the agent has no tokens; only the gate holds the git token; only the worker can publish; the agent's egress is the gateway and the gate; PRs are drafts and humans merge.

## Local kind, deployed by Flux
Flux (`deployment/flux`) installs and reconciles everything except what must not be in git or cannot be:

| Layer | Flux Kustomization | Contents |
|---|---|---|
| `platform` | `deployment/flux/platform` | namespaces, Agent Substrate (4 releases), kagent (CRDs + chart, values inline), Agent Gateway (standalone chart, values inline), its NetworkPolicy |
| `app` | `deployment/kubernetes/app` | namespace `eda`: redis, gate, intake, worker, jira-sim (`dependsOn` platform) |
| `ingress`, `plane` (optional) | `deployment/flux/ingress`, `deployment/flux/plane` | Gateway API CRDs (standard, v1.6.0), the Agent Gateway **controller** (GatewayClass `agentgateway`, separate from the LLM gateway above), then Plane (`plane-enterprise`, free plan) with its Gateway and routes |
| `agent` | `deployment/kubernetes/kagent` | MCP servers, ModelConfig, EgressPolicy, `sre-agent`, `reviewer-agent` (`dependsOn` platform and app) |

Not in Flux: the kind cluster (`cluster/install.sh`) and the one-time first install of Substrate and kagent (`kagent/install.sh`, the kagent CLI, which generates the key material, CAs and bundled PostgreSQL once; Flux adopts every Substrate and kagent release afterwards and owns their versions), and `app/install.sh`, which builds the image and creates every Secret and the catalog ConfigMap from `./secrets` (git-ignored). `up.sh` runs `cluster/install.sh`, `kagent/install.sh`, `app/install.sh`, then `deployment/flux/bootstrap.sh` (needs `GITHUB_TOKEN`; `BRANCH`, default `main`, must already contain `deployment/flux`).

Change something by committing to that branch. To upgrade kagent, Substrate (keep its four releases equal), the gateways or Plane, bump the chart `version` in the matching file under `deployment/flux`; the pins in `cluster/install.sh` (`KAGENT_TAG`) only matter for a fresh cluster's first install, so keep them equal to the Flux versions. Rebuild the image or change the catalog by rerunning `app/install.sh` (the `:dev` tag is invisible to Flux, so the script restarts the services). Watch it with `flux --context kind-event-driven-ai get kustomizations --watch`. `down.sh` removes the cluster; `job-cost.sh <job-id>` reports a job's LLM cost.

## Other environments
Reuse the same Kustomizations on another cluster with its own `clusters/<name>/` directory, and change:
- **Images:** reference the CI-built image (`ghcr.io/<owner>/<repo>`) by version tag or digest, never `:dev`.
- **Secrets:** from an external secret store or sealed secrets, never plaintext in git.
- **Catalog:** the ConfigMap, kept per environment.
