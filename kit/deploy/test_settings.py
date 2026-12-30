#!/usr/bin/env python3
"""Self-test of kit/deploy/check_repository_settings.py, offline: the GitHub API is replaced by canned answers.

    python3 -I -B kit/deploy/test_settings.py

Deployment-independent (Seat B B-PR08-R2-01, B-PR08-R3-01): no account, repository, branch or check name is written
here, and no fixed comparison identity either: every other account in a fixture is derived from the principal under
test (other()), so it can never collide with it. Every canned answer is derived from the authority record under test, and every case runs twice, unchanged: against this
repository's own deploy/AUTHORITY.json and against a synthetic independent deployment's record (another repository,
branch, principal and required-check list). Each case breaks one setting and requires FAIL; unreadable or unprovable
settings must give UNVERIFIED (exit 3), never PASS.
"""
import contextlib
import copy
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
from urllib.parse import quote

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
spec = importlib.util.spec_from_file_location("crs", os.path.join(HERE, "check_repository_settings.py"))
crs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(crs)
APP = crs.ACTIONS_APP_ID

ADOPTER = {"schema": "ZERVAN-DEPLOYMENT-AUTHORITY-v1", "deployment_id": "independent-drill",
           "is_originating_deployment": False,
           "human_gate": {"display_name": "Independent Gate", "label_only": True},
           "authority_basis": {"repository": "independent-org/zervan-product", "protected_branch": "trunk",
                               "required_checks": ["gate", "trusted-gate", "verify", "envelope-state", "deploy-inversions",
                                                   "package-fire", "adopter-extra-check"],
                               "principal": {"platform": "github", "login": "independent-gate", "account_id": 4242},
                               "cryptographic_root": {"fingerprint_file": "kit/cutover/APPROVED_FINGERPRINT.txt"}}}


def other(auth, k):
    """The k-th synthetic comparison account id, derived from the principal so that it can never equal it."""
    return auth["authority_basis"]["principal"]["account_id"] + 1_000_003 * (k + 1)


def good(auth):
    """Correct settings for this authority record, derived from it alone."""
    b = auth["authority_basis"]
    pid, login, br = b["principal"]["account_id"], b["principal"]["login"], b["protected_branch"]
    req = list(dict.fromkeys(list(crs.MANDATORY_CHECKS) + list(b["required_checks"])))
    merged = [{"number": n, "merged_at": f"2026-12-{n:02d}T00:00:00Z", "updated_at": f"2026-12-{n:02d}T00:00:01Z"}
              for n in range(1, 13)]
    return {   # ordered: a more specific key comes before any key it contains
        f"branches/{quote(br, safe='')}/protection": (200, {
            "required_status_checks": {"strict": True, "contexts": req,
                                       "checks": [{"context": c, "app_id": APP} for c in req]},
            "required_pull_request_reviews": {"required_approving_review_count": 0,
                                              "bypass_pull_request_allowances": {"users": [], "teams": [], "apps": []}},
            "enforce_admins": {"enabled": True}, "allow_force_pushes": {"enabled": False},
            "allow_deletions": {"enabled": False}}),
        "rulesets/": (200, {"name": "r", "bypass_actors": []}),
        "rulesets?": (200, [{"id": 1, "name": "r", "enforcement": "active"}]),
        "immutable-releases": (200, {"enabled": True}),
        "actions/permissions/selected-actions": (200, {"github_owned_allowed": True, "patterns_allowed": []}),
        "actions/permissions": (200, {"enabled": True, "allowed_actions": "all"}),
        "collaborators?": (200, [{"login": login, "id": pid, "role_name": "admin", "permissions": {"admin": True}},
                                 {"login": "reader", "id": other(auth, 0), "role_name": "read",
                                  "permissions": {"pull": True}}]),
        "pulls?": (200, merged[::-1] + [{"number": 99, "merged_at": None, "updated_at": "2026-12-20T00:00:00Z"}]),
        "pulls/": (200, {"merged_by": {"login": login, "id": pid}}),
    }


