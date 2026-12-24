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

GOOD = {
    "protection": (200, {"required_status_checks": {"strict": True, "contexts": ["trusted-gate", "verify"],
                                                    "checks": [{"context": "trusted-gate", "app_id": 15368},
                                                               {"context": "verify", "app_id": 15368}]},
                         "required_pull_request_reviews": {"required_approving_review_count": 0},
                         "enforce_admins": {"enabled": True}, "allow_force_pushes": {"enabled": False},
                         "allow_deletions": {"enabled": False}}),
    "immutable-releases": (200, {"enabled": True}),
    "actions/permissions": (200, {"enabled": True, "allowed_actions": "all"}),
}


def run(answers):
    def fake_get(path, token):
        for key, val in answers.items():
            if path.endswith(key):
                return val
        return 404, {"message": "Not Found"}
    crs.get = fake_get
    out = io.StringIO()
    os.environ["GITHUB_TOKEN"] = "test-token-not-real"
    with contextlib.redirect_stdout(out):
        code = crs.main(["x", REPO])
    return code, out.getvalue()


def broken(path, mutate):
    a = copy.deepcopy(GOOD)
    if mutate is None:
        a.pop(path)
    else:
        mutate(a[path][1])
    return a


CASES = [
    ("all readable settings correct: only the pull_request_target allowance stays UNVERIFIED", GOOD, 3,
     "0 failed, 1 unverified"),
    ("no branch protection fails", {k: v for k, v in GOOD.items() if k != "protection"} | {"protection": (404, {})},
     1, "FAIL        1"),
    ("a required check missing fails",
     broken("protection", lambda p: p["required_status_checks"].update(contexts=["verify"])), 1, "FAIL        2"),
    ("a required check bound to another app fails",
     broken("protection", lambda p: p["required_status_checks"]["checks"][0].update(app_id=1)), 1, "FAIL        2"),
    ("strict off fails", broken("protection", lambda p: p["required_status_checks"].update(strict=False)), 1,
     "FAIL        3"),
    ("administrators excluded fails", broken("protection", lambda p: p.update(enforce_admins={"enabled": False})), 1,
     "FAIL        4"),
    ("no pull request required fails", broken("protection", lambda p: p.pop("required_pull_request_reviews")), 1,
     "FAIL        4"),
    ("force pushes allowed fails", broken("protection", lambda p: p.update(allow_force_pushes={"enabled": True})), 1,
     "FAIL        4"),
    ("release immutability off fails", broken("immutable-releases", lambda p: p.update(enabled=False)), 1,
     "FAIL        5"),
    ("unreadable settings are UNVERIFIED, never PASS",
     {"protection": (403, {"message": "no"}), "immutable-releases": (403, {}), "actions/permissions": (403, {})}, 3,
     "0 failed, 7 unverified"),
]


def main():
    passed = 0
    for name, answers, want_code, want_text in CASES:
        code, out = run(answers)
        no_pass_allowed = want_text.endswith("7 unverified")      # nothing readable: not a single PASS line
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
