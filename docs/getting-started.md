# Getting started

**puck** is the bot (this repo). It works on two kinds of repo: **puck itself**, for controlled self-learning (draft PRs touching only `agent/skills/` and `agent/cards/`), and the **target repos** in your Org/User, where it does the real work. Both are entries in one catalog; see the table in the README.

Two paths: A) CI for the image, B) deploy and run it against your target repos.


## A. CI pipeline (`.github/workflows/ci.yml`)

On every pull request, push to `main` and manual run it runs **lint** (shellcheck, Python compile, JSON, YAML) and **test** (builds the image, runs all unit tests inside it). On `main` it also **builds a multi-arch image (amd64 + arm64) and pushes it**.

### Zero-config setup (GitHub Container Registry)
1. Fork or copy this repo to GitHub. The workflow names the image after the repo (`ghcr.io/<owner>/<repo>`), so nothing is hard-coded.
2. Settings > Actions > General > Workflow permissions: allow **read and write** (the push job asks for `packages: write` using the built-in `GITHUB_TOKEN`; no secret to create).
3. Push to `main`. The image appears under the repo's Packages tab. Tags: `sha-<commit>`, `latest`, and the release version (for example `v0.2.0`) on the run that cuts a release.

### Pushing somewhere else (Docker Hub, ECR, Artifactory, ...)
Set these in Settings > Secrets and variables > Actions. All are optional; unset means GHCR.

| Name | Kind | Meaning |
|---|---|---|
| `REGISTRY` | variable | registry host, e.g. `docker.io`, `123456789.dkr.ecr.eu-west-1.amazonaws.com` |
| `IMAGE_NAME` | variable | image path, e.g. `myorg/puck` (default: the repository name, lowercased) |
| `REGISTRY_USERNAME` | secret | login user (default: the GitHub actor) |
| `REGISTRY_TOKEN` | secret | login token or password (default: `GITHUB_TOKEN`) |

Use a token scoped to push to this one image only, and rotate it on a schedule.

