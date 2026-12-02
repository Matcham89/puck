"""Skills and cards, in one place: the rules for them, and the commands a person uses to add or change one.

The gate (eda.lesson_check) and the `./skill` command call the same `check`, so a skill that passes on your laptop passes the gate, and the gate never has a rule you cannot see.

  ./skill list                       what the agent has, one line each
  ./skill new <name> "<when to use>" scaffold agent/skills/<name>/SKILL.md
  ./skill edit <name>                open it in $EDITOR, then check it
  ./skill check [name...]            the gate's rules, on everything or on the named skills
  ./skill publish                    branch, commit (-s), push and open a draft PR; live once you merge it

Layout (see agent/README.md): agent/AGENTS.md (the rules), agent/cards/<name>.md (short situational rules), agent/skills/<name>/SKILL.md (a procedure for one kind of task).
"""
import glob, json, os, re, subprocess, sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
KNOWLEDGE_CAP, FILE_CAP = 60000, 8000          # what the gate loads in total, and per file; it cuts anything longer
LINES = {"card": 15, "skill": 40}
DESCRIPTION_MAX = 500
NAME = re.compile(r"[a-z][a-z0-9]*(-[a-z0-9]+)*")
LESSON_ID = re.compile(r"\b[A-Z][A-Z0-9]+-\d+\b|\b[a-f0-9]{12}\b")     # ticket keys and job ids: one run's story, not a lesson
TEMPLATE = """---
name: {name}
description: {description}
---
1. TODO: what to look at first, and what makes this kind of task different from a plain edit.
2. TODO: the steps, in order, as rules a run can follow without this conversation.
3. TODO: how to know it is done, and what PR.md must say.
"""


def kind(path):
    return "card" if path.startswith("agent/cards/") else "skill"


def frontmatter(text):
    """{'name': ..., 'description': ...} from the block between the first two `---` lines, or None when there is no such block (no YAML library needed: two flat keys)."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---": return None
    try: end = lines[1:].index("---") + 1
    except ValueError: return None
    out = {}
    for l in lines[1:end]:
        if ":" in l and not l.startswith((" ", "\t")): k, v = l.split(":", 1); out[k.strip()] = v.strip()
    return out


def discover(root):
    """Every card and skill file under agent/, as paths relative to root."""
    rel = lambda ps: sorted(os.path.relpath(p, root) for p in ps)
    return rel(glob.glob(f"{root}/agent/cards/*.md")) + rel(glob.glob(f"{root}/agent/skills/*/SKILL.md"))


def check(root, files=None, names=(), total=True):
    """(errors, warnings) for the given files (default: all). A person fixes errors before publishing; the gate refuses a learning job that has any.
    names: target repo names (catalog keys and OWNER/REPO) that a lesson must not mention. total: also check the size of the whole agent/ folder."""
    errs, warns = [], []
    for f in files if files is not None else discover(root):
        text = open(f"{root}/{f}", errors="replace").read(); n = len(text.splitlines()); k = kind(f)
        if n > LINES[k]: errs.append(f"[lesson] {f}: {n} lines; a {k} is at most {LINES[k]}. Say it shorter, or split the idea.")
        if k == "skill" and len(text) > FILE_CAP: errs.append(f"[lesson] {f}: {len(text)} characters; the gate cuts a skill at {FILE_CAP}.")
        if m := LESSON_ID.search(text): errs.append(f"[lesson] {f}: mentions {m.group()!r}; a lesson is general, with no ticket key or job id.")
        for name in sorted(names):
            if re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", text, re.I): errs.append(f"[lesson] {f}: names the target repo {name!r}; a lesson must help on other repos too."); break
        if re.search(r"^\s*\d+[b]?\.\s*TODO\b|\bTODO:", text, re.M): errs.append(f"[lesson] {f}: still has TODO placeholders from the template.")
        if f.endswith("/SKILL.md"):
            fm, want = frontmatter(text), os.path.basename(os.path.dirname(f))
            if fm is None: errs.append(f"[skill] {f}: must start with a `---` frontmatter block holding `name` and `description`.")
            else:
                if fm.get("name") != want: errs.append(f"[skill] {f}: `name: {fm.get('name')}` must equal the folder name {want!r}.")
                d = fm.get("description", "")
                if not d: errs.append(f"[skill] {f}: `description` is empty; it is the trigger that makes a run pick this skill.")
                elif len(d) > DESCRIPTION_MAX: errs.append(f"[skill] {f}: `description` is {len(d)} characters (at most {DESCRIPTION_MAX}); say when to use it, briefly.")
                elif not re.search(r"\b(use|when|for)\b", d, re.I): warns.append(f"{f}: the description does not say when to use the skill (start with \"Use when ...\").")
                extra = set(fm) - {"name", "description"}
                if extra: warns.append(f"{f}: frontmatter keys {sorted(extra)} are ignored; only name and description are read.")
            if not NAME.fullmatch(want): errs.append(f"[skill] {f}: the folder name must be lowercase kebab-case.")
    if total:
        size = sum(len(open(p, errors="replace").read()) for p in glob.glob(f"{root}/agent/**/*", recursive=True) if os.path.isfile(p))
        if size > KNOWLEDGE_CAP * 0.8: errs.append(f"[lesson] agent/ holds {size} characters, over 80% of the {KNOWLEDGE_CAP} the gate loads: consolidate existing cards and skills before adding more.")
    return errs, warns


# ---------------------------------------------------------------- the commands a person runs
def local_names(root):
    """Other target repos named in the local catalog (git-ignored), so `check` applies the gate's no-repo-names rule; none known means that rule is skipped."""
    p = f"{root}/deployment/kubernetes/app/catalog.json"
    if not os.path.exists(p): return set()
    cat = json.load(open(p)); own = next((k for k, v in cat.items() if v.get("knowledge")), None)
    return {n for k, v in cat.items() if k != own for n in (k, v["repo"])}