# A synthetic workflow (not this repository's): the checker reads the references from the deployment's own files.
WORKFLOW = """name: synthetic
on: push
jobs:
  j:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
      - uses: ./.github/actions/local-step
"""
THIRD_PARTY = WORKFLOW + "      - uses: example-org/some-tool@v1\n"


def run(auth, answers):
    root = tempfile.mkdtemp(prefix="zsettings.")
    answers = dict(answers)
    workflow = answers.pop("__workflow__", WORKFLOW)
    wname = answers.pop("__workflow_name__", "w.yml")
    try:
        os.makedirs(os.path.join(root, "deploy"))
        with open(os.path.join(root, "deploy", "AUTHORITY.json"), "w", encoding="utf-8") as fh:
            json.dump(auth, fh)
        if workflow is not None:
            os.makedirs(os.path.join(root, ".github", "workflows"))
            with open(os.path.join(root, ".github", "workflows", wname), "w", encoding="utf-8") as fh:
                fh.write(workflow)
        slug = auth["authority_basis"]["repository"]

        def fake_get(path, token):
            if not path.startswith(f"/repos/{slug}/"):
                return 404, {"message": f"wrong repository: {path}"}      # the checker must use the record's repo
            for key, val in answers.items():
                if key in path:
                    return val(path) if callable(val) else val
            return 404, {"message": "Not Found"}
        crs.get = fake_get
        out = io.StringIO()
        os.environ["GITHUB_TOKEN"] = "test-token-not-real"
        with contextlib.redirect_stdout(out):
            code = crs.main(["x", root])
        return code, out.getvalue()
    finally:
        shutil.rmtree(root, ignore_errors=True)


def mutate(auth, key, fn):
    a = good(auth)
    k = next(x for x in a if key in x)
    fn(a[k][1])
    return a


def prot(auth):
    return f"branches/{quote(auth['authority_basis']['protected_branch'], safe='')}/protection"


def req(auth):
    return list(dict.fromkeys(list(crs.MANDATORY_CHECKS) + list(auth["authority_basis"]["required_checks"])))


def pid(auth):
    return auth["authority_basis"]["principal"]["account_id"]


def paged(auth, second_page):
    first = [{"login": "u%d" % i, "id": other(auth, 10 + i), "permissions": {"pull": True}} for i in range(99)]
    first.append({"login": auth["authority_basis"]["principal"]["login"], "id": pid(auth), "role_name": "admin",
                  "permissions": {"admin": True}})
    return lambda path: (200, first if "page=1" in path and "page=1" == path.rsplit("&", 1)[-1] else second_page)


def ruleset_pages(auth, pages, bad_id=None, malformed=False):
    """PAGES pages of rulesets (100 on every page but the last); BAD_ID's details carry a bypass actor."""
    def lst(path):
        n = int(path.rsplit("page=", 1)[-1])
        if n > len(pages):
            return 200, []
        out = [{"id": i, "name": f"r{i}", "enforcement": "active"} for i in pages[n - 1]]
        if malformed and n == len(pages):
            out.append({"name": "no-id", "enforcement": "active"})
        return 200, out
    return {**good(auth), "rulesets?": lst,
            "rulesets/": lambda path: (200, {"name": "r" + path.rsplit("/", 1)[-1],
                                             "bypass_actors": [{"actor_type": "Team"}]
                                             if path.endswith(f"/{bad_id}") else []})}


def selected(auth, sel, workflow=WORKFLOW):
    return {**good(auth), "actions/permissions": (200, {"enabled": True, "allowed_actions": "selected"}),
            "actions/permissions/selected-actions": (200, sel), "__workflow__": workflow}


def without_check(auth, name):
    """The same record without NAME in required_checks."""
    a = copy.deepcopy(auth)
    a["authority_basis"]["required_checks"] = [c for c in a["authority_basis"]["required_checks"] if c != name]
    return a


