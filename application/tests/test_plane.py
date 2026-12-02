"""Run in the gate image:  sh application/tests/run.sh
Plane adapter against a stub of the REST API: HTML to text, parse, poll_once (claim, move, comment, warn once), notify (outcome, In Review / Backlog, claim released)."""
import json, os, sys, tempfile, time, types
sys.modules["redis"] = types.SimpleNamespace(Redis=types.SimpleNamespace(from_url=lambda *a, **k: None))
cat = tempfile.mkdtemp() + "/c.json"
open(cat, "w").write(json.dumps({"svc": {"repo": "o/svc", "base_branch": "main", "allowed_paths": ["*"], "owner": "t", "lint": []}}))
os.environ["CATALOG"] = cat
key = tempfile.mkdtemp() + "/key"; open(key, "w").write("plane_api_x"); os.environ["PLANE_KEY_FILE"] = key

class FakeR:
    def __init__(self): self.h, self.keys, self.q = {}, {}, []
    def hset(self, k, key=None, value=None, mapping=None): self.h.setdefault(k, {}).update(mapping or {key: value})
    def hget(self, k, f): return self.h.get(k, {}).get(f)
    def hdel(self, k, *fs): [self.h.get(k, {}).pop(f, None) for f in fs]
    def set(self, k, v, nx=False, ex=None):
        if nx and k in self.keys: return None
        self.keys[k] = v; return True
    def delete(self, k): self.keys.pop(k, None)
    def zadd(self, *a, **k): pass
    def lpush(self, q, v): self.q.append(v)
    def rpush(self, *a): pass
import eda, plane
eda.R = FakeR()
def expect(c, w): print(("PASS " if c else "FAIL ") + w); return c

ok0 = all([
    expect(plane.to_text('<p>Add <a href="http://example.com/tier:" rel="x">example.com/tier:</a> infra, see <a href="https://a.io/docs">the docs</a>.</p><p>Second</p><ul><li>one</li><li>two</li></ul>') == "Add example.com/tier: infra, see the docs (https://a.io/docs).\nSecond\n- one\n- two", "to_text: autolinks restored, real links keep their URL, paragraphs and list items become lines"),
    expect(plane.to_text("<pre>a: 1\nb: 2</pre>").startswith("```\na: 1"), "to_text: code blocks stay fenced"),
    expect(plane.to_text(None) == "" and plane.to_text("plain &amp; simple") == "plain & simple", "to_text: empty and entities"),
])
ME, PROJ = "u1", "p1"; SVC = {"svc"}
def item(**kw):
    i = {"id": "w1", "identifier": "AGT-7", "name": "Bump the nginx image", "description_html": "<p>Move it to 1.27 in the chart.</p>", "created_by_id": ME, "project_id": PROJ,
         "labels": [{"name": "agent"}, {"name": "repo:svc"}]}
    i.update(kw); return i
labels = lambda *n: [{"name": x} for x in n]
r = plane.parse(item(), ME, SVC)["event"]
ok1 = all([
    expect(r["service"] == "svc" and r["ticket_key"] == "AGT-7" and r["dry_run"] is False and r["source"] == {"type": "plane", "key": "p1/w1", "note": ""}, "parse: valid item becomes an event, project/item ids in source.key"),
    expect(len(r["source"]["key"]) <= 120, "parse: source.key fits what the core keeps"),
    expect("ignore" in plane.parse(item(created_by_id="other"), ME, SVC), "parse: an item by another creator is ignored"),
    expect(all("warn" in plane.parse(item(labels=labels("agent", *l)), ME, SVC) for l in ([], ["repo:nope"], ["repo:svc", "repo:other"])), "parse: no, unknown or two repo labels warn"),
    expect(plane.parse(item(labels=labels("agent", "repo:svc", "dry-run")), ME, SVC)["event"]["dry_run"] is True, "parse: dry-run label"),
    expect(plane.parse(item(description_html="<p>" + "x" * 9000 + "</p>"), ME, SVC)["event"]["source"]["note"] == "truncated", "parse: truncated and noted"),
    expect("ignore" in plane.parse(item(identifier="bad"), ME, SVC), "parse: invalid identifier ignored"),
])

calls = []; todo = [item()]
STATES = [{"id": "s-back", "name": "Backlog", "group": "backlog"}, {"id": "s-todo", "name": "Todo", "group": "unstarted"}, {"id": "s-rev", "name": "In Review", "group": "started"},
          {"id": "s-prog", "name": "In Progress", "group": "started"}]
def api(method, path, data=None):
    calls.append((method, path.split("?")[0], data))
    if path == "/users/me/": return {"id": ME}
    if path.endswith("/projects/"): return {"data": [{"id": PROJ}]}
    if "/work-items/?" in path: return {"data": [dict(i) for i in todo]}
    if path.endswith("/states/"): return {"data": STATES}
    return {}
