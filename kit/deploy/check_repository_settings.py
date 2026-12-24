#!/usr/bin/env python3
"""Check, live, the repository settings this deployment's authority depends on. Read only.

    GITHUB_TOKEN=<token able to read the repository's settings> python3 -I -B kit/deploy/check_repository_settings.py [REPO_DIR]

The trusted migration gate and the Human Gate's merge protect a deployment only if its GitHub repository is set up
for it. Nothing in the repository can enforce that, so this script reads the settings through the GitHub API, for the
repository and branch named in deploy/AUTHORITY.json, and compares them with what the gate relies on:
  1. branch protection on the protected branch exists;
  2. its required status checks include every check in authority_basis.required_checks, each bound to the GitHub
     Actions app (app_id 15368), so another app cannot report a check of the same name;
  3. branches must be up to date before merging (strict), because the trusted gate compares with the PR's base;
  4. a pull request is required, administrators are included (enforce_admins), force pushes and deletion are off;
  5. release immutability is enabled (the envelope transition log is anchored in immutable releases);
  6. GitHub Actions permissions and the pull_request_target allowance for .github/workflows/migration-gate-trusted.yml
     (needed since GitHub blocks pull_request_target by default in public repositories).
Anything that cannot be read (no token, no permission, an endpoint not exposed) is UNVERIFIED, never PASS.
Check 6's pull_request_target allowance has no API endpoint known to this script: it is always reported UNVERIFIED,
with where to look in the GitHub settings.
Exit 0 = every check PASS; 1 = any FAIL; 3 = no FAIL but something UNVERIFIED; 2 = could not run.
"""
import json
import os
import sys
import urllib.error
import urllib.request

ACTIONS_APP_ID = 15368
API = "https://api.github.com"


def get(path, token):
    req = urllib.request.Request(API + path, headers={"Accept": "application/vnd.github+json",
                                                      "X-GitHub-Api-Version": "2022-11-28",
                                                      **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode() or "null")
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read().decode() or "null")
        except ValueError:
            body = None
        return e.code, body
    except Exception as e:  # network, proxy, TLS
        return None, {"message": f"{type(e).__name__}: {e}"}


def main(argv):
    repo_dir = os.path.abspath(argv[1] if len(argv) > 1 else os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))))
    try:
        a = json.load(open(os.path.join(repo_dir, "deploy", "AUTHORITY.json"), encoding="utf-8"))
        basis = a["authority_basis"]
        slug, branch, required = basis["repository"], basis["protected_branch"], list(basis["required_checks"])
    except Exception as e:
        print(f"SETTINGS CHECK: could not read deploy/AUTHORITY.json: {type(e).__name__}: {e}")
        return 2
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    res = []

    def put(state, n, msg):
        res.append((state, n, msg))

    def unreadable(n, what, code, body):
        why = (body or {}).get("message") if isinstance(body, dict) else None
        put("UNVERIFIED", n, f"{what}: not readable (HTTP {code}{': ' + why if why else ''})"
            + ("" if token else "; no GITHUB_TOKEN given"))

    code, p = get(f"/repos/{slug}/branches/{branch}/protection", token)
    if code == 404 and token:
        put("FAIL", 1, f"{slug}@{branch} has no branch protection (HTTP 404)")
    elif code != 200 or not isinstance(p, dict):
        for n, what in ((1, "branch protection"), (2, "required checks"), (3, "strict"), (4, "PR / admins / force push")):
            unreadable(n, what, code, p)
    else:
        put("PASS", 1, f"{slug}@{branch} is protected")
        rsc = p.get("required_status_checks") or {}
        bound = {c.get("context"): c.get("app_id") for c in rsc.get("checks") or []}
        missing = [c for c in required if c not in (rsc.get("contexts") or [])]
        unbound = [c for c in required if c in bound and bound[c] != ACTIONS_APP_ID]
        if missing:
            put("FAIL", 2, f"required checks missing from branch protection: {missing}")
        elif unbound:
            put("FAIL", 2, f"required checks not bound to the GitHub Actions app ({ACTIONS_APP_ID}): {unbound}")
        else:
            put("PASS", 2, f"required checks {required} present, each bound to the GitHub Actions app")
        put("PASS" if rsc.get("strict") is True else "FAIL", 3,
            "branches must be up to date before merging" + ("" if rsc.get("strict") is True else ": strict is off"))
        bad = []
        if not p.get("required_pull_request_reviews"):
            bad.append("pull request not required")
        if not (p.get("enforce_admins") or {}).get("enabled"):
            bad.append("administrators not included (enforce_admins off)")
        if (p.get("allow_force_pushes") or {}).get("enabled"):
            bad.append("force pushes allowed")
        if (p.get("allow_deletions") or {}).get("enabled"):
            bad.append("branch deletion allowed")
        put("FAIL" if bad else "PASS", 4, "; ".join(bad) if bad else
            "pull request required, administrators included, no force pushes, no deletion")

    code, im = get(f"/repos/{slug}/immutable-releases", token)
    if code == 200 and isinstance(im, dict) and "enabled" in im:
        put("PASS" if im.get("enabled") is True else "FAIL", 5,
            "release immutability " + ("enabled" if im.get("enabled") else "disabled"))
    else:
        unreadable(5, "release immutability", code, im)

    code, ap = get(f"/repos/{slug}/actions/permissions", token)
    if code == 200 and isinstance(ap, dict):
        put("PASS" if ap.get("enabled") is True else "FAIL", 6,
            f"GitHub Actions {'enabled' if ap.get('enabled') else 'disabled'} (allowed_actions: {ap.get('allowed_actions')})")
    else:
        unreadable(6, "GitHub Actions permissions", code, ap)
    put("UNVERIFIED", 6, "pull_request_target allowance for .github/workflows/migration-gate-trusted.yml: no API "
                         "endpoint known to this script. Check Settings → Actions → General (policy for "
                         "pull_request_target) by hand; a PR's trusted-gate run failing at startup is the symptom")

    for state, n, msg in res:
        print(f"{state:<11} {n}  {msg}")
    f = sum(1 for s, _, _ in res if s == "FAIL")
    u = sum(1 for s, _, _ in res if s == "UNVERIFIED")
    verdict = "FAIL" if f else ("INCOMPLETE" if u else "PASS")
    print(f"SETTINGS CHECK ({slug}@{branch}): {verdict} — {f} failed, {u} unverified (not counted as passing)")
    return 1 if f else (3 if u else 0)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
