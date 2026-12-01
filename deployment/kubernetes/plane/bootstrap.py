#!/usr/bin/env python3
"""First-run setup of a fresh self-hosted Plane, repeatable and safe to rerun. Run once Flux has reconciled the plane Kustomization (flux get kustomizations):
  python3 deployment/kubernetes/plane/bootstrap.py
Creates (each only if missing): the instance admin, a workspace, a project with the trigger labels (`agent`, `repo:<service>` for every catalog service, `dry-run`) and an
`In Review` state, and an API key written to secrets/plane_api_key (never printed). The admin password is generated into secrets/plane_admin_password.
Then run deployment/kubernetes/app/install.sh so the worker mounts the key (Plane polling starts when the plane-api secret exists).
Uses a kubectl port-forward to the Plane API for the duration; the setup endpoints need a browser-style session (CSRF cookie), the work-item API needs only the key."""
import http.cookiejar, json, os, secrets, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../.."))
CTX, NS, PORT = "kind-event-driven-ai", "plane", int(os.environ.get("PLANE_LOCAL_PORT", "8000"))
EMAIL, WORKSPACE, PROJECT, IDENT = os.environ.get("PLANE_ADMIN_EMAIL", "admin@plane.local"), os.environ.get("PLANE_WORKSPACE", "personal"), "Agent Work", "AGT"
ORIGIN = os.environ.get("PLANE_ORIGIN", "http://localhost:8090")   # the origin Plane trusts (values.yaml licenseDomain)
B = f"http://127.0.0.1:{PORT}"; V2 = f"{B}/api/v2/workspaces/{WORKSPACE}"
PW_FILE, KEY_FILE = f"{ROOT}/secrets/plane_admin_password", f"{ROOT}/secrets/plane_api_key"


def private_write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True); fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f: f.write(text)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None


jar = http.cookiejar.CookieJar()
session = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), NoRedirect)


def web(path, data=None, form=False, method=None):
    """A browser-style call: CSRF token from the cookie jar, trusted Origin. Returns (status, parsed body or text)."""
    t = json.load(session.open(B + "/auth/get-csrf-token/", timeout=30))["csrf_token"]
    h = {"X-CSRFToken": t, "Origin": ORIGIN, "Referer": ORIGIN + "/"}; body = None
    if data is not None:
        if form: body = urllib.parse.urlencode(dict(data, csrfmiddlewaretoken=t)).encode(); h["Content-Type"] = "application/x-www-form-urlencoded"
        else: body = json.dumps(data).encode(); h["Content-Type"] = "application/json"
    try: r = session.open(urllib.request.Request(B + path, body, h, method=method or ("POST" if body else "GET")), timeout=60); code, raw = r.status, r.read()
    except urllib.error.HTTPError as e: code, raw = e.code, e.read()
    try: return code, json.loads(raw) if raw else None
    except ValueError: return code, raw.decode(errors="replace")[:200]


def v2(method, path, data=None, key=None):
    req = urllib.request.Request(V2 + path, None if data is None else json.dumps(data).encode(), {"X-Api-Key": key, "Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r: raw = r.read(); return r.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as e: return e.code, e.read().decode(errors="replace")[:200]


def services():
    cat = os.path.join(ROOT, "deployment/kubernetes/app/catalog.json")
    return sorted(json.load(open(cat))) if os.path.exists(cat) else []


def main():
    pf = subprocess.Popen(["kubectl", "--context", CTX, "-n", NS, "port-forward", "svc/plane-app-api", f"{PORT}:8000"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(30):
            try: urllib.request.urlopen(B + "/api/instances/", timeout=3); break
            except Exception: time.sleep(1)
        else: sys.exit("the Plane API did not answer on the port-forward; has Flux finished the plane Kustomization?")
        if not os.path.exists(PW_FILE): private_write(PW_FILE, secrets.token_urlsafe(18))
        pw = open(PW_FILE).read()
        setup = web("/api/instances/")[1]
        if not (setup.get("instance") or {}).get("is_setup_done"):
            web("/api/instances/admins/sign-up/", {"email": EMAIL, "password": pw, "first_name": "Puck", "last_name": "Admin", "company_name": "personal", "is_telemetry_enabled": "False"}, form=True)
            print("instance admin created")
        web("/auth/sign-in/", {"email": EMAIL, "password": pw, "next_path": ""}, form=True)
        if web("/api/users/me/")[0] != 200: sys.exit("could not sign in as the admin; if Plane was set up by hand, set PLANE_ADMIN_EMAIL and put its password in secrets/plane_admin_password")
        c, _ = web("/api/workspaces/", {"name": WORKSPACE.capitalize(), "slug": WORKSPACE, "organization_size": "Just myself"})
        print("workspace created" if c == 201 else f"workspace exists ({c})")
        key = open(KEY_FILE).read().strip() if os.path.exists(KEY_FILE) else ""
        if not key or v2("GET", "/projects/", key=key)[0] != 200:
            c, tok = web("/api/users/api-tokens/", {"label": f"puck-{int(time.time())}", "description": "puck ticket adapter"})
            if c != 201: sys.exit(f"could not create an API key ({c})")
            private_write(KEY_FILE, tok["token"]); key = tok["token"]; print("API key written to secrets/plane_api_key")
        projects = v2("GET", "/projects/", key=key)[1]["data"]
        proj = next((p for p in projects if p["identifier"] == IDENT), None)
        if not proj:
            c, d = web(f"/api/workspaces/{WORKSPACE}/projects/", {"name": PROJECT, "identifier": IDENT, "network": 2}); proj = d if c == 201 else sys.exit(f"could not create the project ({c}: {d})")
            print(f"project {IDENT} created")
        P = proj["id"]
        have = {l["name"] for l in v2("GET", f"/projects/{P}/labels/", key=key)[1]["data"]}
        for name in ["agent", "dry-run"] + [f"repo:{s}" for s in services()]:
            if name not in have: v2("POST", f"/projects/{P}/labels/", {"name": name}, key); print("label", name)
        states = {s["name"] for s in v2("GET", f"/projects/{P}/states/", key=key)[1]["data"]}
        if "In Review" not in states:
            c, d = v2("POST", f"/projects/{P}/states/", {"name": "In Review", "group": "started", "color": "#f59e0b"}, key); print("state In Review", c)
        print(f"ready: workspace {WORKSPACE!r}, project {IDENT}. Next: sh deployment/kubernetes/app/install.sh (mounts the key into the worker).")
    finally: pf.terminate()


if __name__ == "__main__": main()