plane.api = api
def writes(): return [(m, p, d) for m, p, d in calls if m != "GET"]
plane.poll_once(); w = writes()
job = json.loads(eda.R.h[f"job:{eda.R.q[0]}"]["job"]) if eda.R.q else {}
ok2 = all([
    expect(len(eda.R.q) == 1 and job.get("service") == "svc" and job["source"]["key"] == "p1/w1", "poll: one job for the eligible item"),
    expect(("PATCH", "/workspaces/personal/projects/p1/work-items/w1/", {"state_id": "s-prog"}) in w, "poll: moved to In Progress by name, not In Review (also group started)"),
    expect(any(m == "POST" and "Picked up" in d["comment_html"] for m, _, d in w), "poll: a Picked up comment"),
])
n = len(w); plane.poll_once()
ok3 = expect(len(eda.R.q) == 1 and len(writes()) == n, "poll: a second poll queues nothing and writes nothing")
todo[:] = [item(id="w2", identifier="AGT-8", labels=labels("agent"))]; calls.clear()
plane.poll_once(); plane.poll_once()
ok4 = expect(len(eda.R.q) == 1 and len([1 for m, _, d in writes() if m == "POST" and "repo:" in d["comment_html"]]) == 1, "poll: the warn comment is posted once across two polls, nothing queued")
todo[:] = [item(id="w3", identifier="AGT-9", labels=labels("bug"))]; calls.clear(); plane.poll_once()
ok4b = expect(not writes() and len(eda.R.q) == 1, "poll: an item without the trigger label is left alone, silently")

calls.clear(); eda.R.keys["plane:seen:w1"] = "1"
res = plane.notify(job, "published", "https://x/pr/1"); w = writes()
ok5 = all([
    expect(res == "commented" and any("pr/1" in d["comment_html"] for m, _, d in w if m == "POST"), "notify: comment carries the outcome"),
    expect(("PATCH", "/workspaces/personal/projects/p1/work-items/w1/", {"state_id": "s-rev"}) in w, "notify: moved to In Review"),
    expect("plane:seen:w1" not in eda.R.keys, "notify: seen claim released so a re-Todo'd item runs again"),
])
calls.clear(); plane.notify(job, "failed", "boom <b>&"); w = writes()
ok6 = expect(any(d == {"state_id": "s-back"} for _, _, d in w) and any("&lt;b&gt;" in d["comment_html"] for m, _, d in w if m == "POST"), "notify: a failed job is parked in Backlog and the comment is HTML-escaped")
ok7 = expect(plane.notify({"source": {"type": "linear", "key": "X"}, "ticket_key": "X-1"}, "published", "") == "skipped", "notify: skipped for non-plane jobs")
STATES[:] = [s for s in STATES if s["name"] != "In Review"]; calls.clear(); plane.notify(job, "published", "u")
ok7b = expect(not any(m == "PATCH" for m, _, _ in calls), "notify: no In Review state in the project means no move, no error")
# /skill comments: only the key owner's, only on agent-labelled items that already ran, once per comment
comments = {"w1": [{"id": "c1", "comment_stripped": "/skill when a bump has a changelog, read it first", "created_by_id": ME}, {"id": "c2", "comment_stripped": "/skill from someone else", "created_by_id": "other"},
                   {"id": "c3", "comment_stripped": "thanks!", "created_by_id": ME}], "w9": [{"id": "c9", "comment_stripped": "/skill on an item I did not create", "created_by_id": ME}]}
def api2(method, path, data=None):
    calls.append((method, path.split("?")[0], data))
    if "/work-items/?" in path: return {"data": [{"id": "w1", "identifier": "AGT-7", "created_by_id": ME, "project_id": PROJ, "labels": [{"name": "agent"}]},
                                                  {"id": "w9", "identifier": "AGT-9", "created_by_id": "other", "project_id": PROJ, "labels": [{"name": "agent"}]},
                                                  {"id": "w8", "identifier": "AGT-8", "created_by_id": ME, "project_id": PROJ, "labels": [{"name": "bug"}]}]}
    if method == "GET" and path.endswith("/comments/"): return {"data": comments[path.split("/work-items/")[1].split("/")[0]]}
    return {}
plane.api = api2; seen = []; eda.skill_from_comment = lambda t, k, x: (seen.append((t, k, x)), "queued!")[1]
calls.clear(); plane.scan_skill_comments(ME, {"id": PROJ}); posts = [d["comment_html"] for m, _, d in writes() if m == "POST"]
ok7c = all([expect(seen == [("plane", "p1/w1", "when a bump has a changelog, read it first")], f"skill comment: only the owner's /skill on an agent item that is theirs is acted on: {seen}"),
            expect(posts == ["<p>queued!</p>"], "skill comment: the reply is posted on the work item")])
n = len(seen); plane.scan_skill_comments(ME, {"id": PROJ}); ok7d = expect(len(seen) == n, "skill comment: the same comment is never acted on twice")
plane.api = api
calls.clear(); ok7e = expect(plane.reply(job, "the draft PR is up") == "commented" and any("draft PR" in d["comment_html"] for m, _, d in writes() if m == "POST") and not any(m == "PATCH" for m, _, _ in calls), "reply: comments on the work item without changing its state")
ok7f = expect(plane.reply({"source": {"type": "linear", "key": "x"}}, "hi") == "skipped", "reply: skipped for another tracker's job")
plane.KEY_FILE = key + ".missing"
ok8 = expect(plane.notify(job, "published", "") == "skipped", "notify: skipped without a key file")
calls = []; plane.poll_once = lambda: calls.append(1); plane.POLL = 0.01; plane.halt.clear()
os.path.exists = (lambda orig: lambda p: True if p == plane.KEY_FILE else orig(p))(os.path.exists)
plane.start(); time.sleep(0.1); plane.halt.set(); time.sleep(0.1); n = len(calls); time.sleep(0.1)
ok9 = expect(n > 0 and len(calls) == n, "the poller stops polling once the worker is told to stop")
sys.exit(0 if all([ok0, ok1, ok2, ok3, ok4, ok4b, ok5, ok6, ok7, ok7b, ok7c, ok7d, ok7e, ok7f, ok8, ok9]) else 1)
