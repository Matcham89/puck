"""Plane (self-hosted) in, Plane out, by polling the REST API v2. Mirrors linear.py: same eligibility rules, same claim, same write-back; Linear and Jira are unchanged.

  parse(item, viewer, services) -> {"event": ...} to queue, {"warn": ...} to tell the author what to fix, or {"ignore": reason}
  poll_once()                   -> one pass over every project the key can see: queue a job per eligible work item, move it to In Progress, comment
  start()                       -> a background poller thread (the worker runs it; two replicas are safe, see poll_once)
  notify(job, status, detail)   -> write the outcome back as a comment and move the work item to In Review / Backlog (best effort)

A work item is picked up only when ALL hold: it carries the trigger label (default `agent`), it is in an unstarted group state (Todo), it was created by the owner of the
API key, and it carries exactly one `repo:<catalog service>` label. Labels and states are per project in Plane, so both are read per project (labels come expanded on the item).
The work item's text is untrusted input to a model: HTML turned into plain text, autolinks restored, capped and stripped of control characters, passed on as a description of the change.
source.key is "<project id>/<work item id>" (both are needed to write back). Needs an In Review state in the project (group `started`); without one the item stays In Progress.
"""
import html, json, os, re, threading, time, urllib.error, urllib.request
from html.parser import HTMLParser
import jira

KEY_FILE = os.environ.get("PLANE_KEY_FILE", "/run/secrets/plane/key")
API = os.environ.get("PLANE_API_URL", "http://plane-app-api.plane.svc.cluster.local:8000/api/v2").rstrip("/")
WORKSPACE = os.environ.get("PLANE_WORKSPACE", "personal")
TRIGGER = os.environ.get("PLANE_LABEL", "agent")
REVIEW_STATE = os.environ.get("PLANE_REVIEW_STATE", "In Review")
PARKED_STATE = os.environ.get("PLANE_PARKED_STATE", "Backlog")     # failed, no-change and dry-run items wait here; Backlog is not "unstarted", so the poller never re-takes them
START_STATE = os.environ.get("PLANE_START_STATE", "In Progress")
POLL = int(os.environ.get("PLANE_POLL", "60"))
halt = threading.Event()      # set by the worker on SIGTERM
FIELDS = "id,name,description_html,identifier,sequence_id,created_by_id,project_id,state_id,label_ids"