def protection_without(auth, name):
    """Correct settings, except that branch protection does not require NAME either."""
    a = good(auth)
    k = next(x for x in a if "protection" in x)
    rsc = a[k][1]["required_status_checks"]
    rsc["contexts"] = [c for c in rsc["contexts"] if c != name]
    rsc["checks"] = [c for c in rsc["checks"] if c["context"] != name]
    return a


def collaborator_pages(auth):
    """Every page full (100 read-only collaborators): more than 50 pages."""
    return lambda path: (200, [{"login": f"r{i}", "id": other(auth, 20 + i), "role_name": "read",
                                "permissions": {"pull": True}} for i in range(100)])


ALL_READABLE = {'1': 'PASS', '2': 'PASS', '3': 'PASS', '4': 'PASS', '9': 'PASS', '10': 'PASS', '5': 'PASS', '6': 'PASS', '7': 'PASS', '8': 'PASS', '6t': 'UNVERIFIED', '7a': 'UNVERIFIED', '8h': 'UNVERIFIED'}   # every result line the checker must give when every readable setting is correct


def slashed(auth):
    """The same deployment with a protected branch whose name needs URL-encoding."""
    a = copy.deepcopy(auth)
    a["authority_basis"]["protected_branch"] = "release/2026 q1"
    return a


