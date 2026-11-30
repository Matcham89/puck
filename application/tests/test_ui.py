"""Run in the gate image:  docker run --rm -v $PWD/application/tests:/t --entrypoint python3 -e PYTHONPATH=/app <image> /t/test_ui.py
Renders every UI page against an in-memory Redis: content, escaping, service filter, retry rules, htmx refresh. The UI only tracks jobs and their logs; it has no submit form, no ticket text and no queue panel."""
import io, json, os, sys, tempfile, time, types
sys.modules["redis"] = types.SimpleNamespace(Redis=types.SimpleNamespace(from_url=lambda *a, **k: None))
cat = tempfile.mkdtemp() + "/c.json"
open(cat, "w").write(json.dumps({"my-service": {"repo": "OWNER/REPO", "base_branch": "main", "allowed_paths": ["plugins/"], "owner": "t", "lint": ["json"]},
                       "other-service": {"repo": "OWNER/OTHER", "base_branch": "main", "allowed_paths": ["x/"], "owner": "t", "lint": ["json"]}}))
os.environ["CATALOG"] = cat

class FakeR:
    def __init__(self): self.h, self.l, self.z = {}, {}, {}
    def hset(self, k, key=None, value=None, mapping=None): self.h.setdefault(k, {}).update(mapping or {key: value})
    def hget(self, k, f): return self.h.get(k, {}).get(f)
    def hgetall(self, k): return dict(self.h.get(k, {}))
    def hdel(self, k, *fs): [self.h.get(k, {}).pop(f, None) for f in fs]
    def zadd(self, k, m): self.z.setdefault(k, {}).update(m)
    def zrevrange(self, k, a, b): return [x for x, _ in sorted(self.z.get(k, {}).items(), key=lambda i: -i[1])][a:b + 1]
    def lpush(self, k, v): self.l.setdefault(k, []).insert(0, v)
    def rpush(self, k, v): self.l.setdefault(k, []).append(v)
    def lrange(self, k, a, b): return self.l.get(k, [])[a:(None if b == -1 else b + 1)]
    def llen(self, k): return len(self.l.get(k, []))
    def set(self, k, v, nx=False, ex=None):
        if nx and k in self.h.setdefault("_keys", {}): return None
        self.h["_keys"][k] = v; return True
import eda, ui
eda.R = FakeR()

class H:                                     # just enough of BaseHTTPRequestHandler
    def __init__(self, path, body=b"", ctype=""):
        self.path = path; self.headers = {"Content-Length": str(len(body)), "Content-Type": ctype}; self.rfile = io.BytesIO(body); self.wfile = io.BytesIO()
        self.code = None; self.out_headers = {}
    def send_response(self, c): self.code = c
    def send_header(self, k, v): self.out_headers[k] = v
    def end_headers(self): pass
    @property
    def body(self): return self.wfile.getvalue().decode()
    class _Hdr(dict):
        def get(self, k, d=None): return super().get(k, d)

def get(path):
    h = H(path); h.headers = H._Hdr(h.headers); assert ui.handle_get(h), path; return h
def unhandled(path):                         # a path the UI does not serve: handle_get returns False so eda.py answers 404
    h = H(path); h.headers = H._Hdr(h.headers); return ui.handle_get(h) is False
def post(path, form):
    from urllib.parse import urlencode
    b = urlencode(form).encode(); h = H(path, b, "application/x-www-form-urlencoded"); h.headers = H._Hdr(h.headers); assert ui.handle_post(h), path; return h

ok = True
def check(c, w):
    global ok; print(("PASS " if c else "FAIL ") + w); ok = ok and c

