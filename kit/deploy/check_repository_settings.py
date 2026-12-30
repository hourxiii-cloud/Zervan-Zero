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
  7. only the principal account in authority_basis.principal (compared by its immutable account id) holds write,
     maintain or admin access, so no other account can make a merge;
  8. the most recent merged pull requests into the protected branch were merged by the principal: the approval
     evidence. GitHub cannot show whether a merge was made by the Human Gate in person or by an agent holding the
     principal's credentials; that is reported UNVERIFIED every run.
  9. no pull-request bypass allowances (users, teams or apps that may skip the protections);
 10. no active repository ruleset with bypass actors;
  7a GitHub App installations with write access: not enumerable with a user token, always UNVERIFIED.
The mandatory gates (gate, trusted-gate, verify, envelope-state, deploy-inversions, package-fire) are always among the checks required in 2,
whatever the record lists.
Branch names are URL-encoded. A 404 counts as "no protection" only when GitHub says the branch is not protected;
any other 404 (for example a token that cannot see the settings) is UNVERIFIED.
Anything that cannot be read (no token, no permission, an endpoint not exposed) is UNVERIFIED, never PASS.
Check 6's pull_request_target allowance has no API endpoint known to this script: it is always reported UNVERIFIED,
with where to look in the GitHub settings.
Exit 0 = every check PASS; 1 = any FAIL; 3 = no FAIL but something UNVERIFIED; 2 = could not run.
"""
import fnmatch
import glob
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

ACTIONS_APP_ID = 15368
MANDATORY_CHECKS = ("gate", "trusted-gate", "verify", "envelope-state", "deploy-inversions", "package-fire")   # envelope-state: Human Gate ruling 2026-12-24 (option A); deploy-inversions: Human Gate decision 2026-12-24 (PR-09); package-fire: Human Gate ruling HG-2026-12-25-F1; gate: Human Gate decision 2026-12-30 (option C)          # the gates every deployment must require
GITHUB_OWNED = ("actions", "github")      # owners covered by "Allow actions created by GitHub"
RULESET_PAGES = 10                        # rulesets are read 100 per page, up to this many pages
USES = re.compile(r"^\s*(?:-\s*)?uses:\s*[\"']?([^\s\"'#]+)", re.M)


def workflow_refs(repo_dir):
    """Every action or reusable workflow the repository's workflows reference (owner/repo[/path]@ref), from
    .github/workflows/*.yml|*.yaml (Seat B B-PR08-R6, Sourcery #8). Local (./) references are always allowed and are
    left out; docker:// images are kept, and no allowlist rule here proves them. None when no workflow can be read."""
    paths = sorted(glob.glob(os.path.join(repo_dir, ".github", "workflows", "*.yml")) +
                   glob.glob(os.path.join(repo_dir, ".github", "workflows", "*.yaml")))
    if not paths:
        return None
    refs = set()
    for p in paths:
        try:
            body = open(p, encoding="utf-8").read()
        except (OSError, UnicodeDecodeError):
            return None
        refs.update(r for r in USES.findall(body) if not r.startswith("./"))
    return sorted(refs)


def allowed_by(ref, sel):
    """True when the selected-actions allowlist SEL allows REF, False when it does not, None when only the verified-
    creator rule could allow it (which creators are verified is not known here). A pattern is matched against the
    whole reference, ref included: actions/checkout@v3 does not allow actions/checkout@v4."""
    if ref.startswith("docker://"):
        return None
    owner = ref.split("/", 1)[0]
    if sel.get("github_owned_allowed") is True and owner in GITHUB_OWNED:
        return True
    if any(isinstance(pt, str) and fnmatch.fnmatchcase(ref, pt) for pt in sel.get("patterns_allowed") or []):
        return True
    return None if sel.get("verified_allowed") is True else False
WRITE_ROLES = {"admin", "maintain", "write", "push"}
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

    required = list(dict.fromkeys(list(MANDATORY_CHECKS) + required))    # the mandatory gates are always checked
    qb = urllib.parse.quote(branch, safe="")
    code, p = get(f"/repos/{slug}/branches/{qb}/protection", token)
    if code == 404 and isinstance(p, dict) and "not protected" in str(p.get("message", "")).lower():
        put("FAIL", 1, f"{slug}@{branch} has no branch protection (GitHub: {p.get('message')})")
        for n, what in ((2, "required checks"), (3, "strict"), (4, "PR / admins / force push"), (9, "bypass allowances")):
            put("FAIL", n, f"{what}: the branch has no protection, so none is enforced")
    elif code != 200 or not isinstance(p, dict):
        for n, what in ((1, "branch protection"), (2, "required checks"), (3, "strict"), (4, "PR / admins / force push")):
            unreadable(n, what, code, p)
    else:
        put("PASS", 1, f"{slug}@{branch} is protected")
        rsc = p.get("required_status_checks") or {}
        missing = [c for c in required if c not in (rsc.get("contexts") or [])]
        if missing:
            put("FAIL", 2, f"required checks missing from branch protection: {missing}")
        elif not isinstance(rsc.get("checks"), list):
            put("UNVERIFIED", 2, f"required checks {required} present, but the API gave no per-check app binding")
        else:
            entries = {}
            for c in rsc["checks"]:
                if isinstance(c, dict):
                    entries.setdefault(c.get("context"), []).append(c.get("app_id"))
            # Positive evidence for every required check (Seat B B-PR08-03): exactly one entry, bound to Actions.
            bad = [f"{c}: {('no binding entry' if c not in entries else f'bound to {entries[c]}')}" for c in required
                   if entries.get(c) != [ACTIONS_APP_ID]]
            if bad:
                put("FAIL", 2, f"required checks without positive binding to the GitHub Actions app ({ACTIONS_APP_ID}): "
                               + "; ".join(bad))
            else:
                put("PASS", 2, f"required checks {required} present; each has one binding entry, to the GitHub "
                               f"Actions app ({ACTIONS_APP_ID})")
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
        rpr = p.get("required_pull_request_reviews") or {}
        byp = rpr.get("bypass_pull_request_allowances")
        holders = [f"{k}:{x.get('login') or x.get('slug') or x.get('name') or x.get('id')}"
                   for k in ("users", "teams", "apps") for x in ((byp or {}).get(k) or []) if isinstance(x, dict)]
        if holders:
            put("FAIL", 9, f"pull-request bypass allowances let others skip the protections: {holders[:5]}")
        elif rpr and byp is None:
            put("PASS", 9, "no pull-request bypass allowances (none returned)")
        else:
            put("PASS", 9, "no pull-request bypass allowances")
    if not (code == 200 and isinstance(p, dict)) and not any(n == 9 for _, n, _ in res):
        unreadable(9, "pull-request bypass allowances", code, p)
    rs, code, last, page = [], None, None, 0
    while page < RULESET_PAGES:                 # complete enumeration (Seat B B-PR08-R6, Sourcery #7)
        page += 1
        code, last = get(f"/repos/{slug}/rulesets?includes_parents=true&per_page=100&page={page}", token)
        if code != 200 or not isinstance(last, list):
            break
        rs += last
        if len(last) < 100:
            break
    complete = code == 200 and isinstance(last, list) and len(last) < 100
    if code == 200 and isinstance(last, list) and not complete:
        put("UNVERIFIED", 10, f"more than {RULESET_PAGES * 100} rulesets returned; enumeration not complete")
    elif complete:
        bypassing, unread = [], []
        for x in rs:
            if not isinstance(x, dict) or type(x.get("id")) is not int:
                unread.append(repr(x)[:40])
                continue
            if x.get("enforcement") not in ("active", "evaluate"):
                continue
            c3, d = get(f"/repos/{slug}/rulesets/{x['id']}", token)
            if c3 != 200 or not isinstance(d, dict):
                unread.append(x.get("name"))
            elif d.get("bypass_actors"):
                bypassing.append(f"{d.get('name')} ({len(d['bypass_actors'])} bypass actor(s))")
        if bypassing:
            put("FAIL", 10, f"repository rulesets with bypass actors: {bypassing[:5]}")
        elif unread:
            put("UNVERIFIED", 10, f"ruleset details not readable: {unread[:5]}")
        else:
            put("PASS", 10, f"{len(rs)} repository ruleset(s) over {page} page(s), all read; none active with "
                            f"bypass actors")
    else:
        unreadable(10, "repository rulesets", code, last)

    code, im = get(f"/repos/{slug}/immutable-releases", token)
    if code == 200 and isinstance(im, dict) and "enabled" in im:
        put("PASS" if im.get("enabled") is True else "FAIL", 5,
            "release immutability " + ("enabled" if im.get("enabled") else "disabled"))
    else:
        unreadable(5, "release immutability", code, im)

    refs = workflow_refs(repo_dir)
    code, ap = get(f"/repos/{slug}/actions/permissions", token)
    if code == 200 and isinstance(ap, dict):
        allowed = ap.get("allowed_actions")
        if ap.get("enabled") is not True:
            put("FAIL", 6, "GitHub Actions disabled")
        elif allowed == "all":
            put("PASS", 6, "GitHub Actions enabled; all actions allowed")
        elif refs is None and allowed in ("local_only", "selected"):
            put("UNVERIFIED", 6, f"Actions policy {allowed!r}, but no workflow file could be read under "
                                 f"{repo_dir}/.github/workflows to check it against")
        elif allowed == "local_only":
            if refs:
                put("FAIL", 6, f"only local actions allowed; the workflows reference {refs[:6]}")
            else:
                put("PASS", 6, "only local actions allowed; the workflows reference no other action")
        elif allowed == "selected":
            c4, sel = get(f"/repos/{slug}/actions/permissions/selected-actions", token)
            if c4 == 200 and isinstance(sel, dict):
                verdict = {r: allowed_by(r, sel) for r in refs}
                blocked = [r for r, v in verdict.items() if v is False]
                unknown = [r for r, v in verdict.items() if v is None]
                if blocked:
                    put("FAIL", 6, f"selected actions do not allow {blocked[:6]}, which the workflows reference")
                elif unknown:
                    put("UNVERIFIED", 6, f"selected actions: {unknown[:6]} allowed only if their creators are "
                                         "verified, which this script cannot see")
                else:
                    put("PASS", 6, f"selected actions allow every action the workflows reference ({len(refs)}: "
                                   f"{refs[:6]})")
            else:
                unreadable(6, "the selected-actions allowlist", c4, sel)
        else:
            put("UNVERIFIED", 6, f"GitHub Actions enabled; unrecognised allowed_actions policy {allowed!r}")
    else:
        unreadable(6, "GitHub Actions permissions", code, ap)
    put("UNVERIFIED", "6t", "pull_request_target allowance for .github/workflows/migration-gate-trusted.yml: no API "
                         "endpoint known to this script. Check Settings → Actions → General (policy for "
                         "pull_request_target) by hand; a PR's trusted-gate run failing at startup is the symptom")

    principal = basis.get("principal") or {}
    pid, plogin = principal.get("account_id"), principal.get("login")
    if type(pid) is not int:
        put("FAIL", 7, "deploy/AUTHORITY.json names no principal account_id")
        put("FAIL", 8, "deploy/AUTHORITY.json names no principal account_id")
    else:
        col, code, cbody, pages = [], 200, None, 0
        while True:                                   # every page (Seat B: complete enumeration)
            pages += 1
            code, cbody = get(f"/repos/{slug}/collaborators?affiliation=all&per_page=100&page={pages}", token)
            if code != 200 or not isinstance(cbody, list):
                break
            col += cbody
            if len(cbody) < 100 or pages >= 50:
                break
        if code == 200 and isinstance(cbody, list) and pages < 50:
            # role_name is the highest role after repository, team, organization and enterprise grants (GitHub
            # docs); the permissions hash may show only the base role. Team members are listed (affiliation=all).
            writers = [c for c in col if isinstance(c, dict) and (str(c.get("role_name", "")).lower() in WRITE_ROLES or any(
                (c.get("permissions") or {}).get(k) for k in ("admin", "maintain", "push")))]
            others = [f"{c.get('login')} ({c.get('id')})" for c in writers if c.get("id") != pid]
            if others:
                put("FAIL", 7, f"accounts other than the principal can merge: {others[:5]}")
            elif not any(c.get("id") == pid for c in writers):
                put("FAIL", 7, f"the principal {plogin} ({pid}) does not hold write access")
            else:
                put("PASS", 7, f"only the principal {plogin} ({pid}) holds write, maintain or admin access "
                               f"({len(col)} collaborator(s) over {pages} page(s), all read)")
        elif code == 200:
            put("UNVERIFIED", 7, "collaborator list longer than 50 pages: not completely enumerated")
        else:
            unreadable(7, "collaborators and their permissions", code, cbody)
        code, prs = get(f"/repos/{slug}/pulls?state=closed&base={urllib.parse.quote(branch, safe='')}&sort=updated&direction=desc&per_page=50", token)
        if code == 200 and isinstance(prs, list):
            fetched = [x for x in prs if isinstance(x, dict)]
            merged = sorted((x for x in fetched if x.get("merged_at")), key=lambda x: x["merged_at"], reverse=True)[:10]
            # Completeness (Seat B: merge-time ordering): a closed PR that was not fetched was updated no later than the
            # oldest fetched one, and a merge updates a PR, so it was merged no later either. If the oldest fetched update
            # is earlier than the 10th selected merge, no unfetched PR can be among the 10 most recent merges.
            complete = len(fetched) < 50 or (merged and len(merged) == 10 and
                                             min(x.get("updated_at") or "" for x in fetched) < merged[-1]["merged_at"])
            wrong, unread = [], []
            for x in merged:
                c2, pr = get(f"/repos/{slug}/pulls/{x.get('number')}", token)
                mb = (pr or {}).get("merged_by") if c2 == 200 and isinstance(pr, dict) else None
                if not isinstance(mb, dict):
                    unread.append(x.get("number"))
                elif mb.get("id") != pid:
                    wrong.append(f"#{x.get('number')} by {mb.get('login')} ({mb.get('id')})")
            nums = ", #".join(str(x.get("number")) for x in merged)
            if wrong:
                put("FAIL", 8, f"merges into {branch} not made by the principal: {wrong}")
            elif unread or not merged:
                put("UNVERIFIED", 8, f"merger of recent PRs not readable: {unread or 'no merged PRs found'}")
            elif not complete:
                put("UNVERIFIED", 8, f"#{nums} were merged by the principal, but that they are the {len(merged)} most "
                                     "recent merges cannot be shown from the 50 most recently updated PRs")
            else:
                put("PASS", 8, f"the {len(merged)} most recent merges into {branch} (by merge time, shown complete) were "
                               f"made by the principal {plogin} ({pid}): #{nums}")
        else:
            unreadable(8, "recent merges", code, prs)
    put("UNVERIFIED", "7a", "GitHub App installations with write access to the repository cannot be enumerated with a "
                            "user token; an installed app with contents and pull-request write could merge")
    put("UNVERIFIED", "8h", "whether a merge was made by the Human Gate in person or by an agent holding the principal's "
                         "credentials is not visible to GitHub; separating the two needs a distinct automation account "
                         "without merge rights (a Human Gate decision)")

    for state, n, msg in res:
        print(f"{state:<11} {n:<3} {msg}")
    f = sum(1 for s, _, _ in res if s == "FAIL")
    u = sum(1 for s, _, _ in res if s == "UNVERIFIED")
    verdict = "FAIL" if f else ("INCOMPLETE" if u else "PASS")
    print(f"SETTINGS CHECK ({slug}@{branch}): {verdict} — {f} failed, {u} unverified (not counted as passing)")
    return 1 if f else (3 if u else 0)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
