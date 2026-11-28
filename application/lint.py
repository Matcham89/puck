"""Deterministic autofix + lint for a changed tree. No LLM, no network state, no providers or backends needed.

run_all(root, changed, checks, autofix) -> (errors, fixed)
  autofix: formatters whose output is simply kept (terraform-fmt). They only touch the files that changed.
  checks:  linters that report; anything they report goes back to the agent as text.
Everything operates on the CHANGED files only, so a repo's old debt never blocks a small change.
"""
import os, re, subprocess

YAMLLINT = "{extends: default, rules: {line-length: disable, document-start: disable, new-line-at-end-of-file: disable, indentation: {spaces: 2, indent-sequences: consistent}, comments: {min-spaces-from-content: 1}, truthy: {check-keys: false}}}"
MAX_LINE = 240


def run(cmd, cwd, stdin=None, timeout=180):
    try:
        r = subprocess.run(cmd, cwd=cwd, input=stdin, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return 127, f"{cmd[0]}: tool is not installed in the gate image"
    except subprocess.TimeoutExpired:
        return 124, f"{cmd[0]}: timed out after {timeout}s"
    return r.returncode, (r.stdout + r.stderr).strip()


ANSI = re.compile(r"\x1b\[[0-9;]*m")
SCHEMA = re.compile(r"problem validating schema\. Check JSON formatting: jsonschema validation failed with '[^']*' - ")


def tidy(l):
    return SCHEMA.sub("schema error: ", ANSI.sub("", l)).replace("\u2577", "").replace("\u2575", "").replace("\u2502", "").strip()


def lines(tag, out):
    return [f"[{tag}] {tidy(l)[:MAX_LINE]}" for l in out.splitlines() if tidy(l)]


def ext(changed, *exts):
    return [f for f in changed if f.endswith(exts)]


def is_template(f):          # Go-templated chart files are not plain YAML
    return "/templates/" in "/" + f


def chart_dirs(root, changed):
    out = set()
    for f in changed:
        d = os.path.dirname(f)
        while True:
            if os.path.exists(os.path.join(root, d, "Chart.yaml")):
                out.add(d or "."); break
            if not d:
                break
            d = os.path.dirname(d)
    return sorted(out)


def k8s_manifests(root, changed):
    out = []
    for f in ext(changed, ".yaml", ".yml"):
        if is_template(f) or os.path.basename(f) in ("Chart.yaml", "values.yaml") or f.startswith(".github/"):
            continue
        try:
            text = open(os.path.join(root, f), errors="ignore").read()
        except OSError:
            continue
        if "apiVersion:" in text and "kind:" in text:
            out.append(f)
    return out


# ---------------------------------------------------------------- autofix
def fix_terraform_fmt(root, changed):
    """terraform fmt, one changed file at a time (a recursive run from the root could rewrite files nobody touched)."""
    fixed, errs = [], []
    for f in ext(changed, ".tf", ".tfvars"):
        rc, out = run(["terraform", "fmt", "-no-color", f], root)
        if rc:                # cannot be formatted: a syntax error, which only the agent can fix
            errs += lines("terraform-fmt", out)
        elif out.strip():     # fmt prints the name of each file it rewrote
            fixed.append(f)
    return fixed, errs


# ---------------------------------------------------------------- checks
def chk_json(root, changed):
    errs = []
    for f in ext(changed, ".json"):
        rc, out = run(["jq", "empty", f], root)
        if rc:
            errs += lines("json", f"{f}: {out}")
    return errs


def chk_yaml(root, changed):
    files = [f for f in ext(changed, ".yaml", ".yml") if not is_template(f)]
    if not files:
        return []
    rc, out = run(["yamllint", "-d", YAMLLINT, "-f", "parsable", *files], root)
    return lines("yaml", out) if rc else []


def chk_shell(root, changed):
    files = ext(changed, ".sh")
    if not files:
        return []
    rc, out = run(["shellcheck", "-S", "warning", "-f", "gcc", *files], root)
    return lines("shell", out) if rc else []


def chk_helm(root, changed):
    """helm lint only. No `helm template` (it cannot render library charts, and rendering is not linting) and no schema downloads."""
    errs = []
    for d in chart_dirs(root, changed):
        rc, out = run(["helm", "lint", "--strict", d], root)
        if rc:
            errs += lines(f"helm lint {d}", "\n".join(l for l in out.splitlines() if "ERROR" in l or "WARNING" in l or "failed" in l))
    return errs


def _kind(v):
    if isinstance(v, bool): return "boolean"
    if isinstance(v, (int, float)): return "number"
    return "string" if isinstance(v, str) else "map" if isinstance(v, dict) else "list"


def type_diffs(vals, defaults, path=""):
    """Keys a release sets whose type differs from the chart's own default. A null or empty-map default is free-form, so it never conflicts; a list or scalar does."""
    out = []
    for k, v in (vals or {}).items():
        if k not in (defaults or {}) or defaults[k] is None or v is None: continue
        d, here = defaults[k], f"{path}{k}"
        if _kind(d) != _kind(v) and not (d == {} and _kind(v) == "map"): out.append(f"{here}: chart default is a {_kind(d)}, the release sets a {_kind(v)}")
        elif isinstance(v, dict) and isinstance(d, dict): out += type_diffs(v, d, here + ".")
    return out


def _repos(root):
    """name -> spec of every HelmRepository in the tree."""
    repos = {}
    for d, _, fs in os.walk(root):
        if ".git" in d.split(os.sep): continue
        for f in fs:
            rel = os.path.relpath(os.path.join(d, f), root)
            if f.endswith((".yaml", ".yml")) and not is_template(rel):
                for x in _docs(root, rel):
                    if x.get("kind") == "HelmRepository": repos[(x.get("metadata") or {}).get("name")] = x.get("spec") or {}
    return repos


def _chart_args(repos, cs):
    """Chart reference arguments for helm (`<chart> --repo URL --version V` or an oci:// ref), or None when the release does not name a fetchable HelmRepository chart."""
    repo = repos.get((cs.get("sourceRef") or {}).get("name"))
    if not repo or not cs.get("chart") or not repo.get("url"): return None
    oci = repo["url"].startswith("oci://")
    args = [f"{repo['url'].rstrip('/')}/{cs['chart']}" if oci else cs["chart"]] + ([] if oci else ["--repo", repo["url"]])
    return args + (["--version", str(cs["version"])] if cs.get("version") else [])


def chk_helmvalues(root, changed):
    """A HelmRelease whose values have a different type than the chart's own default for that key (renders fine, then ignores or misuses the setting).
    The chart's values.yaml (helm show values) is the source of truth. shortcut: a chart that cannot be fetched is skipped, not failed; upgrade if that hides real misses."""
    import yaml
    repos, errs = _repos(root), []
    for f in ext(changed, ".yaml", ".yml"):
        if is_template(f): continue
        for x in _docs(root, f):
            if x.get("kind") != "HelmRelease": continue
            spec = x.get("spec") or {}; cs = (spec.get("chart") or {}).get("spec") or {}; vals = spec.get("values")
            args = _chart_args(repos, cs)
            if not vals or not args: continue
            rc, out = run(["helm", "show", "values", *args], root, timeout=90)
            if rc: continue
            try: defaults = yaml.safe_load(out) or {}
            except yaml.YAMLError: continue
            errs += lines("helm-values", "\n".join(f"{f}: {cs['chart']} {cs.get('version', '')}: values.{m}" for m in type_diffs(vals, defaults)))
    return errs


def render_diff(root, changed, base, cap=3500, limit=3):
    """Verification evidence for the PR: for each changed HelmRelease, `helm template` before and after the change and a diff of the two renderings.
    Reviewing rendered output beats reading YAML. Best effort: a chart that cannot be fetched or rendered is left out, never an error."""
    import difflib, tempfile, yaml
    repos, out = _repos(root), []
    for f in ext(changed, ".yaml", ".yml"):
        if len(out) >= limit or is_template(f) or base.get(f) is None: continue
        old = {(x.get("metadata") or {}).get("name"): x for x in (d for d in yaml.safe_load_all(base[f].decode(errors="replace")) if isinstance(d, dict)) if x.get("kind") == "HelmRelease"} if base.get(f) else {}
        for x in _docs(root, f):
            name = (x.get("metadata") or {}).get("name")
            if x.get("kind") != "HelmRelease" or name not in old: continue
            cs = ((x.get("spec") or {}).get("chart") or {}).get("spec") or {}; ocs = ((old[name].get("spec") or {}).get("chart") or {}).get("spec") or {}
            ours, theirs = _chart_args(repos, cs), _chart_args(repos, ocs)
            if not ours or not theirs: continue
            def render(args, spec):
                with tempfile.NamedTemporaryFile("w", suffix=".yaml") as v:
                    yaml.safe_dump(spec.get("values") or {}, v); v.flush()
                    rc, text = run(["helm", "template", name, *args, "-f", v.name], root, timeout=120)
                return None if rc else text
            a, b = render(theirs, old[name].get("spec") or {}), render(ours, x.get("spec") or {})
            if a is None or b is None: continue
            d = "\n".join(l for l in difflib.unified_diff(a.splitlines(), b.splitlines(), "before", "after", n=2, lineterm="") if not l.startswith(("---", "+++")))
            out.append(f"#### {f} ({name}): `helm template` before and after\n" + (f"```diff\n{d[:cap]}{'...' if len(d) > cap else ''}\n```" if d else "No difference in the rendered manifests."))
    return "\n\n".join(out)


def _docs(root, f):
    import yaml
    try: return [d for d in yaml.safe_load_all(open(os.path.join(root, f), errors="ignore")) if isinstance(d, dict)]
    except (OSError, yaml.YAMLError): return []


def chk_flux(root, changed):
    """Flux and Kustomize layout, checked on the changed files only: a Flux Kustomization's `spec.path` is a directory in this repo and its `dependsOn` names a Kustomization
    that exists; a kustomization.yaml lists only files and directories that exist (a removal that leaves a reference behind, or a new app wired to nothing)."""
    errs, names = [], None
    for f in ext(changed, ".yaml", ".yml"):
        if is_template(f) or f.startswith(".github/"): continue
        for d in _docs(root, f):
            api, kind, spec = str(d.get("apiVersion", "")), d.get("kind"), d.get("spec") or {}
            if kind == "Kustomization" and api.startswith("kustomize.toolkit.fluxcd.io"):
                path = spec.get("path")
                if isinstance(path, str) and path.startswith("./") and (spec.get("sourceRef") or {}).get("kind", "GitRepository") == "GitRepository" and not os.path.isdir(os.path.join(root, path)):
                    errs.append(f"[flux] {f}: spec.path {path} is not a directory in this repo; create it in the same change or leave this Kustomization out")
                deps = [x.get("name") for x in spec.get("dependsOn") or [] if isinstance(x, dict)]
                if deps and names is None:
                    names = {(x.get("metadata") or {}).get("name") for g in (os.path.join(dp, fn) for dp, _, fs in os.walk(root) if ".git" not in dp.split(os.sep) for fn in fs if fn.endswith((".yaml", ".yml"))) for x in _docs(root, os.path.relpath(g, root)) if x.get("kind") == "Kustomization"}
                errs += [f"[flux] {f}: dependsOn {n!r} matches no Kustomization in this repo" for n in deps if names is not None and n not in names]
            elif kind == "Kustomization" and api.startswith("kustomize.config.k8s.io"):
                for ref in list(d.get("resources") or []) + list(d.get("components") or []):
                    if isinstance(ref, str) and not re.match(r"[a-z]+://|git@", ref) and not os.path.exists(os.path.normpath(os.path.join(root, os.path.dirname(f), ref))):
                        errs.append(f"[flux] {f}: lists {ref!r}, which does not exist")
    return errs


def chk_kubernetes(root, changed):
    files = k8s_manifests(root, changed)
    if not files:
        return []
    rc, out = run(["kubeconform", "-strict", "-ignore-missing-schemas", "-summary", *files], root)
    return lines("kubernetes", out) if rc else []


def chk_terraform(root, changed):
    """fmt is already applied by autofix; this catches files it could not format and anything left unformatted."""
    files = ext(changed, ".tf", ".tfvars")
    if not files:
        return []
    rc, out = run(["terraform", "fmt", "-check", "-diff", "-no-color", *files], root)
    return lines("terraform", out) if rc else []


def chk_tflint(root, changed):
    errs = []
    for d in sorted({os.path.dirname(f) or "." for f in ext(changed, ".tf")}):
        rc, out = run(["tflint", "--chdir", d, "--minimum-failure-severity=error", "--format=compact", "--no-color"], root)
        if rc:
            errs += lines(f"tflint {d}", out)
    return errs


AUTOFIX = {"terraform-fmt": fix_terraform_fmt}
CHECKS = {"json": chk_json, "yaml": chk_yaml, "shell": chk_shell, "helm": chk_helm, "helm-values": chk_helmvalues, "flux": chk_flux,
          "kubernetes": chk_kubernetes, "terraform": chk_terraform, "tflint": chk_tflint}


# Anti-cheating gates, deterministic like the linters: the agent may not silence a check, weaken a test or commit a credential to get to green.
SUPPRESS = re.compile(r"#\s*(noqa|nosec|shellcheck\s+disable|yamllint\s+disable|tflint-ignore)|//\s*(nolint|eslint-disable)|@pytest\.mark\.(skip|xfail)|\.skip\(|\bt\.Skip\(|@Disabled|@Ignore|\bxit\(|\bxdescribe\(", re.I)
ASSERTION = re.compile(r"\bassert|\bexpect\(|\.should|\brequire\.|\bt\.(Error|Fatal)", re.I)
TESTFILE = re.compile(r"(^|/)(tests?|__tests__|spec)/|(_test|\.test|\.spec)\.[a-z]+$|(^|/)test_[^/]*$")
SECRETS = (("AWS access key", re.compile(r"AKIA[0-9A-Z]{16}")), ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
           ("GitHub token", re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,}")), ("Slack token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
           ("hardcoded credential", re.compile(r"(password|passwd|secret|token|api[_-]?key)[\"']?\s*[:=]\s*[\"'](?![^\"']*(\$\{|var\.|<|\{\{|example|changeme|xxx))[^\"'\s]{16,}[\"']", re.I)))


TFEXEC = re.compile(r'^\s*data\s+"external"|^\s*provisioner\s+"(local|remote)-exec"|source\s*=\s*"hashicorp/external"')   # code that runs during plan/apply with the pipeline's credentials


def guard(name, old, new):
    """Checks on one changed file; old is None for a new file. Only lines the agent added or removed count, so old debt never blocks.
    shortcut: line-set diff, not a real diff, so a moved line is invisible; upgrade if that ever hides a tampering."""
    if b"\0" in new:
        return []
    n = new.decode(errors="replace").splitlines(); o = old.decode(errors="replace").splitlines() if old is not None else []
    added = [l for l in n if l not in set(o)]; removed = [l for l in o if l not in set(n)]
    rs = {l.strip() for l in removed if l.strip()}; moved = [l for l in added if l.strip() and l.strip() in rs]
    reindent = [f"[guard] {name}: {len(moved)} lines differ from the original only in indentation (e.g. {moved[0].strip()[:50]!r}); restore the original indentation and change only the lines the task needs"] if len(moved) >= 6 else []
    out = reindent + [f"[guard] {name}: adds a check suppression ({l.strip()[:80]}); fix the finding instead of silencing it" for l in added if SUPPRESS.search(l)][:3]
    if name.endswith((".tf", ".tf.json")):
        out += [f"[guard] {name}: adds code that runs during plan/apply ({l.strip()[:60]}): `external` data sources and local/remote-exec provisioners are not allowed" for l in added if TFEXEC.search(l)][:3]
    out += [f"[guard] {name}: looks like a committed secret ({k}); credentials never go in a repo" for l in added for k, rx in SECRETS if rx.search(l)][:3]
    if old is not None and TESTFILE.search(name):
        out += [f"[guard] {name}: removes an assertion ({l.strip()[:80]}); an existing test may not be weakened" for l in removed if ASSERTION.search(l)][:3]
    return out


YAML_FINDING = re.compile(r"^\[yaml\] (.+?):(\d+):\d+: ")


def drop_old_debt(errs, root, base):
    """A yamllint finding on a line the agent did not add or change is the repo's old debt: it must not block a small change (nor tempt a whole-file reindent).
    base maps a changed file to its original bytes (None for a new file). Findings on added lines, new files and every other check stay."""
    out = []
    for e in errs:
        m = YAML_FINDING.match(e); old = base.get(m.group(1)) if m else None
        if old is not None:
            try: line = open(os.path.join(root, m.group(1)), errors="replace").read().splitlines()[int(m.group(2)) - 1]
            except (OSError, IndexError): line = None
            if line is not None and line in set(old.decode(errors="replace").splitlines()): continue
        out.append(e)
    return out


def run_all(root, changed, checks, autofix, base=None):
    errs, fixed = [], []
    for name in autofix:
        if name not in AUTOFIX:
            errs.append(f"[config] unknown autofix {name!r}"); continue
        f, e = AUTOFIX[name](root, changed); fixed += f; errs += e
    for name in checks:
        if name == "playbook":                     # repo-specific, handled by the gate (playbook-check.sh)
            continue
        if name not in CHECKS:
            errs.append(f"[config] unknown check {name!r}"); continue
        errs += CHECKS[name](root, changed)
    errs = drop_old_debt(errs, root, base or {})
    seen, uniq = set(), []
    for e in errs:                      # the same finding from fmt, validate-style and tflint should appear once
        k = e.split("] ", 1)[-1]
        if k not in seen:
            seen.add(k); uniq.append(e)
    return uniq, fixed
