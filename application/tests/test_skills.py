"""Run in the gate image like the other tests. skills.py: the rules shared by the gate and `./skill`, and the commands that scaffold, list and check."""
import io, os, sys, tempfile, contextlib
import skills
ok = True
def check(c, w):
    global ok; print(("PASS " if c else "FAIL ") + w); ok = ok and c
root = tempfile.mkdtemp()
def put(path, text): os.makedirs(os.path.dirname(f"{root}/{path}"), exist_ok=True); open(f"{root}/{path}", "w").write(text)
GOOD = "---\nname: fix-thing\ndescription: Use when asked to fix a thing in any repo.\n---\n1. Look first.\n2. Then change it.\n"
put("agent/skills/fix-thing/SKILL.md", GOOD); put("agent/cards/stuck.md", "# Stuck\nTry twice, then stop.\n")
e, w = skills.check(root); check(e == [] and w == [], f"a well-formed skill and card pass: {e} {w}")
def errs_for(text, name="fix-thing", names=()):
    put(f"agent/skills/{name}/SKILL.md", text); return skills.check(root, [f"agent/skills/{name}/SKILL.md"], names, total=False)
e, _ = errs_for("1. no frontmatter\n"); check(any("frontmatter" in x for x in e), "no frontmatter block is an error")
e, _ = errs_for(GOOD.replace("name: fix-thing", "name: other")); check(any("must equal the folder name" in x for x in e), "name that differs from the folder is an error")
e, _ = errs_for(GOOD.replace("description: Use when asked to fix a thing in any repo.", "description:")); check(any("description` is empty" in x for x in e), "empty description is an error")
e, _ = errs_for(GOOD.replace("Use when asked to fix a thing in any repo.", "x" * 600)); check(any("at most 500" in x for x in e), "a description over 500 characters is an error")
e, w = errs_for(GOOD.replace("Use when asked to fix a thing in any repo.", "Fixes things")); check(not e and any("does not say when" in x for x in w), "a description with no 'when' is only a warning")
e, w = errs_for(GOOD.replace("---\n1.", "owner: x\n---\n1.")); check(not e and any("ignored" in x for x in w), "unknown frontmatter keys are only a warning")
e, _ = errs_for(GOOD + "3. See SRE-123 for the story.\n"); check(any("SRE-123" in x for x in e), "a ticket key is an error")
e, _ = errs_for(GOOD + "3. job abcdef012345 did it.\n"); check(any("abcdef012345" in x for x in e), "a job id is an error")
e, _ = errs_for(GOOD + "3. Works for acme/payments too.\n", names={"acme/payments"}); check(any("acme/payments" in x for x in e), "another target repo's name is an error")
e, _ = errs_for(GOOD + "".join(f"{i}. step\n" for i in range(3, 50))); check(any("at most 40" in x for x in e), "more than 40 lines is an error")
e, _ = errs_for(GOOD + "x" * 9000 + "\n"); check(any("characters" in x for x in e), "over 8000 characters is an error")
e, _ = errs_for(GOOD + "3. TODO: finish this\n"); check(any("TODO" in x for x in e), "template placeholders are an error")
put("agent/cards/long.md", "# Long\n" + "line\n" * 20); e, _ = skills.check(root, ["agent/cards/long.md"], total=False); check(any("at most 15" in x for x in e), "a card over 15 lines is an error")
put("agent/skills/fix-thing/SKILL.md", GOOD); put("agent/skills/big/SKILL.md", GOOD.replace("fix-thing", "big")); put("agent/big.txt", "x" * 49000)
e, _ = skills.check(root, []); check(any("80%" in x for x in e), "the whole folder over 80% of the cap is an error")
os.remove(f"{root}/agent/big.txt"); os.remove(f"{root}/agent/cards/long.md")

def run(cmd, *args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err): rc = cmd(root, list(args))
    return rc, out.getvalue() + err.getvalue()
rc, out = run(skills.cmd_new, "drop-widget", "Use when asked to drop a widget."); p = f"{root}/agent/skills/drop-widget/SKILL.md"
check(rc == 0 and os.path.exists(p) and "name: drop-widget" in open(p).read() and "similar skills exist" not in out, f"new scaffolds a skill: {out.strip()[:80]}")
rc, out = run(skills.cmd_check, "drop-widget"); check(rc == 1 and "TODO" in out, "a fresh scaffold fails check until the TODOs are replaced")
rc, out = run(skills.cmd_new, "drop-widget", "again"); check(rc == 1 and "already exists" in out, "new refuses to overwrite")
rc, out = run(skills.cmd_new, "Bad Name", "x"); check(rc == 2 and "kebab-case" in out, "new refuses a name that is not kebab-case")
rc, out = run(skills.cmd_new, "fix-other-thing", "Use when ..."); check(rc == 0 and "similar skills exist (fix-thing" in out, "new points at a similar existing skill before you duplicate it")
rc, out = run(skills.cmd_list); check(rc == 0 and "fix-thing" in out and "agent/cards/stuck" in out and "Use when asked to fix a thing" in out, "list shows skills and cards with when-to-use")
rc, out = run(skills.cmd_check, "nope"); check(rc == 2 and "unknown" in out, "check on an unknown name says so")
rc, out = run(skills.cmd_check, "fix-thing"); check(rc == 0 and "0 error(s)" in out, "check on a good skill passes")
sys.exit(0 if ok else 1)
