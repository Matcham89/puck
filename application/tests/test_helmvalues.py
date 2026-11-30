"""Run in the gate image like the other tests. The Helm values type check: a value of a different type than the chart's own default is reported."""
import sys, lint
ok = True
def check(c, w):
    global ok; print(("PASS " if c else "FAIL ") + w); ok = ok and c
d = {"apiKey": "", "replicas": 1, "image": {"tag": "v1"}, "extraArgs": [], "config": {}, "unset": None, "tls": False}
check(lint.type_diffs({"apiKey": {"valueFrom": {"secretKeyRef": {}}}}, d) == ["apiKey: chart default is a string, the release sets a map"], "a map where the chart has a string (the qdrant apiKey case)")
check(lint.type_diffs({"replicas": 3, "image": {"tag": "v2"}, "extraArgs": ["a"], "config": {"x": {"y": 1}}, "unset": {"a": 1}, "new": 1}, d) == [], "same types, free-form maps, null defaults and unknown keys pass")
check(lint.type_diffs({"image": {"tag": 2}}, d) == ["image.tag: chart default is a string, the release sets a number"], "nested mismatch is reported with its path")
check(lint.type_diffs({"tls": "true"}, d) != [], "a quoted boolean is a mismatch")
import os, tempfile
root = tempfile.mkdtemp()
def put(path, text): os.makedirs(os.path.dirname(f"{root}/{path}"), exist_ok=True); open(f"{root}/{path}", "w").write(text)
KS = "apiVersion: kustomize.toolkit.fluxcd.io/v1\nkind: Kustomization\nmetadata: {name: %s}\nspec:\n  path: %s\n  sourceRef: {kind: GitRepository, name: flux-system}\n%s"
put("base/app/x.yaml", "a: 1\n"); put("apps/good/ks.yaml", KS % ("good", "./base/app", "  dependsOn: [{name: good}]\n"))
put("apps/bad/ks.yaml", KS % ("bad", "./base/nope", "  dependsOn: [{name: ghost}]\n"))
put("apps/kustomization.yaml", "apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources:\n  - ./good/ks.yaml\n  - ./gone/ks.yaml\n  - https://example.com/x.yaml\n")
e = lint.chk_flux(root, ["apps/good/ks.yaml", "apps/bad/ks.yaml", "apps/kustomization.yaml"]); t = "\n".join(e)
check("spec.path ./base/nope" in t and "'ghost'" in t and "'./gone/ks.yaml'" in t, f"missing path, dependsOn and kustomization resource are reported: {e}")
check("good" not in t.replace("./good/ks.yaml", "") and "https" not in t, "valid references and remote resources are not reported")
import yaml
HR = "apiVersion: helm.toolkit.fluxcd.io/v2\nkind: HelmRelease\nmetadata: {name: web}\nspec:\n  chart: {spec: {chart: web, version: 1.0.0, sourceRef: {kind: HelmRepository, name: repo}}}\n  values: {replicas: %d}\n"
put("hr/repo.yaml", "kind: HelmRepository\nmetadata: {name: repo}\nspec: {url: https://example.com/charts}\n"); put("hr/release.yaml", HR % 2)
def fake_run(cmd, cwd, stdin=None, timeout=180):
    vals = yaml.safe_load(open(cmd[cmd.index("-f") + 1])); return 0, f"kind: Deployment\nspec:\n  replicas: {vals['replicas']}\n"
real = lint.run; lint.run = fake_run
ev = lint.render_diff(root, ["hr/release.yaml"], {"hr/release.yaml": (HR % 1).encode()})
nodiff = lint.render_diff(root, ["hr/release.yaml"], {"hr/release.yaml": (HR % 2).encode()})
lint.run = real
check("-  replicas: 1" in ev and "+  replicas: 2" in ev and "web" in ev, f"the rendered before/after diff shows the change: {ev[:120]!r}")
check("No difference" in nodiff, "an unchanged render says so")
check(lint.render_diff(root, ["hr/repo.yaml"], {"hr/repo.yaml": b"x: 1"}) == "", "a file with no HelmRelease gives no evidence")
sys.exit(0 if ok else 1)