h = get("/"); check(h.code == 200 and "No jobs yet." in h.body and 'action="/ui/jobs"' not in h.body and "<textarea" not in h.body, "index renders an empty job list and has no submit form")
job = eda.canonical_job({"service": "my-service", "instruction": "Add a skill about <script>alert(1)</script> rollouts", "ticket_key": "SRE-5", "dry_run": True})
eda.enqueue(job); jid = job["id"]
job2 = eda.canonical_job({"service": "other-service", "instruction": "Tidy the other repo readme"}); eda.enqueue(job2); jid2 = job2["id"]
check(eda.R.llen("jobs") == 2 and eda.job_view(jid)["dry_run"] is True, "jobs created through intake are queued")
h = get("/"); check(h.code == 200 and f"/ui/jobs/{jid}" in h.body and f"/ui/jobs/{jid2}" in h.body, "index lists every job with its link")
check("ticket" not in h.body.lower() and "SRE-5" not in h.body, "the index shows no ticket text")
# repo filter: ?service= is validated against the catalog
check('<option value="">All</option>' in h.body and '<option value="my-service">my-service (OWNER/REPO)</option>' in h.body and '<option value="other-service">other-service (OWNER/OTHER)</option>' in h.body, "the repo dropdown offers All plus every catalog service")
h = get("/?service=my-service"); check(f"/ui/jobs/{jid}" in h.body and f"/ui/jobs/{jid2}" not in h.body, "filtering by a service lists only that service's jobs")
check('<option value="my-service" selected>' in h.body and 'hx-get="/ui/jobs?service=my-service"' in h.body, "the dropdown keeps the selection and the live refresh keeps the filter")
h = get("/ui/jobs?service=other-service"); check(f"/ui/jobs/{jid2}" in h.body and f"/ui/jobs/{jid}" not in h.body, "the polled job list honours the filter")
h = get("/ui/jobs?service=nope"); check(f"/ui/jobs/{jid}" in h.body and f"/ui/jobs/{jid2}" in h.body, "an unknown service in the list fragment is ignored: every job shows")
h = get("/?service=%3Cscript%3Ealert(1)%3C/script%3E"); check(h.code == 200 and "<script>alert(1)" not in h.body and f"/ui/jobs/{jid}" in h.body and "selected" not in h.body, "a hostile service value is ignored, not echoed, and selects nothing")
h = get("/?service=my-service&service=nope"); check(f"/ui/jobs/{jid}" in h.body and f"/ui/jobs/{jid2}" not in h.body, "with a repeated parameter the first one wins")
h = get("/?service="); check(f"/ui/jobs/{jid}" in h.body and f"/ui/jobs/{jid2}" in h.body, "an empty service means All")
h = get(f"/ui/jobs/{jid}")
check(h.code == 200 and "<script>alert(1)</script>" not in h.body and "&lt;script&gt;" in h.body, "instruction text is HTML-escaped (no script injection)")
check("ticket" not in h.body.lower(), "the job page shows no ticket label")
check('hx-get="/ui/jobs/%s/events?live=1"' % jid in h.body and eda.job_view(jid)["branch"].startswith("SRE-5/") and eda.job_view(jid)["branch"] in h.body, "a queued job polls its events and shows the runtime-owned branch")
eda.setf(jid, status="running", stage="agent", attempts="1"); eda.emit(jid, "agent", "attempt 1/3: fresh session")
eda.R.rpush(f"subs:{jid}", json.dumps({"t": "10:00:01", "ok": False, "msg": "[shell] walk.sh:3:1: SC2164"}))
eda.R.rpush(f"subs:{jid}", json.dumps({"t": "10:00:09", "ok": True, "msg": "checks passed"}))
h = get(f"/ui/jobs/{jid}")
check('class="stage cur">agent' in h.body and "FAIL" in h.body and "PASS" in h.body and "SC2164" in h.body, "stage chip, validator FAIL then PASS and the report are shown")
h = get(f"/ui/jobs/{jid}/events?live=1"); check("HX-Refresh" not in h.out_headers and "attempt 1/3" in h.body, "events fragment while running: content, no refresh")
eda.setf(jid, status="validated-dry-run", stage="done")
h = get(f"/ui/jobs/{jid}/events?live=1"); check(h.out_headers.get("HX-Refresh") == "true", "when the job finishes the live fragment asks htmx to reload the page")
eda.setf(jid, pr_url="https://github.com/OWNER/REPO/pull/7")
h = get("/ui/jobs"); check("validated (dry run)" in h.body and "pull/7" in h.body and "SRE-5" not in h.body and "ticket" not in h.body.lower(), "job list shows the friendly status and PR link, no ticket")
h = get(f"/ui/jobs/{jid}"); check("Draft PR" in h.body and "pull/7" in h.body and "Retry" not in h.body, "job page links the draft PR; a finished job has no Retry")
# retry rules: the button lives on the failed job's own page, never on the index
h = post(f"/ui/jobs/{jid}/retry", {}); check(eda.job_view(jid)["status"] == "validated-dry-run" and eda.R.llen("jobs") == 2, "retry on a non-failed job does nothing")
eda.setf(jid, status="failed", error="boom", last_error="[shell] x")
h = get(f"/ui/jobs/{jid}"); check("boom" in h.body and f'action="/ui/jobs/{jid}/retry"' in h.body and "Retry" in h.body, "a failed job's page shows the error and a Retry button")
for path in ("/", "/ui/jobs", f"/?service=my-service"):
    h = get(path); check("Retry" not in h.body and "boom" not in h.body and "Failed" not in h.body and "/retry" not in h.body, f"no failed/retry panel on {path}")
