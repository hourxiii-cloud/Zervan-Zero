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
                               "required_checks": ["trusted-gate", "verify", "adopter-extra-check"],
                               "principal": {"platform": "github", "login": "independent-gate", "account_id": 4242},
                               "cryptographic_root": {"fingerprint_file": "kit/cutover/APPROVED_FINGERPRINT.txt"}}}


def other(auth, k):
    """The k-th synthetic comparison account id, derived from the principal so that it can never equal it."""
    return auth["authority_basis"]["principal"]["account_id"] + 1_000_003 * (k + 1)


def good(auth):
    """Correct settings for this authority record, derived from it alone."""
    b = auth["authority_basis"]
    pid, login, br = b["principal"]["account_id"], b["principal"]["login"], b["protected_branch"]
    req = list(b["required_checks"])
    merged = [{"number": n, "merged_at": f"2026-12-{n:02d}T00:00:00Z", "updated_at": f"2026-12-{n:02d}T00:00:01Z"}
              for n in range(1, 13)]
    return {
        f"branches/{br}/protection": (200, {
            "required_status_checks": {"strict": True, "contexts": req,
                                       "checks": [{"context": c, "app_id": APP} for c in req]},
            "required_pull_request_reviews": {"required_approving_review_count": 0},
            "enforce_admins": {"enabled": True}, "allow_force_pushes": {"enabled": False},
            "allow_deletions": {"enabled": False}}),
        "immutable-releases": (200, {"enabled": True}),
        "actions/permissions": (200, {"enabled": True, "allowed_actions": "all"}),
        "collaborators?": (200, [{"login": login, "id": pid, "permissions": {"admin": True, "push": True}},
                                 {"login": "reader", "id": other(auth, 0), "permissions": {"pull": True}}]),
        "pulls?": (200, merged[::-1] + [{"number": 99, "merged_at": None, "updated_at": "2026-12-20T00:00:00Z"}]),
        "pulls/": (200, {"merged_by": {"login": login, "id": pid}}),
    }


def run(auth, answers):
    root = tempfile.mkdtemp(prefix="zsettings.")
    try:
        os.makedirs(os.path.join(root, "deploy"))
        with open(os.path.join(root, "deploy", "AUTHORITY.json"), "w", encoding="utf-8") as fh:
            json.dump(auth, fh)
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
    return f"branches/{auth['authority_basis']['protected_branch']}/protection"


def req(auth):
    return auth["authority_basis"]["required_checks"]


def pid(auth):
    return auth["authority_basis"]["principal"]["account_id"]


def paged(auth, second_page):
    first = [{"login": "u%d" % i, "id": other(auth, 10 + i), "permissions": {"pull": True}} for i in range(99)]
    first.append({"login": auth["authority_basis"]["principal"]["login"], "id": pid(auth),
                  "permissions": {"admin": True}})
    return lambda path: (200, first if "page=1" in path and "page=1" == path.rsplit("&", 1)[-1] else second_page)