### Releases (release PR, from commit messages)
Releases use [release-please](https://github.com/googleapis/release-please-action). On every push to `main` (after lint and test) it reads the Conventional Commits since the last release and keeps one **release PR** open: it records the version in `.release-please-manifest.json` and updates `CHANGELOG.md`. **Merging that PR** creates the tag and the GitHub Release, and the same pipeline run pushes the image with that version tag (for example `v1.2.0`) next to `sha-<commit>` and `latest`.

| Commit / PR title | Release |
|---|---|
| `feat: ...` | minor (`1.2.0` -> `1.3.0`) |
| `fix: ...` | patch (`1.2.0` -> `1.2.1`) |
| `feat!: ...`, `fix(scope)!: ...`, or a `BREAKING CHANGE:` footer | major (`1.2.0` -> `2.0.0`) |
| `docs:`, `chore:`, `ci:`, `build:`, `test:`, `refactor:`, `style:` | none; `docs` and `chore` still appear in the changelog |

- **Pre-GA:** the first release is pinned to `v0.1.0` (`initial-version`), and while the version is below 1.0 a breaking change bumps the **minor** version, not major (`bump-minor-pre-major`). Nothing is released until a `feat` or `fix` lands on `main`. To cut `v0.1.0` immediately, push a commit with the footer `Release-As: 0.1.0`.
- **Going GA:** remove `initial-version` and `bump-minor-pre-major` from `release-please-config.json`, then release `1.0.0` with a `Release-As: 1.0.0` commit footer; breaking changes bump major from then on.
- Squash merges use the **PR title** as the commit message, so PR titles must follow this format; the `pr-title` check enforces it. The agent's own `learn/*` draft PRs are exempt.
- **Forks that don't want releases:** set the repository variable `RELEASES` to `off` (Settings > Secrets and variables > Actions > Variables). The release job is then skipped; lint, test and the image push still run.
- **One-time setting:** Settings > Actions > General > Workflow permissions > tick **Allow GitHub Actions to create and approve pull requests**.
- The release PR and tag are created by `github-actions[bot]`, so it appears as a contributor. PRs and tags made with the default token do not trigger other workflows, so CI will not run on the release PR itself. To make it run, add a PAT (contents + pull requests write) as the `RELEASE_PLEASE_TOKEN` secret; the workflow uses it when present.

### Gates
Pull requests never push. The push job needs `lint` and `test` to pass first. Fork PRs get no secrets, so they can lint and test but not push.

## B. Run it locally

### Prerequisites
Install these first; `up.sh` checks for them and names anything missing before it changes anything.

| Need | Notes |
|---|---|
| A container runtime | [OrbStack](https://orbstack.dev), Docker Desktop, Colima or Docker Engine, with **at least ~5.5 GB memory** and **15 GB free disk** |
| `kind`, `kubectl`, `helm` | Helm 4 is fine |
| `git`, `curl`, `python3` | `python3` is used by `setup.sh` |
| A GitHub token | fine-grained, **contents** and **pull requests** write, limited to the repos you list in the catalog |
| An Anthropic API key | held by the in-cluster gateway, never by the agent |

**Platforms:** developed and tested on macOS (Apple Silicon). The installer picks the kagent CLI for your OS and CPU (macOS or Linux, arm64 or amd64) and checks its checksum, but we have not run it on Linux or Intel; if you do, please report what you hit. You do not need `go` or the `gh` CLI.

### 1. Secrets and config (one command)
`sh setup.sh` creates every file below plus the catalog; `sh setup.sh --check` shows what is missing. The tables explain each file.

#### Secrets
All under `secrets/` (git-ignored; keep mode 600):

| File | What |
|---|---|
| `git_token` | fine-grained GitHub PAT: **contents: write** and **pull requests: write** on the **target** repo(s) **and on puck** (self-learning), shortest expiry you tolerate; add **Actions**, **Checks** and **Commit statuses: read** so the bot can watch CI on its draft PR (without Checks it still sees Actions jobs); enable branch protection so the bot cannot merge |
| `anthropic_api_key` | Anthropic key; held by the in-cluster gateway, never by the agent |
| `publish_key`, `jira_webhook_secret` | generated by `setup.sh`; you only share `jira_webhook_secret` with Jira |

### 2. Declare the repos the bot may work in
```sh
sh setup.sh        # prompts for the repos and tokens, writes deployment/kubernetes/app/catalog.json and secrets/*
```
`setup.sh` writes a `puck` entry (self-learning, your fork) plus one entry per target repo; edit the JSON for per-repo detail. Fields: `repo` (`OWNER/REPO`), `base_branch`, `allowed_paths` (the only files the agent may change; `"*"` means the whole repo except `.git/`), `owner`, `lint` checks (`json`, `yaml`, `shell`, `helm`, `kubernetes`, `terraform`, `tflint`, `helm-values` and `flux` for Flux repos, or `playbook` for plugin repos), and an optional `jira` rule. `app/install.sh` loads this file into the cluster; there is no second copy to keep in sync. The `git_token` PAT must cover exactly these repos.

### 3. Bring it up (local kind)
```sh
sh deployment/kubernetes/up.sh      # kind + Substrate, image/secrets, then Flux installs kagent, gateway, services; needs GITHUB_TOKEN; safe to rerun
```
Rebuild and redeploy after a code or catalog change (manifest changes go through git and Flux instead): `sh deployment/kubernetes/app/install.sh`.

### 4. Send a change request (dry run: validates, pushes nothing)
```sh
kubectl --context kind-event-driven-ai -n eda port-forward svc/intake 8080:8080 &
curl -s localhost:8080/events -d '{"service":"<catalog key>","instruction":"Describe the change you want, at least ten characters","dry_run":true}'
```
Open http://localhost:8080 to follow jobs: the job list (status, PR link; the Repo dropdown filters it by catalog service, `/?service=<catalog key>`) and, per job, stage chips, validator results and the event log. A failed job's own page has a Retry button. The UI does not create jobs or tickets: use `/events`, Jira or Linear. Drop `dry_run` to get a draft PR on branch `<TICKET>/<change>` (for example `SRE-123/add-rollout-undo-skill`).

Events from `/events` are recorded as **unattributed**. Jira events are attributed to the person who added the trigger label (see below).

### 5. Jira (optional)
Point a Jira Cloud webhook at `/webhooks/jira` with the secret from `secrets/jira_webhook_secret`, then add the label `ai-agent` to a ticket (`ai-dry-run` too for a dry run). Try it without Jira: `python3 application/sim/jira.py create SRE-201 "Summary" "Description" --labels ai-agent,ai-dry-run`. For real Jira write-back set `JIRA_BASE_URL` on the worker and create the `jira-api` secret (see the comment in `eda.yaml`).

### 6. Linear (optional, polling, no inbound endpoint)
Put a Linear personal API key in `secrets/linear_api_key` and run `app/install.sh`; without the file Linear stays off. The worker polls every 60 s (`LINEAR_POLL`) for issues that are in a Todo (unstarted) state, carry the label `agent` (`LINEAR_LABEL`), were **created by the key's owner**, and carry exactly one `repo:<service>` label naming a catalog entry (add `dry-run` for a dry run). A picked-up issue moves to `In Progress` (`LINEAR_START_STATE`) and gets a "Picked up" comment; when the job ends it gets the outcome as a comment and, after a PR, moves to `In Review` (`LINEAR_REVIEW_STATE`). A job that fails, makes no change, or is a dry run is commented and moved to `Backlog` (`LINEAR_PARKED_STATE`), which the poller never picks up. Move an issue back to Todo to run it again. A missing or wrong repo label gets one comment a day. Status: tested against a stub only, not the live Linear API.

### 7. Plane (optional, self-hosted, polling; the tracker that never leaves your machine)
Plane runs in the same kind cluster, so tickets, comments and the workflow stay local; only the Anthropic and GitHub calls leave. Linear and Jira are unchanged and can run at the same time (a job writes back to the tracker it came from).
```
flux --context kind-event-driven-ai get kustomizations   # Flux installs the Gateway API CRDs, the controller and Plane (heavy: Postgres, Valkey, RabbitMQ, MinIO); wait for `plane` to be Ready
python3 deployment/kubernetes/plane/bootstrap.py   # admin, workspace `personal`, project AGT, labels, `In Review` state, API key -> secrets/plane_api_key
sh deployment/kubernetes/app/install.sh            # mounts the key into the worker: Plane polling starts when the plane-api secret exists
kubectl --context kind-event-driven-ai -n plane port-forward svc/plane 8090:80     # then open http://localhost:8090/
```
Log in as `admin@plane.local` with the password in `secrets/plane_admin_password`. The UI is on port 8090, not 80, because macOS will not let `kubectl port-forward` bind port 80; Plane trusts only the origin in `deployment/flux/plane/release.yaml` (`licenseDomain`), so change both together.
Rules are the Linear ones: the worker polls every 60 s (`PLANE_POLL`) every project in the workspace (`PLANE_WORKSPACE`, default `personal`) for work items in an *unstarted* state group (Todo) that carry the label `agent` (`PLANE_LABEL`), were **created by the API key's owner**, and carry exactly one `repo:<service>` label naming a catalog entry (`dry-run` for a dry run). Labels are per project, so create them in every project you use (bootstrap does it for AGT). A picked-up item moves to `In Progress` and is commented; a finished one gets the outcome as a comment and moves to `In Review` after a PR (the state must exist, bootstrap creates it) or to `Backlog` when it failed, made no change or was a dry run. Rich text is converted from HTML to plain text (autolinks restored) before the agent sees it. Add `helm-values` and `flux` to a Flux repo's `lint` list in the catalog.
Notes: the Plane API is v2 (`X-Api-Key`, `/api/v2/workspaces/<slug>/projects/<id>/work-items/`); the chart ships public example secrets (`SECRET_KEY` and friends), fine for a laptop, not for anything reachable from outside; the free plan allows 12 seats per workspace.

## Not happy with a job? Teach the agent
Three routes, one pipeline. All end in a **draft PR on the knowledge repo** that you review; nothing is live until you merge it (the gate reads `agent/` from that repo's base branch on every job).
1. **From the ticket (Plane or Linear):** comment `/skill <what it should have done>` on the ticket of a finished job. Only the API key's owner's comments count, once each. The agent replies "Skill change queued", and when the draft PR is ready it posts the link on the same ticket.
2. **From the UI:** the job page (`kubectl -n eda port-forward svc/intake 8080:8080`, http://localhost:8080) has **Not happy with how this went? Teach the agent** on every finished job.
3. **By hand, with `./skill`:** `./skill list`, `./skill new <name> "Use when ..."` (or `./skill edit <name>`), `./skill check`, `./skill publish` (branch, `commit -s`, push, draft PR). `agent/README.md` is the guide to the folder: layout, naming, what a skill looks like, the limits.
Routes 1 and 2 queue a *learning* job on the knowledge repo, seeded with the job's ticket, the agent's PR text, the files it changed, what the checks and reviewer flagged, and your words. The agent updates the skill that already covers the topic or adds one (`skills/write-skill`), then the same gates apply as for self-learning and for `./skill check`: both call `application/skills.py` (frontmatter with `name` = folder and a `description`; skills at most 40 lines and 8000 characters, cards 15 lines; no ticket keys, job ids or other repos' names; no `TODO`; the whole folder under 80% of the 60 000 characters the gate loads). The independent reviewer reads it too.
Needs a catalog entry marked `"knowledge": true` (the `puck` entry `setup.sh` writes, scoped to `agent/skills/` and `agent/cards/`). Without it the agent runs with **no** cards or skills at all and the feedback form says so. Feedback is deduplicated per job and text; a learning job cannot itself be given feedback. Jira has no comment trigger (it is webhook based); use route 2 or 3.

## CI after the draft PR
Once a PR is open the job waits (default 20 min, polling every 30 s) for CI on the branch. Green: the job ends `published`. Red: a fresh agent session starts on the **same branch** with the failing logs (tail of each failed check), pushes a fix commit (never forced) and updates the PR title and body; up to 2 fix rounds, then the job ends `ci-failed` and the PR is left as it is. If the agent judges a failure unrelated to its change (for example a runner or artifact error) it says so and stops, ending the job `ci-failed`. Timeouts end `ci-timeout`. Set `"ci": false` on a catalog entry for a repo without CI; tune with `CI_WAIT`, `CI_POLL`, `CI_ROUNDS`, `CI_NONE_GRACE` (seconds, seconds, rounds, seconds) on the worker.

## Who the agent acts as
The agent keeps its own identity (`agent:event-driven-ai`) and is recorded as acting **on behalf of** the requester. It never uses the requester's credentials. The subject comes only from the signature-verified Jira webhook; callers of `/events` cannot name one. You see it in the job event log and the Jira comment; the commit and the PR carry only the change itself. This is attribution, not a delegated token; if a downstream service must verify delegation, add RFC 8693 token exchange.

## Tests
- Unit, in the image: `docker build -f application/Dockerfile -t eda-services:test . && sh application/tests/run.sh`
- End to end (needs a running cluster; two small LLM jobs, dry runs only): `python3 tests/e2e.py`

## Troubleshooting
- `up.sh` fails at the kagent or gateway install with `403 denied` from ghcr.io (the kagent CLI prints only "failed to run helm"): Helm 4 sends stored registry credentials (macOS keychain / gcloud helper) on anonymous pulls, and ghcr rejects stale ones. The install scripts already run Helm with no credential helpers (`deployment/kubernetes/lib.sh`); if you run `helm` yourself against these charts, use the same clean `PATH`, or `docker logout ghcr.io`.
- Build fails with `unsupported TARGETARCH`: use `docker build` (BuildKit) or `buildx`, not a legacy builder.
- `up.sh` refuses to start: it checks free disk, VM memory and that both secret files are non-empty.
- Image pull errors in the cluster: `app/install.sh` pushes to the kind registry at `localhost:5001`; rerun `up.sh` to recreate it.

For a real cluster, install the platform from the kagent docs and deploy puck's services with Flux or Argo CD: see `deployment/kubernetes/README.md` (order, criteria, secrets).