CASES = [
    # name, answers(auth), expected exit, {check key: exact marker}, text that must appear; auth transform (optional)
    ("all readable settings correct: every check reports, only the three things GitHub cannot show are UNVERIFIED",
     lambda a: good(a), 3, ALL_READABLE, "0 failed, 3 unverified"),
    ("a branch GitHub says is not protected fails",
     lambda a: {**good(a), prot(a): (404, {"message": "Branch not protected"})}, 1, {"1": "FAIL"}, "not protected"),
    ("a 404 for any other reason is UNVERIFIED, not FAIL",
     lambda a: {**good(a), prot(a): (404, {"message": "Not Found"})}, 3, {"1": "UNVERIFIED", "2": "UNVERIFIED"},
     "not readable"),
    ("a branch name that needs encoding is requested encoded", lambda a: good(a), 3, {"1": "PASS", "8": "PASS"},
     "release/2026 q1 is protected", slashed),
    ("a required check missing fails",
     lambda a: mutate(a, "protection", lambda p: p["required_status_checks"].update(contexts=req(a)[1:])), 1,
     {"2": "FAIL"}, "missing from branch protection"),
    ("the mandatory gates are checked even when the record omits them",
     lambda a: mutate(a, "protection", lambda p: p["required_status_checks"].update(
         contexts=[c for c in req(a) if c != "verify"])), 1, {"2": "FAIL"}, "'verify'"),
    ("a required check bound to another app fails",
     lambda a: mutate(a, "protection", lambda p: p["required_status_checks"]["checks"][0].update(app_id=1)), 1,
     {"2": "FAIL"}, "bound to [1]"),
    ("a required check with no binding entry fails (no positive evidence)",
     lambda a: mutate(a, "protection", lambda p: p["required_status_checks"]["checks"].pop(0)), 1, {"2": "FAIL"},
     "no binding entry"),
    ("a required check with a second binding entry fails",
     lambda a: mutate(a, "protection", lambda p: p["required_status_checks"]["checks"].append(
         {"context": req(a)[0], "app_id": 9})), 1, {"2": "FAIL"}, "bound to"),
    ("no per-check binding data is UNVERIFIED, not PASS",
     lambda a: mutate(a, "protection", lambda p: p["required_status_checks"].pop("checks")), 3, {"2": "UNVERIFIED"},
     "no per-check app binding"),
    ("strict off fails",
     lambda a: mutate(a, "protection", lambda p: p["required_status_checks"].update(strict=False)), 1, {"3": "FAIL"},
     "strict is off"),
    ("administrators excluded fails",
     lambda a: mutate(a, "protection", lambda p: p.update(enforce_admins={"enabled": False})), 1, {"4": "FAIL"},
     "enforce_admins"),
    ("no pull request required fails",
     lambda a: mutate(a, "protection", lambda p: p.pop("required_pull_request_reviews")), 1, {"4": "FAIL"},
     "pull request not required"),
    ("force pushes allowed fails",
     lambda a: mutate(a, "protection", lambda p: p.update(allow_force_pushes={"enabled": True})), 1, {"4": "FAIL"},
     "force pushes allowed"),
    ("a pull-request bypass allowance fails",
     lambda a: mutate(a, "protection", lambda p: p["required_pull_request_reviews"]["bypass_pull_request_allowances"][
         "apps"].append({"slug": "some-bot"})), 1, {"9": "FAIL"}, "apps:some-bot"),
    ("an active ruleset with bypass actors fails",
     lambda a: {**good(a), "rulesets/": (200, {"name": "r", "bypass_actors": [{"actor_type": "Integration"}]})}, 1,
     {"10": "FAIL"}, "bypass actor"),
    ("unreadable ruleset details are UNVERIFIED",
     lambda a: {**good(a), "rulesets/": (403, {"message": "no"})}, 3, {"10": "UNVERIFIED"}, "not readable"),
    ("a ruleset with bypass actors on the second page fails (complete enumeration)",
     lambda a: ruleset_pages(a, [range(1, 101), [1000]], bad_id=1000), 1, {"10": "FAIL"}, "r1000"),
    ("two full ruleset pages read before passing",
     lambda a: ruleset_pages(a, [range(1, 101), range(101, 201), []]), 3, {"10": "PASS"},
     "200 repository ruleset(s) over 3 page(s), all read"),
    ("a malformed ruleset entry is UNVERIFIED, not skipped",
     lambda a: ruleset_pages(a, [[1]], malformed=True), 3, {"10": "UNVERIFIED"}, "no-id"),
    ("more rulesets than can be read is UNVERIFIED",
     lambda a: ruleset_pages(a, [range(k * 100, k * 100 + 100) for k in range(crs.RULESET_PAGES + 1)]), 3,
     {"10": "UNVERIFIED"}, "enumeration not complete"),
    # Coverage added after the PR-09 independent review (each kills a break that survived before):
    ("branch deletion allowed fails",
     lambda a: mutate(a, "protection", lambda p: p.update(allow_deletions={"enabled": True})), 1, {"4": "FAIL"},
     "branch deletion allowed"),
    ("a mandatory gate missing from both the record and the protection still fails",
     lambda a: protection_without(a, "envelope-state"), 1, {"2": "FAIL"}, "envelope-state",
     lambda a: without_check(a, "envelope-state")),
    ("package-fire missing from both the record and the protection still fails (HG-2026-12-25-F1)",
     lambda a: protection_without(a, "package-fire"), 1, {"2": "FAIL"}, "package-fire",
     lambda a: without_check(a, "package-fire")),
    ("gate missing from both the record and the protection still fails (Human Gate decision 2026-12-30)",
     lambda a: protection_without(a, "gate"), 1, {"2": "FAIL"}, "'gate'",
     lambda a: without_check(a, "gate")),
    ("an evaluate-mode ruleset with bypass actors fails (one click from active)",
     lambda a: {**good(a), "rulesets?": (200, [{"id": 1, "name": "r", "enforcement": "evaluate"}]),
                "rulesets/": (200, {"name": "r", "bypass_actors": [{"actor_type": "Team"}]})}, 1, {"10": "FAIL"},
     "bypass actor"),
    ("GitHub Actions disabled fails",
     lambda a: {**good(a), "actions/permissions": (200, {"enabled": False, "allowed_actions": "all"})}, 1,
     {"6": "FAIL"}, "GitHub Actions disabled"),
    ("an owner that only starts with 'actions' is not GitHub-owned",
     lambda a: selected(a, {"github_owned_allowed": True, "patterns_allowed": []},
                        WORKFLOW + "      - uses: actions-evil/tool@v1\n"), 1, {"6": "FAIL"}, "actions-evil/tool@v1"),
    ("workflows in .yaml files are read too",
     lambda a: {**selected(a, {"github_owned_allowed": True, "patterns_allowed": []}, THIRD_PARTY),
                "__workflow_name__": "w.yaml"}, 1, {"6": "FAIL"}, "example-org/some-tool@v1"),
    ("more than 50 full collaborator pages is UNVERIFIED, not PASS",
     lambda a: {**good(a), "collaborators?": collaborator_pages(a)}, 3, {"7": "UNVERIFIED"}, "longer than 50 pages"),
    ("a merge by another account with the principal's login (different id) fails",
     lambda a: mutate(a, "pulls/", lambda p: p.update(
         merged_by={"login": a["authority_basis"]["principal"]["login"], "id": other(a, 5)})), 1, {"8": "FAIL"},
     "not made by the principal"),
    ("release immutability off fails", lambda a: mutate(a, "immutable-releases", lambda p: p.update(enabled=False)),
     1, {"5": "FAIL"}, "disabled"),
    ("local-only Actions fail (the workflows use GitHub's own actions)",
     lambda a: {**good(a), "actions/permissions": (200, {"enabled": True, "allowed_actions": "local_only"})}, 1,
     {"6": "FAIL"}, "only local actions"),
    ("selected Actions without GitHub-owned or matching patterns fail",
     lambda a: {**good(a), "actions/permissions": (200, {"enabled": True, "allowed_actions": "selected"}),
                "actions/permissions/selected-actions": (200, {"github_owned_allowed": False,
                                                               "patterns_allowed": ["actions/checkout@v4"]})}, 1,
     {"6": "FAIL"}, "do not allow"),
    ("selected Actions allowing GitHub-owned actions pass",
     lambda a: {**good(a), "actions/permissions": (200, {"enabled": True, "allowed_actions": "selected"})}, 3,
     {"6": "PASS"}, "selected actions allow"),
    ("selected Actions whose patterns name exactly the referenced versions pass",
     lambda a: selected(a, {"github_owned_allowed": False,
                            "patterns_allowed": ["actions/checkout@v4", "actions/setup-python@*"]}), 3,
     {"6": "PASS"}, "allow every action the workflows reference (2"),
    ("a pattern for another version does not allow the referenced one",
     lambda a: selected(a, {"github_owned_allowed": False,
                            "patterns_allowed": ["actions/checkout@v3", "actions/setup-python@v5"]}), 1,
     {"6": "FAIL"}, "actions/checkout@v4"),
    ("a third-party action the workflows reference, not allowlisted, fails",
     lambda a: selected(a, {"github_owned_allowed": True, "patterns_allowed": []}, THIRD_PARTY), 1,
     {"6": "FAIL"}, "example-org/some-tool@v1"),
    ("a third-party action allowed only as verified-creator is UNVERIFIED",
     lambda a: selected(a, {"github_owned_allowed": True, "verified_allowed": True, "patterns_allowed": []},
                        THIRD_PARTY), 3, {"6": "UNVERIFIED"}, "creators are verified"),
    ("selected Actions with no workflow to check against are UNVERIFIED",
     lambda a: selected(a, {"github_owned_allowed": True, "patterns_allowed": []}, None), 3, {"6": "UNVERIFIED"},
     "no workflow file could be read"),
    ("local-only Actions pass when the workflows use only local actions",
     lambda a: {**good(a), "actions/permissions": (200, {"enabled": True, "allowed_actions": "local_only"}),
                "__workflow__": "jobs:\n  j:\n    steps:\n      - uses: ./.github/actions/x\n"}, 3, {"6": "PASS"},
     "reference no other action"),
    ("another account able to merge fails",
     lambda a: mutate(a, "collaborators?", lambda c: c.append({"login": "x", "id": other(a, 1), "role_name": "write"})),
     1, {"7": "FAIL"}, "other than the principal"),
    ("a writer whose permissions hash shows only the base role, but whose role_name is maintain, fails",
     lambda a: mutate(a, "collaborators?", lambda c: c.append({"login": "teamwriter", "id": other(a, 4),
                                                              "role_name": "maintain", "permissions": {"pull": True}})),
     1, {"7": "FAIL"}, "teamwriter"),
    ("another writer on the second collaborator page fails (complete enumeration)",
     lambda a: {**good(a), "collaborators?": paged(a, [{"login": "late", "id": other(a, 2), "role_name": "maintain"}])},
     1, {"7": "FAIL"}, "late ("),
    ("two pages read in full before passing",
     lambda a: {**good(a), "collaborators?": paged(a, [])}, 3, {"7": "PASS"}, "over 2 page(s), all read"),
    ("a principal without write access fails",
     lambda a: mutate(a, "collaborators?", lambda c: c[0].update(role_name="read", permissions={"pull": True})), 1,
     {"7": "FAIL"}, "does not hold write access"),
    ("a merge made by another account fails",
     lambda a: mutate(a, "pulls/", lambda p: p.update(merged_by={"login": "x", "id": other(a, 3)})), 1, {"8": "FAIL"},
     "not made by the principal"),
    ("merges are taken in merge-time order, not listing order",
     lambda a: mutate(a, "pulls?", lambda lst: lst.reverse()), 3, {"8": "PASS"}, "#12, #11, #10"),
    ("completeness not provable from 50 updated PRs is UNVERIFIED",
     lambda a: {**good(a), "pulls?": (200, [{"number": 100 + i, "merged_at": "2026-12-01T00:00:00Z" if i < 10 else None,
                                             "updated_at": "2026-12-30T00:00:00Z"} for i in range(50)])},
     3, {"8": "UNVERIFIED"}, "cannot be shown"),
    ("unreadable settings are UNVERIFIED, never PASS",
     lambda a: {k: (403, {"message": "no"}) for k in good(a)}, 3, {k: "UNVERIFIED" for k in ALL_READABLE},
     "0 failed, "),
]