def api(method, path, data=None):
    key = open(KEY_FILE).read().strip()      # X-Api-Key, not a bearer token
    req = urllib.request.Request(API + path, data=None if data is None else json.dumps(data).encode(), method=method,
                                 headers={"Content-Type": "application/json", "X-Api-Key": key, "User-Agent": "puck"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r: body = r.read()
    except urllib.error.HTTPError as e: raise RuntimeError(f"Plane {method} {path.split('?')[0]}: HTTP {e.code} {e.read().decode(errors='replace')[:150]}")
    return json.loads(body) if body else {}


class _Text(HTMLParser):
    """Plane stores rich text as HTML. Keep what a person typed: paragraphs and list items become lines, code stays, a link shows its URL unless the text already is the URL."""
    def __init__(self): super().__init__(); self.out, self.href, self.text = [], None, []
    def handle_starttag(self, tag, attrs):
        if tag == "a": self.href, self.text = dict(attrs).get("href"), []
        elif tag == "li": self.out.append("- ")
        elif tag == "br": self.out.append("\n")
        elif tag == "pre": self.out.append("```\n")
    def handle_endtag(self, tag):
        if tag == "a":
            t = "".join(self.text); h = self.href or ""
            self.out.append(t if not h or t.strip().rstrip("/") == re.sub(r"^[a-z]+://", "", h).rstrip("/") or t.strip().rstrip("/") == h.rstrip("/") else f"{t} ({h})")
            self.href = None
        elif tag in ("p", "li", "h1", "h2", "h3", "h4", "div", "blockquote", "tr"): self.out.append("\n")
        elif tag == "pre": self.out.append("\n```\n")
    def handle_data(self, d): (self.text if self.href is not None else self.out).append(d)


def to_text(markup):
    p = _Text(); p.feed(markup or ""); p.close()
    return re.sub(r"\n{3,}", "\n\n", "".join(p.out)).strip()


def parse(item, viewer, services):
    key = item.get("identifier", "")
    if not re.fullmatch(r"[A-Z][A-Z0-9]+-\d+", key): return {"ignore": f"work item identifier {key!r} is not valid"}
    if item.get("created_by_id") != viewer: return {"ignore": f"{key} was not created by the API key's owner"}
    labels = [l.get("name", "") for l in item.get("labels") or []]
    repo = [l[5:] for l in labels if l.startswith("repo:")]
    if len(repo) != 1 or repo[0] not in services:
        return {"warn": f"I need exactly one label `repo:<name>` naming a configured repo (found {repo or 'none'}; known: {', '.join(sorted(services))}). Fix the label and move the work item back to Todo."}
    text = jira.clean(f"{item.get('name') or ''}\n\n{to_text(item.get('description_html'))}"); note = ""
    if len(text) > jira.MAX_INSTRUCTION: text, note = text[:jira.MAX_INSTRUCTION].rstrip(), "truncated"
    if len(text) < 10: return {"ignore": f"{key} has no usable title/description (under 10 characters)"}
    return {"event": {"service": repo[0], "ticket_key": key, "instruction": text, "dry_run": "dry-run" in labels,
                      "source": {"type": "plane", "key": f"{item['project_id']}/{item['id']}", "note": note}}}


def comment(ref, text): api("POST", f"/workspaces/{WORKSPACE}/projects/{ref[0]}/work-items/{ref[1]}/comments/", {"comment_html": "<p>" + html.escape(text[:4000]).replace("\n", "<br>") + "</p>"})


def move(ref, pick):
    """Move a work item to the first of its project's states for which pick(state) is true; no such state means no move."""
    states = api("GET", f"/workspaces/{WORKSPACE}/projects/{ref[0]}/states/")["data"]
    s = next((s for s in states if pick(s)), None)
    if s: api("PATCH", f"/workspaces/{WORKSPACE}/projects/{ref[0]}/work-items/{ref[1]}/", {"state_id": s["id"]})
    return bool(s)


def poll_once():
    """Two workers may poll at once: `plane:seen:<id>` is claimed with SET NX before anything is queued, so a work item yields one job.
    The claim is released when the job ends (notify), so moving an item back to Todo runs it again."""
    import eda
    viewer = api("GET", "/users/me/")["id"]
    for project in api("GET", f"/workspaces/{WORKSPACE}/projects/")["data"]:
        items = api("GET", f"/workspaces/{WORKSPACE}/projects/{project['id']}/work-items/?state_group=unstarted&expand=labels&per_page=50&fields={FIELDS}")["data"]
        for item in items:
            item["project_id"] = project["id"]; iid = item["id"]; ref = (project["id"], iid)
            if not any(l.get("name") == TRIGGER for l in item.get("labels") or []): continue
            r = parse(item, viewer, set(eda.CATALOG))
            if "warn" in r:
                if eda.R.set(f"plane:warned:{iid}", "1", nx=True, ex=86400): comment(ref, r["warn"])     # one nudge a day, not one per poll
                continue
            if "event" not in r or not eda.R.set(f"plane:seen:{iid}", "1", nx=True, ex=7 * 86400): continue
            try: job = eda.canonical_job(r["event"], trusted=True)
            except ValueError as e: comment(ref, f"I could not queue this: {e}"); continue
            eda.enqueue(job)
            try: move(ref, lambda s: s["name"] == START_STATE); comment(ref, f"Picked up as job {job['id']} on {job['service']}. I will comment here with the result.")
            except Exception as e: eda.emit(job["id"], "queued", f"picked up, but could not update the Plane work item: {str(e)[:150]}", "warn")
        try: scan_skill_comments(viewer, project)
        except Exception as e: print("plane skill-comment scan failed:", str(e)[:200], flush=True)


SKILL = re.compile(r"^\s*/skill\b[ :]*(.*)", re.S | re.I)


def scan_skill_comments(viewer, project):
    """A comment `/skill <what it should have done>` (by the key's owner) on a work item that already ran: queue the skill feedback job and reply on the item.
    shortcut: lists the comments of every agent-labelled item that is started, backlog or done, once a poll; upgrade to the webhook when that list gets long."""
    import eda
    items = api("GET", f"/workspaces/{WORKSPACE}/projects/{project['id']}/work-items/?state_group__in=started,backlog,completed&expand=labels&per_page=50&fields=id,identifier,created_by_id,project_id")["data"]
    for item in items:
        if item.get("created_by_id") != viewer or not any(l.get("name") == TRIGGER for l in item.get("labels") or []): continue
        ref = (project["id"], item["id"])
        for c in api("GET", f"/workspaces/{WORKSPACE}/projects/{ref[0]}/work-items/{ref[1]}/comments/")["data"]:
            m = SKILL.match(c.get("comment_stripped") or to_text(c.get("comment_html")))
            if not m or c.get("created_by_id") != viewer or not eda.R.set(f"plane:skill:{c['id']}", "1", nx=True, ex=30 * 86400): continue
            comment(ref, eda.skill_from_comment("plane", f"{ref[0]}/{ref[1]}", m.group(1)))


def reply(job, text):
    """Post a comment on the work item a job came from (no state change). 'skipped' for jobs from another tracker."""
    src = job.get("source") or {}
    if src.get("type") != "plane" or not os.path.exists(KEY_FILE): return "skipped"
    try: comment(tuple(src["key"].split("/", 1)), text); return "commented"
    except Exception as e: return f"comment failed: {str(e)[:120]}"


def start():
    if not os.path.exists(KEY_FILE): return
    def loop():
        while not halt.is_set():     # a draining worker must not take new work: during a rollout it would run it with the old code
            try: poll_once()
            except Exception as e: print("plane poll failed:", str(e)[:200], flush=True)
            halt.wait(POLL)
    threading.Thread(target=loop, daemon=True).start()


def notify(job, status, detail=""):
    src = job.get("source") or {}
    if src.get("type") != "plane" or not os.path.exists(KEY_FILE): return "skipped"
    import eda
    try:
        ref = tuple(src["key"].split("/", 1))
        comment(ref, jira.outcome_text(job, status, detail))
        if status in ("published", "ci-failed", "ci-timeout"): move(ref, lambda s: s["name"] == REVIEW_STATE)
        elif status in ("failed", "no-change", "validated-dry-run"): move(ref, lambda s: s["name"] == PARKED_STATE)
        eda.R.delete(f"plane:seen:{ref[1]}")
        return "commented"
    except Exception as e:
        return f"comment failed: {str(e)[:120]}"