check(unhandled("/ui/queue"), "the queue panel route is gone")
h = post(f"/ui/jobs/{jid}/retry", {}); v = eda.job_view(jid)
check(v["status"] == "queued" and v["retry"] == "1" and eda.R.llen("jobs") == 3, "retry on a failed job requeues it and flags the retry")
check(get("/ui/jobs/aaaaaaaaaaaa").code == 404, "unknown job is a 404")
h = H("/ui/jobs"); h.headers = H._Hdr(h.headers); check(ui.handle_post(h) is False and eda.R.llen("jobs") == 3, "POST /ui/jobs (the removed submit form) is not handled and queues nothing")
h = post("/ui/jobs/aaaaaaaaaaaa/retry", {}); check(h.code == 404, "retrying an unknown job is a 404")
# feedback: from a disappointing job to a skill-change draft PR
FB = "When asked to remove an app it should also delete the files, not only the references to them."
def feedback(jid_, text): h = post(f"/ui/jobs/{jid_}/feedback", {"text": text}); return h
done = eda.canonical_job({"service": "my-service", "instruction": "Remove the qdrant app " + "x" * 3000, "ticket_key": "SRE-9"}); eda.enqueue(done); did = done["id"]
eda.setf(did, status="running"); h = get(f"/ui/jobs/{did}"); check("Teach the agent" not in h.body, "no feedback form while the job is running")
eda.setf(did, status="published", pr="Remove qdrant\n\nRemoved the references only.", files=json.dumps(["a.yaml"])); eda.emit(did, "validate", "independent review (round 1): concerns: the diff shows no file deletions", "warn")
h = get(f"/ui/jobs/{did}"); check("Teach the agent" in h.body and f'action="/ui/jobs/{did}/feedback"' in h.body and "Propose a skill change" in h.body, "a finished job offers the feedback form")
n = eda.R.llen("jobs"); h = feedback(did, "too short"); check(h.code == 400 and "sentence" in h.body and eda.R.llen("jobs") == n, "feedback too short is refused with a message, nothing queued")
h = feedback(did, FB); check(h.code == 400 and "knowledge repo" in h.body and eda.R.llen("jobs") == n, "no knowledge repo configured: a clear message, nothing queued")
eda.CATALOG["knowledge-repo"] = {"repo": "OWNER/puck", "base_branch": "main", "allowed_paths": ["agent/skills/", "agent/cards/"], "owner": "t", "lint": ["json"], "autofix": [], "knowledge": True}
eda.setf(did, status="running"); h = feedback(did, FB); check(h.code == 400 and "still running" in h.body, "feedback on a running job is refused")
eda.setf(did, status="published")
h = feedback(did, FB); lj = eda.R.hget(f"job:{did}", "feedback_job")
check(h.code == 303 and h.out_headers["Location"] == f"/ui/jobs/{lj}" and eda.R.llen("jobs") == n + 1, "valid feedback queues one learning job and redirects to it")
L = eda.job_view(lj); ins = L["instruction"]
check(L["branch"].startswith("skill-from-feedback-when-asked-to-"), f"the branch is named from the feedback, not from boilerplate: {L['branch']}")
check(L["service"] == "knowledge-repo" and L["source"]["type"] == "learning" and L["source"]["from"] == did, "the learning job runs on the knowledge repo with a learning source")
check(FB in ins and "Remove the qdrant app" in ins and "Removed the references only" in ins and "no file deletions" in ins and "agent/skills/" in ins and len(ins) <= 4000, "it carries the person's words, the ticket, what the agent said, what the reviewer flagged, and stays within the size cap")
h = get(f"/ui/jobs/{did}"); check(f"/ui/jobs/{lj}" in h.body and "Feedback queued" in h.body, "the original job page links the feedback job")
h = feedback(did, FB); check(h.code == 400 and "already queued" in h.body and eda.R.llen("jobs") == n + 1, "the same feedback twice queues nothing")
eda.setf(lj, status="published"); h = get(f"/ui/jobs/{lj}"); check("Teach the agent" not in h.body, "a learning job offers no feedback form")
h = feedback(lj, FB + " again"); check(h.code == 400 and "learning job" in h.body, "feedback on a learning job is refused")
check(feedback("aaaaaaaaaaaa", FB).code == 400, "feedback on an unknown job is refused")
pj = eda.canonical_job({"service": "my-service", "instruction": "Update the plane thing please", "ticket_key": "AGT-1"}); pj["source"] = {"type": "plane", "key": "p1/w1", "note": ""}; eda.enqueue(pj)
check("no finished job" in eda.skill_from_comment("plane", "p1/zzz", FB), "a /skill comment on a ticket that never ran says so")
eda.setf(pj["id"], status="running"); check("still running" in eda.skill_from_comment("plane", "p1/w1", FB), "a /skill comment on a running job is told to wait")
eda.setf(pj["id"], status="published"); r = eda.skill_from_comment("plane", "p1/w1", FB + " Also for plane.")
check("Skill change queued" in r and eda.R.hget(f"job:{pj['id']}", "feedback_job") and "I will post the draft PR here" in r, "a /skill comment queues the same feedback job and tells the ticket")
check("already queued" in eda.skill_from_comment("plane", "p1/w1", FB + " Also for plane."), "the same /skill comment twice is not queued twice")
sys.exit(0 if ok else 1)