def rows(root):
    out = []
    for f in discover(root):
        text = open(f"{root}/{f}", errors="replace").read(); fm = frontmatter(text) or {}
        out.append((f"agent/cards/{os.path.basename(f)[:-3]}" if kind(f) == "card" else fm.get("name") or os.path.basename(os.path.dirname(f)), kind(f), len(text.splitlines()),
                    fm.get("description") or (text.splitlines() or [""])[0].lstrip("# ")))
    return out


def cmd_list(root, args):
    print(f"{'NAME':32} {'KIND':6} {'LINES':>5}  WHEN")
    for n, k, l, d in rows(root): print(f"{n:32} {k:6} {l:>5}  {d[:90]}")
    return 0


def cmd_new(root, args):
    if len(args) < 2: print('usage: ./skill new <name> "<when to use it: what it does, key use case first>"', file=sys.stderr); return 2
    name, description = args[0], " ".join(args[1:]).strip()
    if not NAME.fullmatch(name): print(f"{name!r}: use lowercase kebab-case, e.g. remove-gitops-app", file=sys.stderr); return 2
    path = f"{root}/agent/skills/{name}/SKILL.md"
    if os.path.exists(path): print(f"agent/skills/{name} already exists: `./skill edit {name}`", file=sys.stderr); return 1
    similar = [n for n, k, _, d in rows(root) if k == "skill" and (set(name.split("-")) & set(n.split("-")) - {"change", "add", "remove", "the", "a", "of"})]
    if similar: print(f"note: similar skills exist ({', '.join(similar)}); update one with `./skill edit <name>` instead if it covers the same kind of task.")
    os.makedirs(os.path.dirname(path)); open(path, "w").write(TEMPLATE.format(name=name, description=description))
    print(f"created agent/skills/{name}/SKILL.md. Replace the TODO lines, then `./skill check {name}` and `./skill publish`.")
    return 0


def resolve(root, name):
    for f in (f"agent/skills/{name}/SKILL.md", f"agent/cards/{name}.md"):
        if os.path.exists(f"{root}/{f}"): return f
    return None


def cmd_check(root, args):
    files = None
    if args:
        files = [resolve(root, n) for n in args]
        if None in files: print(f"unknown: {[n for n, f in zip(args, files) if f is None]}; see `./skill list`", file=sys.stderr); return 2
    names = local_names(root); errs, warns = check(root, files, names)
    for w in warns: print("warning:", w)
    for e in errs: print(e)
    print(f"{len(errs)} error(s), {len(warns)} warning(s)" + ("" if names else "; no local catalog, so the no-repo-names rule was not applied"))
    return 1 if errs else 0


def cmd_edit(root, args):
    if not args or not (f := resolve(root, args[0])): print("usage: ./skill edit <name>   (see `./skill list`)", file=sys.stderr); return 2
    subprocess.run([os.environ.get("EDITOR", "vi"), f"{root}/{f}"])
    return cmd_check(root, [args[0]])


def git(root, *a, check_=True):
    return subprocess.run(["git", "-C", root, *a], capture_output=True, text=True, check=check_).stdout.strip()


def cmd_publish(root, args):
    """Branch, commit and open a draft PR with only what changed under agent/. The gate reads agent/ from the base branch on every job, so it is live the moment you merge."""
    changed = [l[3:] for l in git(root, "status", "--porcelain", "-uall", "--", "agent").splitlines()]
    if not changed: print("nothing changed under agent/"); return 1
    errs, warns = check(root, names=local_names(root))
    if errs: print("\n".join(errs)); print("fix these first (`./skill check`)"); return 1
    skills = sorted({p.split("/")[2] for p in changed if p.startswith("agent/skills/")} | {os.path.basename(p)[:-3] for p in changed if p.startswith("agent/cards/")})
    new = any(l.startswith("??") or l.startswith("A") for l in git(root, "status", "--porcelain", "-uall", "--", "agent").splitlines())
    title = f"{'feat' if new else 'fix'}(skills): {'add' if new else 'update'} {', '.join(skills) or 'agent rules'}"
    branch = "skill/" + "-".join(skills)[:50] if skills else "skill/agent-rules"
    git(root, "checkout", "-B", branch); git(root, "add", "agent"); git(root, "commit", "-s", "-q", "-m", title)
    git(root, "push", "-q", "-u", "origin", branch)
    body = "Changed by hand with `./skill`; the gate's skill checks pass (`./skill check`).\n\n" + "\n".join(f"- {p}" for p in changed) + "\n\nLive for the next run once merged: the gate reads `agent/` from the base branch on every job."
    r = subprocess.run(["gh", "pr", "create", "--draft", "--title", title, "--body", body], cwd=root, capture_output=True, text=True)
    print(r.stdout.strip() or r.stderr.strip()); return r.returncode


COMMANDS = {"list": cmd_list, "new": cmd_new, "check": cmd_check, "edit": cmd_edit, "publish": cmd_publish}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in COMMANDS: print(__doc__.split("Layout")[0].strip(), file=sys.stderr); return 2
    return COMMANDS[argv[0]](ROOT, argv[1:])


if __name__ == "__main__": sys.exit(main())
