#!/usr/bin/env python3
"""Self-test of kit/deploy/check_repository_settings.py, offline: the GitHub API is replaced by canned answers.

    python3 -I -B kit/deploy/test_settings.py

Each case breaks one setting and requires FAIL; unreadable settings must give UNVERIFIED (exit 3), never PASS.
"""
import contextlib
import copy
import importlib.util
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("crs", os.path.join(HERE, "check_repository_settings.py"))
crs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(crs)
REPO = os.path.dirname(os.path.dirname(HERE))

PID = 238739298            # the principal named in this repository's deploy/AUTHORITY.json
GOOD = {
    "branches/main/protection": (200, {"required_status_checks": {"strict": True, "contexts": ["trusted-gate", "verify"],
                                                    "checks": [{"context": "trusted-gate", "app_id": 15368},
                                                               {"context": "verify", "app_id": 15368}]},
                         "required_pull_request_reviews": {"required_approving_review_count": 0},
                         "enforce_admins": {"enabled": True}, "allow_force_pushes": {"enabled": False},
                         "allow_deletions": {"enabled": False}}),
    "immutable-releases": (200, {"enabled": True}),
    "actions/permissions": (200, {"enabled": True, "allowed_actions": "all"}),
    "collaborators": (200, [{"login": "gate", "id": PID, "permissions": {"admin": True, "push": True}},
                            {"login": "reader", "id": 7, "permissions": {"pull": True}}]),
    "pulls?": (200, [{"number": 2, "merged_at": "t"}, {"number": 1, "merged_at": "t"}, {"number": 3, "merged_at": None}]),
    "pulls/": (200, {"merged_by": {"login": "gate", "id": PID}}),
}


def run(answers):
    def fake_get(path, token):
        for key, val in answers.items():
            if key in path:
                return val
        return 404, {"message": "Not Found"}
    crs.get = fake_get
    out = io.StringIO()
    os.environ["GITHUB_TOKEN"] = "test-token-not-real"
    with contextlib.redirect_stdout(out):
        code = crs.main(["x", REPO])
    return code, out.getvalue()


def answer(path, mutate):
    a = copy.deepcopy(GOOD)
    mutate(a[path][1])
    return a


def check_entries(entries):
    return answer("branches/main/protection", lambda p: p["required_status_checks"].update(checks=entries))


CASES = [
    ("all readable settings correct: only the two things GitHub cannot show stay UNVERIFIED", GOOD, 3,
     "0 failed, 2 unverified"),
    ("no branch protection fails", {**GOOD, "branches/main/protection": (404, {})}, 1, "FAIL        1"),
    ("a required check missing fails",
     answer("branches/main/protection", lambda p: p["required_status_checks"].update(contexts=["verify"])), 1,
     "FAIL        2"),
    ("a required check bound to another app fails",
     check_entries([{"context": "trusted-gate", "app_id": 1}, {"context": "verify", "app_id": 15368}]), 1,
     "FAIL        2"),
    ("a required check with no binding entry fails (no positive evidence)",
     check_entries([{"context": "verify", "app_id": 15368}]), 1, "no binding entry"),
    ("a required check with a second binding entry fails",
     check_entries([{"context": "trusted-gate", "app_id": 15368}, {"context": "trusted-gate", "app_id": 9},
                    {"context": "verify", "app_id": 15368}]), 1, "FAIL        2"),
    ("no per-check binding data is UNVERIFIED, not PASS",
     answer("branches/main/protection", lambda p: p["required_status_checks"].pop("checks")), 3, "UNVERIFIED  2"),
    ("strict off fails", answer("branches/main/protection", lambda p: p["required_status_checks"].update(strict=False)),
     1, "FAIL        3"),
    ("administrators excluded fails",
     answer("branches/main/protection", lambda p: p.update(enforce_admins={"enabled": False})), 1, "FAIL        4"),
    ("no pull request required fails",
     answer("branches/main/protection", lambda p: p.pop("required_pull_request_reviews")), 1, "FAIL        4"),
    ("force pushes allowed fails",
     answer("branches/main/protection", lambda p: p.update(allow_force_pushes={"enabled": True})), 1, "FAIL        4"),
    ("release immutability off fails", answer("immutable-releases", lambda p: p.update(enabled=False)), 1,
     "FAIL        5"),
    ("another account able to merge fails",
     answer("collaborators", lambda c: c.append({"login": "x", "id": 99, "permissions": {"push": True}})), 1,
     "FAIL        7"),
    ("a principal without write access fails",
     answer("collaborators", lambda c: c[0].update(permissions={"pull": True})), 1, "FAIL        7"),
    ("a merge made by another account fails",
     answer("pulls/", lambda p: p.update(merged_by={"login": "x", "id": 99})), 1, "FAIL        8"),
    ("unreadable settings are UNVERIFIED, never PASS",
     {k: (403, {"message": "no"}) for k in GOOD}, 3, "0 failed, 10 unverified"),
]


def main():
    passed = 0
    for name, answers, want_code, want_text in CASES:
        code, out = run(answers)
        no_pass_allowed = want_text.endswith("10 unverified")     # nothing readable: not a single PASS line
        if code == want_code and want_text in out and not (no_pass_allowed and "\nPASS " in "\n" + out):
            passed += 1
            print(f"PASS  {name}")
        else:
            print(f"FAIL  {name}: exit {code} (want {want_code}); '{want_text}' {'found' if want_text in out else 'missing'}")
            print("      " + out.replace("\n", "\n      "))
    print(f"{passed}/{len(CASES)} settings self-tests passed")
    return 0 if passed == len(CASES) else 1


if __name__ == "__main__":
    raise SystemExit(main())