def results(out):
    """{check key: [markers]} from the checker's result lines."""
    got = {}
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) >= 2 and parts[0] in ("PASS", "FAIL", "UNVERIFIED"):
            got.setdefault(parts[1], []).append(parts[0])
    return got


def main():
    with open(os.path.join(REPO, "deploy", "AUTHORITY.json"), encoding="utf-8") as fh:
        records = [("this deployment", json.load(fh)), ("independent deployment", copy.deepcopy(ADOPTER))]
    b0, b1 = records[0][1]["authority_basis"], records[1][1]["authority_basis"]
    if b0["principal"]["account_id"] == b1["principal"]["account_id"] or b0["repository"] == b1["repository"]:
        # This repository's record is itself the synthetic one (an adopter running this test): use another.
        b1["principal"]["account_id"] = b0["principal"]["account_id"] + 1000
        b1["repository"] = b0["repository"] + "-second"
    passed = total = 0
    for label, auth0 in records:
        for case in CASES:
            name, answers, want_code, want, want_text = case[:5]
            auth = case[5](auth0) if len(case) > 5 else auth0
            total += 1
            code, out = run(auth, answers(auth))
            got = results(out)
            contradictory = {k: v for k, v in got.items() if len(set(v)) != 1}
            wrong = {k: got.get(k) for k, m in want.items() if set(got.get(k, [])) != {m}}
            missing = [k for k in ALL_READABLE if k not in got]          # every check must report (Sourcery)
            if code == want_code and not wrong and not contradictory and not missing and want_text in out:
                passed += 1
                print(f"PASS  [{label}] {name}")
            else:
                print(f"FAIL  [{label}] {name}: exit {code} (want {want_code}); wrong {wrong}; contradictory "
                      f"{contradictory}; missing {missing}; '{want_text}' {'found' if want_text in out else 'missing'}")
                print("      " + out.replace("\n", "\n      "))
    print(f"{passed}/{total} settings self-tests passed ({len(CASES)} cases x {len(records)} authority records)")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
