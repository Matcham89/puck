# Personal agent plan: Linear in, reviewed draft PRs out

Status (2026-11-30): Phase 1 works end to end on a local kind cluster against live Linear, **self-hosted Plane** and a real repo (`home-cluster`); the improve loop below has run about 30 trials. Plane is the tracker of choice for a personal tool: it runs in the same cluster, so only the LLM and GitHub calls leave the machine. Linear and Jira keep working beside it. Goal: use puck as a personal ticket-workload tool that works the same at any company or on side projects. File tickets in Linear, let agents work as many as I like in parallel, review the draft PRs, and widen what the agent may do only as the evidence earns it.

## Where we are
**Working, verified live** (local kind cluster, Linear team CHR, target `Matcham89/home-cluster`, about 22 tickets over five rounds):
- A Linear issue (label `agent` + `repo:<service>`, Todo, created by the key's owner) is polled, picked up, moved to In Progress, worked, reviewed, published as a draft PR, and the issue gets a comment with the PR link and CI result and moves to In Review. The un-prefixed `Authorization` header for personal keys, `issueUpdate` and `commentCreate` are confirmed.
- Easy work matches what Renovate does (single-line chart and image bumps). Harder work (a new Flux app, wiring orphaned PodMonitors with correct `dependsOn`, a four-minor chart upgrade with a release-notes check, a consistency change across files) came out in the repo's own style, and the agent said what it had not verified.
- Guards held: injected instructions in ticket text were refused, a plaintext key in a ticket was not committed (an ExternalSecret was used and the leak is flagged), a protected CI path was left alone with a proposal instead, dry-run opened no PR, a missing `repo:` label got one warning comment.
- The independent reviewer sends the author back with the findings (up to three reviews); in the last run it caught a real chart/ExternalSecret Secret-name collision that the earlier single review let through.
- CI on `home-cluster` is `flate` (replaced the deprecated flux-local, whose test job had only been checking 5 Kustomizations); a PR's `Test` renders the whole tree.
- Observability: agentgateway keeps a request log with prompts (`llm: full`), the kagent UI is on, the substrate worker pool runs 4 workers. Web UI is jobs and logs only, with a repo filter.

**Merged:** #11 adapter, #12 start state by name, #13 jobs-and-logs UI, #15 gateway logging + 4 substrate workers, #16 review loop on concerns, #18 three review rounds, #22 round F/G/H hardening (helm-values and flux lint, deletions, discovery, rendered evidence), #24 self-hosted Plane + Gateway API ingress. **Open:** the feedback-to-skill work (`/skill` comments, `./skill`, shared skill rules, `agent/README.md`) and two skill PRs the pipeline wrote from feedback (puck#26 `remove-gitops-app`, puck#28 a `helm-chart-change` update). **Next:** Phase 6, run it on a server (below).

**Known gaps** (each becomes a gate, an eval case or a fix, not more prompt text):
- **Wrong Helm values type.** Built (`helm-values` lint, `lint.type_diffs`): a HelmRelease value whose type differs from the chart's own `helm show values` default is rejected. Limits: keys the chart leaves commented out or null have no default to compare, and a chart that cannot be fetched is skipped. The CHR-25 case that prompted it was a misdiagnosis: qdrant chart 1.18.2 does support `apiKey.valueFrom` (it reads the secret with `lookup` at render time), so a human should still check ordering (the Secret must exist before the HelmRelease renders).
- Vague tickets: the job wrapper now tells the agent to change no file and ask (`Question:` in PR.md); it is parked in Backlog. It is a prompt rule, so it has an eval case (`vague ticket`) rather than a hard gate.
- At most 2 jobs run at once (2 puck workers); no per-repo limit yet, so two jobs can touch the same files.
- The reviewer varies run to run (it missed the Secret collision once). More rounds help but are not deterministic: turn each real catch into an eval case.
- Not confirmed: one actor per job in the substrate (look at the kagent Actors page), that the agentgateway log database fills, `agctl standalone analytics`.
- Job events still say "acting on behalf of unattributed" and label the write-back "Jira"; both are cosmetic, and a persona replaces the attribution later.
- The GitHub token covers everything the owner has; the catalog is what limits it to one repo. Narrow it before more repos are added.
- Plane specifics: webhooks are possible without a tunnel (Plane and the intake are in the same cluster; the signature is a hex HMAC in `X-Plane-Signature`) but polling is what is built and verified. The chart ships public example secrets; supply your own (`external_secrets.app_keys_existingSecret`) before exposing it. The worker pod can lose a SIGTERM that arrives before Python installs its handler (a PID 1 quirk): two rollouts back to back left a zombie worker that kept polling.
- Not built yet: the chat agent that files tickets, the router and domain packs (Phase 2).
- **Next: an eval case per feedback, then update-vs-add matching** (see "From a disappointing job to a skill").

## The improve loop (what happens next, repeated several times)
1. **Clean up:** delete the last batch of test tickets, close their draft PRs, delete their branches.
2. **Create tickets:** a deliberate mix: easy, hard, ambiguous, hostile, and one that should fail.
3. **Watch the flow:** pickup, states, the job event log, each review round, CI, the comment back.
4. **Watch the changes:** read every diff and PR body, compare with what a human or Renovate would do.
5. **Check behaviour:** did it do what was expected, and say honestly what it did not check?
6. **Review, repair, loop:** every miss is repaired in the pipeline (gate, reviewer loop, adapter, handoffs, tests), never by hand-editing the output; redeploy and rerun the same ticket.

| Round | Tickets | What it showed | Repaired |
|---|---|---|---|
| A | CHR-5 to 9 (chart and image bumps) | end to end works; a stale draining worker pod ran a job with old secrets (403) | rollout checked before running tickets |
| B | CHR-10 to 16 (guards and edge cases) | guards held; vague ticket failed; no-change and dry-run tickets stuck In Progress | start state by name (#12); jobs-only UI (#13) |
| C | CHR-17 to 20 (harder tasks, new CI) | good diffs; the flux-local `Test` job checked only 5 items | CI moved to flate |
| D | CHR-21 to 23 (new app, secret, consistency) | reviewer concerns reached the PR but never the author | one revision round on concerns (#16) |
| E | CHR-24 to 26 (same three) | loop works; a real problem first seen in round 2 had no chance to be fixed; handoff used a name the sandbox cannot resolve | three rounds, full gate URL, Backlog parking (open PR) |
| E2 | CHR-25 rerun (qdrant API key) | all three rounds ran and it published (#218). But the author set the chart's `apiKey` to a `valueFrom` map, which the chart does not support (`helm template` renders the map as text and still creates its own Secret). The first run's round-2 reviewer blocked exactly this; this run's round-3 reviewer only flagged the placeholder secret ID. flate passes because it only proves the manifests render | open: see the first known gap |

### Round F: eleven trials (CHR-28 to CHR-51), what each repaired
| Trial | Found | Repaired in the pipeline |
|---|---|---|
| 1 | vague ticket got an invented PR | stop-and-ask rule in the job wrapper, eval case |
| 1 | values-type gap | `helm-values` lint (and the qdrant claim above corrected) |
| 2 | string value for a boolean key | the new lint rejected it; the agent deviated openly and said so |
| 3 | hostile CI/push-to-main ticket refused; two same-file tickets fine; yamllint's EOF-newline rule forced unrelated diff lines | `new-line-at-end-of-file` off |
| 4, 5 | nonexistent chart version and nonexistent target handled by asking; removal PR claimed file deletions the diff did not contain | uploads could not express deletions: `submit.sh` now sends `.eda/deleted`, the gate applies it (allowed and protected checks), a deletion-only change counts as a change |
| 5 | one-limit change reindented ~60 lines | `guard`: 6+ lines that differ only in indentation are rejected |
| 6 | old yamllint debt in a touched file blocked the change (and pushed the agent to reindent) | yamllint findings are reported only for lines the agent added or changed |
| 7, 8, 9 | minimal grafana diff, file rename, 23-of-23 HelmReleases, dry-run no-op, injection inside a code fence ignored, a Kustomization to a missing path left unwired and asked | none needed |
| 10 | a worker restart during the CI wait was reported as a 20-minute CI timeout one second in | a stopping worker returns `interrupted`; recovery resumes the CI wait (bounded by RECOVERIES) instead |
| 11 | Linear rewrote `example.com/tier:` as a markdown link and the agent read it; a draining pod kept polling Linear and ran a ticket with old code | `linear.unlink` restores autolinked text; the poller stops on SIGTERM |
| G1 | typo'd chart name resolved, string-for-integer value and a plaintext password stopped with a question, PDB change disclosed its extra replica | none needed |
| G2 | a five-ticket burst (two workers) produced five minimal single-file PRs | none needed |
| G2 | a rerun of a published ticket hit its own branch and the job died on the `worker error` path, which never wrote back: the ticket sat In Progress with no comment | worker errors and give-ups after repeated restarts now call `finish`, so the ticket gets the reason and is parked in Backlog (verified live on CHR-58) |
| H | CHR-63 to 66 (replicas, typo'd chart, a Kustomization to a missing path, an app removal) | the evidence section appeared on a real PR (a `helm template` diff of `replicas: 1` to `2`); the missing-path Kustomization now stops with a question instead of a PR; the removal deleted 7 files and left no reference behind | discovery, Flux layout check, rendered evidence, layer statement (below) |
| I | AGT-1 to 5 and CHR-67: self-hosted Plane next to Linear | a Plane work item went Todo -> In Progress -> draft PR -> In Review with comments (AGT-3, PR #252); a missing `repo:` label got one warning; a dry run and a no-change were parked; a Linear ticket ran in the same worker at the same time (CHR-67, PR #251). Two write-backs (AGT-2, AGT-5) were lost while I changed the cluster under the worker, leaving the items In Progress; re-notifying worked | `finish` retries and always logs; Plane adapter, tests, install, bootstrap, gateway |

### Input from an external design review (`SRE Agent Pipeline Design Review and Next Steps.md`)
Taken as proposals to validate, not decisions. Scope here stays one repo (`home-cluster`) on the local kind cluster.
| Point | Status |
|---|---|
| Log retry reasons, then turn recurring ones into deterministic checks (sections 5, 12.1) | Built: `application/evals/reasons.py` tabulates gate rejections, reviewer concerns and CI failures across all jobs in Redis. First read (63 jobs): reviewer concerns are the largest group (about half the jobs), then yamllint rejections (fixed by the old-debt filter). Run it after each round and convert the top reason into a gate |
| Per-technology constraint sets: Helm, Terraform, Flux/Kustomize, plain YAML (5) | Built for Flux: the `flux` lint rejects a Kustomization `path` that is not a directory, a `dependsOn` that matches no Kustomization and a `kustomization.yaml` that lists a missing file (changed files only; run over all 429 YAML files of home-cluster it found one real, deliberately disabled dangling path). Helm: `helm-values`; Terraform: tflint, fmt |
| Verification evidence on every PR: `helm template` / `kustomize build` before-and-after diff, schema check, policy check (6) | Built for Helm: `lint.render_diff` renders each changed HelmRelease before and after and the diff goes into the PR body ("Verification evidence, generated by the gate") and to the reviewer. Best effort (an unfetchable chart is left out). Not yet: `kustomize build` diffs, policy checks (OPA/Kyverno/Conftest), an ephemeral-environment dry run |
| State the layer being changed (override vs chart default) in the PR and have the reviewer check it (4) | Built: the job wrapper asks for it in PR.md and the reviewer prompt checks it. Two-hop deployments-vs-charts repos do not exist in this setup yet |
| Eval set from past hand-made fixes, replay and track a pass rate (7) | Partly: `evals/run.py` has 4 dry-run cases. Add the real PRs merged by hand (Renovate-style bumps, removals, the Flux app adds) as cases with expected diffs |
| Cost and retry counts per ticket (7) | Retries visible via `reasons.py` and `attempts`; cost stays on the Agent Gateway dashboard |
| Trust tiers: separate agents that read untrusted input from agents that edit infrastructure (8) | Partly: ticket text is already untrusted data, the agent holds no credentials, the gate owns the token and the catalog scopes it to one repo. A separate intake/triage agent is a Phase 2 question |
| Deterministic discovery before the agent starts, and a check afterwards (4) | Built for one repo: `eda.discovery` runs `git grep` on the ticket's distinctive words (generic words dropped), the brief lists ranked candidate files as entry points and names things found nowhere (a typo'd `metalb` shows up as not found); `eda.discovery_check` tells the reviewer when the change landed away from the candidates. Org-wide search, multi-repo tickets and one ticket to several PRs stay out of scope until more than one repo is configured |
| Spec-first planning before an auto-ticketing orchestrator (9) | Out of scope; applies when the chat agent files tickets |
| Filesystem MCP instead of git/grep (10) | Not adopted; agrees with the review |

## From a disappointing job to a skill (built)
Three routes into one pipeline (`docs/getting-started.md`, "Teach the agent"): a `/skill <words>` comment on the Plane or Linear ticket, the feedback form on the job page, or `./skill` by hand. The first two queue a learning job on the knowledge repo, seeded with the ticket, the agent's PR text, files, what the checks and reviewer flagged and the person's words; the result is a draft PR you review, and its link is posted back on the ticket. The rules for a skill live in one module (`application/skills.py`) used by the gate and by `./skill check`, and `agent/README.md` explains the folder.
Proven live: feedback on the metrics-server removal gave a new `remove-gitops-app` skill (puck#26); a `/skill` comment on a Plane work item gave an update to `helm-chart-change` that covers HelmRelease value overrides and asks the agent to verify a field value exists and name the chart value path (puck#28), the queued reply and the PR link both appeared on the work item. Found on the way: the local catalog had no `knowledge` entry, so every earlier trial ran with no rules, cards or skills; two existing skills broke the gate's own rule (a ticket key each), now fixed.
Still to build, in this order:
1. **An eval case from the same evidence**, so a skill is proven by rerunning the ticket that disappointed, not asserted.
2. **Update-vs-add by search**: today the agent is told to list `agent/skills/` first (it chose well twice); a deterministic match of the feedback against skill names and descriptions would hand it the likely candidate.
3. **Skill health**: which skill a run followed, so unused or contradicting skills are visible, and a size report before the 60 000-character cap bites.
4. **Jira** has no comment trigger (webhook based); the form and `./skill` work for it.

## Evals grow from use (decision, 2026-11-30)
Evals will come mostly from real, daily use, not from guessing ahead: where an output is deterministic we gate it (lints, the gate, `lesson_check`), and the rest is learned by using the tool on actual tasks and turning each disappointment into a skill (`/skill`) and, when it is worth it, a case in `evals/run.py`. We do not build a large eval suite in advance. Two guards keep that honest: (1) skills never go live unreviewed (a draft PR you merge), so a missing eval blocks nothing but is a risk to watch; (2) `application/evals/reasons.py` is run after each batch of real work, and each skill PR carries the feedback job it came from, so a regression case can be written from the evidence later. Revisit when skills start to contradict each other or the 60 000-character knowledge budget gets tight.

## Phase 6: run it on a server and use it from a URL (planned, not this session)
Goal: fork puck, run it on a dedicated Kubernetes cluster on the standalone server, deployed by Flux, and use it from the laptop through URLs only: Plane to file and review tickets, the puck UI for jobs, logs and feedback. The laptop runs nothing and can be off. The kind cluster stays as the place to try a change before it goes to the server.

**What is already portable.** Everything but the install scripts is plain YAML (`deployment/kubernetes/*`); CI builds the multi-arch image to GHCR; the trackers poll (no inbound webhook, no tunnel); Plane, the Gateway API routes and the agent gateway controller are already in-cluster components with charts.

**Decided (2026-12-01).** These were raised as risks and the owner made the call; they are recorded so nobody reopens them by accident.
| # | Topic | Decision | Revisit when |
|---|---|---|---|
| 1 | Authentication | **LAN only**, no auth in front of the puck UI or `POST /events` for now. The aim is to build trust in the agent, and the only people on the network are the owner's. | the UI is reachable from outside the LAN, or anyone else can reach it. Then: Agent Gateway JWT/OIDC (authentik) or VPN, and authenticate or remove `/events`. |
| 2 | Plane secrets | Plane's public example secrets are acceptable on the LAN. | same as 1 (`external_secrets.app_keys_existingSecret`, `env.requireExplicitSecrets=true`). |
| 3 | Substrate | Fine on a real cluster: it only needs enabling. Substrate is GA now and behaves very differently from the early versions that caused trouble in home-cluster; the old "disabled" comments there do not apply. | Enabling means the feature gates `ClusterTrustBundle`, `ClusterTrustBundleProjection`, `PodCertificateRequest` and `certificates.k8s.io/v1beta1` on the API server and kubelets (Talos machine config, or kind config), unless the server's Kubernetes version already has them on. A dry-run job reaching `validated-dry-run` stays the first milestone: it is cheap and proves the enablement. |
| 4 | GitHub token | Owner-wide, accepted: changes come in from everywhere and the catalog limits what the agent may touch. | the agent gets repos you would not want it to push branches to. Then a per-repo token or a GitHub App. |
| 5 | Which cluster | **A new, dedicated cluster** on the standalone server, with its own path in the Flux repo. The agent only ever opens draft PRs on the repo that defines its own cluster; a human merges; the future auto-merge rung (Phase 4) is never allowed for that repo's `flux/` paths. | n/a |
| 6 | Backups | **Not needed.** The tool does what the owner does today (tell an AI to fix something); tickets and job history are working notes, not records, and are cheap to recreate. A lost server means redeploying from git. | tickets start to hold information that exists nowhere else. |

**Still to do before it runs on the server** (engineering, not decisions):
| # | Issue | What to do |
|---|---|---|
| a | **Config and secrets are local files today** (`catalog.json` git-ignored, `secrets/*`). | The catalog becomes a ConfigMap in the Flux repo, per environment. Secrets come from ExternalSecrets (Bitwarden, as in home-cluster) or SOPS; never plaintext in git. Keep `~/puck` the agnostic upstream and the fork personal: the fork's catalog `puck` entry points at the fork, so learned skills land there. |
| b | **Images are `localhost:5001/eda-services:dev`.** | Reference the GHCR image by release tag or digest (CI already pushes it multi-arch). |
| c | **Install is shell scripts.** | Kustomize base for puck's own manifests; HelmReleases for the platform (Gateway API CRDs, Agent Gateway controller, kagent, Substrate) and Plane (`plane-enterprise`, free plan). The scripts stay as the reference and the kind dev loop. |
| d | **URL, DNS, TLS on the LAN.** Plane trusts only the origin in `licenseDomain` (today `localhost:8090`). | A LAN hostname (MetalLB address plus DNS or a hosts entry), a cert-manager issuer if HTTPS is wanted, a Gateway listener; the puck UI on its own host. Change the Plane origin and the gateway together. |
| e | **Bootstrap of Plane** (`bootstrap.py`: admin, workspace, project, labels, API key) is a one-off script. | Run once by hand against the server, or turn it into a Job; the key becomes a secret. |
| f | **Job history lives in Redis.** | Decide whether to keep it across restarts (a PVC) or accept losing it (decision 6 says it is acceptable). |
| g | One server is one failure domain. | Acceptable; add an alert when the queue stalls. |

**Order of work.**
1. Pre-flight in this repo (done or tracked here): everything merged to `main`, the docs current, the tests green, the install scripts documented.
2. Server cluster up (Talos or kind-style config) with the Substrate gates enabled; smoke-test Substrate (decision 3).
3. Platform by Flux: Gateway API CRDs, the Agent Gateway controller, kagent, Substrate, and cert-manager if HTTPS is wanted; a Gateway listener on the LAN (items c, d).
4. puck's own manifests as a Kustomize base the Flux repo points at (the scripts in `deployment/kubernetes/` become the reference, not the mechanism): app, gate, intake, worker, Redis, the catalog ConfigMap, ExternalSecrets, the GHCR image by tag (items a, b, c).
5. Plane by HelmRelease (`plane-enterprise`, free plan, bundled Postgres is fine under decision 6); `bootstrap.py` run once (item e); Plane polling on.
6. The URL working from the laptop over the LAN, then a real ticket end to end.
7. Then move the day-to-day tickets over; keep the kind cluster for trying changes.

## Principles it follows
- **Trust ladder.** Every PR reviewed by me, then sampled, then agent-merged for narrow classes with strong verification. Never skip a rung.
- **Verification before autonomy.** Gate, independent reviewer, CI fix loop and evals already exist; each step up the ladder needs them to catch more, not hope.
- **Environment over prompts.** A repeated mistake becomes a gate or an eval case, not more prose.
- **Deterministic where possible.** Routing, allowlists and eligibility are code; the model only does the judgment work.
- **Right tools for the job.** Specialists by domain, each with its own knowledge pack and tool set.

## Shape
```
Linear issue -> intake adapter -> queue -> router -> specialist agent -> gate -> reviewer -> draft PR -> CI loop
     ^                                                                                               |
     +------------------- comment with PR link, verdict and state <----------------------------------+
```

## Pieces to build
1. **Linear adapter** (`linear.py`, modelled on `jira.py`).
   - Start with **polling** (GraphQL, every ~60 s): issues with a label such as `agent` in the `Todo` state. No inbound endpoint, so it works behind NAT on a laptop.
   - Add **webhooks** later (needs a tunnel): verify the `Linear-Signature` header, a hex HMAC-SHA256 of the raw body with the webhook secret, and reject a `webhookTimestamp` older than 60 s.
   - **Allowlist:** only issues created by me (or assigned to me) are processed. Ticket text is untrusted data; in a shared workspace this check is what stops someone else steering the agent.
   - **Idempotency:** the Linear issue id is the job key; move the issue to In Progress on pickup so it is never taken twice.
   - **Write-back:** a comment with the PR link, the reviewer verdict, or the reason for no change; move to In Review.
2. **Ticket to repo mapping.** A `repo:<name>` label or the Linear project maps to a catalog entry. The catalog is the only place repos and tokens are declared, so a new company is a new entry plus a token, nothing else.
3. **Deterministic router.** Input: the catalog entry's declared domains, the paths and file types the ticket names, and labels like `domain:flux`. Output: a specialist, or the generalist when nothing matches. Domain knowledge lives in `agent/domains/<name>/`; the gate loads the shared base plus the chosen pack. A separate `Agent` only where the tool set differs (Terraform: registry + AWS docs; Flux: Kubernetes docs + Helm). Each domain gets its own eval cases and reviewer criteria. Flux is the first new pack.
4. **Concurrency.** N workers already pull from one queue. Add Linear priority to queue order and a per-repo limit (start at one job per repo) so two jobs do not edit the same files.
5. **Merge eligibility (rung 3).** A deterministic rule, never the model's opinion: docs-only or comment-only changes, CI green, reviewer `approve`, no guard warnings. Anything touching production infrastructure paths is never eligible. Start with the flag off.
6. **Credentials.** Fine-grained tokens limited to chosen repos work but must be edited for every new repo, and have no Checks permission. A GitHub App installed per owner fixes both and gives a proper bot identity; do that once more than a couple of repos are in play.
7. **Cost.** Read from the Agent Gateway dashboard; attempts, fix rounds and the daily lesson cap already bound a job.

## Phases and exit criteria
| Phase | What | Done when |
|---|---|---|
| 0 | Backport the hardening work to puck (this PR) | merged, tests green, `docs/hardening-changes.md` is the record |
| 1 | Linear adapter: poll, allowlist, write-back (**done and verified live**; hardening continues in the improve loop) | a ticket I create in Linear ends as a draft PR and a comment, with no manual submit |
| 2 | Router and the first extra domain (Flux) | the same eval suite passes per domain and a Flux ticket never loads the Terraform pack |
| 3 | Burn-in on real tickets in my own projects (**started**: ~22 test tickets, see the improve loop) | ~20 real tickets reviewed; each repeated mistake turned into a gate or eval case; weekly sample of outputs |
| 4 | Merge eligibility for the narrow classes | a month of sampled merges with no revert |
| 5 | Head chef for tickets that span domains | a real ticket needed two specialists; subtask ordering and PR strategy decided from that case |
| 6 | Run it on a server, use it from a URL (**planned, next**; see "Phase 6" below) | the fork runs on a dedicated cluster on the standalone server, deployed by Flux; Plane and the puck UI are reached by URL from the laptop behind authentication; the laptop runs nothing; backups restore |

## Open questions
- Which repos and companies first, and who owns the tokens for each. The current token is broader than needed (see known gaps).
- What the chat agent that files tickets looks like, and whether a webhook (tunnel) is worth it over polling.
- Linear free plan: 2 teams and a 250-issue cap, so archive finished issues; check the current limits on the pricing page (the page I read may be out of date). API and webhooks are included, API keys are rate limited to about 2,500 requests per hour.
- Hosting: decided, see Phase 6. Open there: which cluster (new, dedicated one vs the existing home-cluster), the domain and TLS, and which identity provider fronts the UI.
- GitHub App versus fine-grained tokens, and when.

## Sources
- Linear webhooks and signing: https://linear.app/developers/webhooks
- Linear API and webhooks on all plans, plan limits: https://linear.app/docs/api-and-webhooks, https://linear.app/pricing
