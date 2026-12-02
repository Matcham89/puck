# The agent's knowledge

What the agent knows beyond the repo it is working in. The gate reads this folder from the **base branch of the knowledge repo on every job**, so a merged change is live on the next run. The agent itself can only change `skills/` and `cards/`, through draft PRs you review.

```
agent/
  AGENTS.md              the rules every run starts from (you edit this by hand; the agent cannot)
  cards/<name>.md        a short situational rule: "if X happens, do Y". At most 15 lines
  skills/<name>/SKILL.md a procedure for one kind of task. At most 40 lines and 8000 characters
```
Skill or card? A **skill** is how to do one kind of task (`remove-gitops-app`, `helm-chart-change`). A **card** is a rule that applies to any task (`stuck`). If unsure, write a skill. Folder names are lowercase kebab-case: `<verb>-<thing>` (`add-kagent-agent`) or `<thing>-change` (`terraform-change`).

## A skill file
```
---
name: remove-gitops-app          # equals the folder name
description: Use when asked to remove an app from a Flux repo. Covers ...   # the trigger: when to use it, key case first, under 500 characters
---
1. Numbered steps or standing rules a run can follow without this conversation.
```
General, not a diary: no ticket keys, job ids or target repo names, no values that belong to one repo. Say what the repo's own docs do not already say. Skills load automatically; never register them anywhere.

## Three ways to change it
1. **From a job you were unhappy with** (usual): job page in the UI, *Not happy with how this went? Teach the agent*, or comment `/skill <what it should have done>` on the Plane or Linear ticket. A learning job drafts the change as a PR on this repo.
2. **By hand**:
   ```
   ./skill list                         # what exists (look before adding: update beats duplicate)
   ./skill new <name> "Use when ..."    # scaffold; or ./skill edit <name> for an existing one
   ./skill check                        # the gate's rules; same code, same answers
   ./skill publish                      # branch, commit -s, push, draft PR
   ```
3. **Straight in git**, if you prefer: edit the file, run `./skill check`, open a PR.

Merge the PR and the next run uses it. To prove it, rerun the ticket that disappointed you.

## What `./skill check` (and the gate) enforce
Frontmatter with `name` = folder and a non-empty `description`; line and size limits; no ticket keys, job ids or other repos' names; no leftover `TODO`; the whole folder under 80% of the 60 000 characters the gate loads.