CASES = [
    ("all readable settings correct: only the two things GitHub cannot show stay UNVERIFIED",
     lambda a: good(a), 3, "0 failed, 2 unverified"),
    ("no branch protection fails", lambda a: {**good(a), prot(a): (404, {})}, 1, "FAIL        1"),
    ("a required check missing fails",
     lambda a: mutate(a, "protection", lambda p: p["required_status_checks"].update(contexts=req(a)[1:])), 1,
     "FAIL        2"),
    ("a required check bound to another app fails",
     lambda a: mutate(a, "protection", lambda p: p["required_status_checks"]["checks"][0].update(app_id=1)), 1,
     "FAIL        2"),
    ("a required check with no binding entry fails (no positive evidence)",
     lambda a: mutate(a, "protection", lambda p: p["required_status_checks"]["checks"].pop(0)), 1,
     "no binding entry"),
    ("a required check with a second binding entry fails",
     lambda a: mutate(a, "protection", lambda p: p["required_status_checks"]["checks"].append(
         {"context": req(a)[0], "app_id": 9})), 1, "FAIL        2"),
    ("no per-check binding data is UNVERIFIED, not PASS",
     lambda a: mutate(a, "protection", lambda p: p["required_status_checks"].pop("checks")), 3, "UNVERIFIED  2"),
    ("strict off fails",
     lambda a: mutate(a, "protection", lambda p: p["required_status_checks"].update(strict=False)), 1, "FAIL        3"),
    ("administrators excluded fails",
     lambda a: mutate(a, "protection", lambda p: p.update(enforce_admins={"enabled": False})), 1, "FAIL        4"),
    ("no pull request required fails",
     lambda a: mutate(a, "protection", lambda p: p.pop("required_pull_request_reviews")), 1, "FAIL        4"),
    ("force pushes allowed fails",
     lambda a: mutate(a, "protection", lambda p: p.update(allow_force_pushes={"enabled": True})), 1, "FAIL        4"),
    ("release immutability off fails", lambda a: mutate(a, "immutable-releases", lambda p: p.update(enabled=False)),
     1, "FAIL        5"),
    ("another account able to merge fails",
     lambda a: mutate(a, "collaborators?", lambda c: c.append({"login": "x", "id": other(a, 1), "permissions": {"push": True}})),
     1, "FAIL        7"),
    ("another writer on the second collaborator page fails (complete enumeration)",
     lambda a: {**good(a), "collaborators?": paged(a, [{"login": "late", "id": other(a, 2), "permissions": {"maintain": True}}])},
     1, lambda a: f"late ({other(a, 2)})"),
    ("two pages read in full before passing",
     lambda a: {**good(a), "collaborators?": paged(a, [])}, 3, "over 2 page(s), all read"),
    ("a principal without write access fails",
     lambda a: mutate(a, "collaborators?", lambda c: c[0].update(permissions={"pull": True})), 1, "FAIL        7"),
    ("a merge made by another account fails",
     lambda a: mutate(a, "pulls/", lambda p: p.update(merged_by={"login": "x", "id": other(a, 3)})), 1, "FAIL        8"),
    ("merges are taken in merge-time order, not listing order",
     lambda a: mutate(a, "pulls?", lambda lst: lst.reverse()), 3, "#12, #11, #10"),
    ("completeness not provable from 50 updated PRs is UNVERIFIED",
     lambda a: {**good(a), "pulls?": (200, [{"number": 100 + i, "merged_at": "2026-12-01T00:00:00Z" if i < 10 else None,
                                             "updated_at": "2026-12-30T00:00:00Z"} for i in range(50)])},
     3, "cannot be shown"),
    ("unreadable settings are UNVERIFIED, never PASS",
     lambda a: {k: (403, {"message": "no"}) for k in good(a)}, 3, "0 failed, 10 unverified"),
]


def main():
    with open(os.path.join(REPO, "deploy", "AUTHORITY.json"), encoding="utf-8") as fh:
        records = [("this deployment", json.load(fh)), ("independent deployment", copy.deepcopy(ADOPTER))]
    b0, b1 = records[0][1]["authority_basis"], records[1][1]["authority_basis"]
    if b0["principal"]["account_id"] == b1["principal"]["account_id"] or b0["repository"] == b1["repository"]:
        # This repository's record is itself the synthetic one (an adopter running this test): use another.
        b1["principal"]["account_id"] = b0["principal"]["account_id"] + 1000
        b1["repository"] = b0["repository"] + "-second"
    passed = total = 0
    for label, auth in records:
        for name, answers, want_code, want_text in CASES:
            total += 1
            code, out = run(auth, answers(auth))
            if callable(want_text):
                want_text = want_text(auth)
            no_pass = want_text.endswith("10 unverified")          # nothing readable: not a single PASS line
            if code == want_code and want_text in out and not (no_pass and "\nPASS " in "\n" + out):
                passed += 1
                print(f"PASS  [{label}] {name}")
            else:
                print(f"FAIL  [{label}] {name}: exit {code} (want {want_code}); "
                      f"'{want_text}' {'found' if want_text in out else 'missing'}")
                print("      " + out.replace("\n", "\n      "))
    print(f"{passed}/{total} settings self-tests passed ({len(CASES)} cases x {len(records)} authority records)")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
