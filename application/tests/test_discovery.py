"""Run in the gate image like the other tests. Discovery (git grep on the ticket's words) and the discovery check."""
import os, subprocess, sys, tempfile, types
sys.modules["redis"] = types.SimpleNamespace(Redis=types.SimpleNamespace(from_url=lambda *a, **k: None))
cat = tempfile.mkdtemp() + "/c.json"; open(cat, "w").write("{}"); os.environ["CATALOG"] = cat
import eda
ok = True
def check(c, w):
    global ok; print(("PASS " if c else "FAIL ") + w); ok = ok and c
r = tempfile.mkdtemp(); g = lambda *a: subprocess.run(["git", "-C", r, *a], check=True, capture_output=True)
g("init", "-q"); g("config", "user.email", "a@b"); g("config", "user.name", "a")
def put(path, text): os.makedirs(os.path.dirname(f"{r}/{path}"), exist_ok=True); open(f"{r}/{path}", "w").write(text)
for i in range(24): put(f"apps/app{i}/helmrelease.yaml", f"kind: HelmRelease\nname: app{i}\nchart: common\n")   # 'helmrelease'/'chart'-style words are everywhere
put("apps/grafana/helmrelease.yaml", "kind: HelmRelease\nname: grafana\nmemory: 512Mi\n"); put("apps/grafana/kustomization.yaml", "resources: [helmrelease.yaml]\n")
put("docs/notes.md", "grafana is our dashboards tool\n")
g("add", "-A"); g("commit", "-qm", "i")
ranked, missing = eda.discovery(r, "Grafana keeps getting OOM killed. Raise the memory limit of grafana and of the zorblax service.")
paths = [f for f, _ in ranked]
check(paths[0] == "apps/grafana/helmrelease.yaml" and "apps/grafana/kustomization.yaml" in paths, f"files naming the subject rank first: {paths[:3]}")
check(not any(p.startswith("apps/app") for p in paths), "words that appear in most files carry no signal")
check(missing == ["zorblax"], f"only a name-like subject found nowhere is reported as missing: {missing}")
check(eda.discovery(r, "Update the metalb chart please")[1] == ["metalb"], "a typo'd chart name shows up as not found")
cands = ["apps/grafana/helmrelease.yaml", "docs/notes.md"]
check(eda.discovery_check(cands, ["apps/grafana/helmrelease.yaml"]) == "", "a change on a candidate raises nothing")
check(eda.discovery_check(cands, ["apps/grafana/kustomization.yaml"]) == "", "a change beside a candidate raises nothing")
check("not among" in eda.discovery_check(cands, ["apps/loki/helmrelease.yaml"]), "a change nowhere near the candidates is flagged for the reviewer")
check(eda.discovery_check([], ["a.yaml"]) == "" and eda.discovery_check(cands, []) == "", "no candidates or no files: nothing to say")
sys.exit(0 if ok else 1)
