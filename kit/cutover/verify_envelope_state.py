#!/usr/bin/env python3
"""Verify Zervan's envelope transition state against its independent anchor: GitHub immutable releases. Read only.

Human Gate ruling (2026-12-20): the transition state (cutover, rollback, abort) is anchored in GitHub immutable releases.
Seat B F-02/F-06: the references the policy records (Anchor Record hash, activation and rollback times) must be
established independently of the repository content. From the repository root (network access to api.github.com):

    python3 -I -B kit/cutover/verify_envelope_state.py [owner/repo]

owner/repo defaults to $GITHUB_REPOSITORY, else hourxiii-cloud/Zervan-Zero. $GITHUB_TOKEN is used if set. Checks:
  1. layer1/envelope/envelope_policy.py load(): the committed state verifies offline (RT5, V0-V3, evidence).
  2. Published releases named cutover-anchor-*, rollback-* and abort-* are the transition log. Then, by state:
     baseline     no transition release exists (a published anchor means the baseline is not allowed);
     activated    the policy's anchor release exists, is immutable, has exactly AR.json, TBR.json, CR.json, CR.sig,
                  EVIDENCE.json, EVIDENCE.sig, each asset's GitHub digest and downloaded bytes equal the repository
                  file, its publish time equals the recorded activation time, and it is the latest transition;
     rolled back  the same for the anchor release, plus the rollback release (RR.json, RR.sig), whose publish time
                  equals the recorded rollback time and which is the latest transition;
     aborted      the anchor release as above (its assets equal cutover/, its publish time equals the recorded
                  anchor time), plus the abort release (ABORT.json, ABORT.sig), whose publish time equals the
                  recorded abort time and which is the latest transition.
Exit 0 only if every check passes. Missing, inconsistent or unverifiable state is a FAIL (Seat B's state table).
"""
import calendar
import hashlib
import importlib.util
import json
import os
import sys
import time
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ANCHOR_ASSETS = {"AR.json": "anchor_record", "TBR.json": "trust_bootstrap_record", "CR.json": "cutover_record",
                 "CR.sig": "cutover_signature", "EVIDENCE.json": "evidence", "EVIDENCE.sig": "evidence_signature"}
ROLLBACK_ASSETS = {"RR.json": "rollback_record", "RR.sig": "rollback_signature"}
ABORT_ASSETS = {"ABORT.json": "abort_record", "ABORT.sig": "abort_signature"}
TRANSITIONS = ("cutover-anchor-", "rollback-", "abort-")


def policy_module(repo):
    spec = importlib.util.spec_from_file_location("zervan_envelope_policy",
                                                  os.path.join(repo, "layer1", "envelope", "envelope_policy.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _get(url, accept="application/vnd.github+json"):
    req = urllib.request.Request(url, headers={"Accept": accept, "X-GitHub-Api-Version": "2022-11-28",
                                               "User-Agent": "zervan-envelope-state"})
    tok = os.environ.get("GITHUB_TOKEN")
    if tok:
        req.add_unredirected_header("Authorization", "Bearer " + tok)  # not sent on to the asset-download host
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def github_releases(slug):
    out, page = [], 1
    while True:
        batch = json.loads(_get(f"https://api.github.com/repos/{slug}/releases?per_page=100&page={page}"))
        out += batch
        if len(batch) < 100:
            return out
        page += 1


def github_download(asset):
    return _get(asset["url"], accept="application/octet-stream")


def epoch(ts):
    return calendar.timegm(time.strptime(ts, "%Y-%m-%dT%H:%M:%SZ"))


def check_release(rel, names, files, repo, recorded, label, download):
    out = []
    out.append((f"{label} release {rel['tag_name']} is published and immutable",
                rel.get("draft") is False and rel.get("immutable") is True))
    assets = {a["name"]: a for a in rel.get("assets", [])}
    out.append((f"{label} release assets are exactly {sorted(names)}", set(assets) == set(names)))
    for name, key in names.items():
        if name not in assets:
            continue
        try:
            local = open(os.path.join(repo, files[key]), "rb").read()
        except OSError:
            out.append((f"{label} asset {name}: {files[key]} is missing from the repository", False))
            continue
        h = hashlib.sha256(local).hexdigest()
        ok = assets[name].get("digest") == "sha256:" + h
        try:
            ok = ok and hashlib.sha256(download(assets[name])).hexdigest() == h
        except Exception:
            ok = False
        out.append((f"{label} asset {name}: GitHub digest and downloaded bytes equal {files[key]}", ok))
    pub = epoch(rel["published_at"]) if rel.get("published_at") else None
    out.append((f"{label} release publish time ({rel.get('published_at')}) equals the recorded time ({recorded})",
                pub == recorded))
    return out


def check(repo, releases, download):
    """Return [(check, ok)]. Pure apart from the given release list and downloader, so tests can supply fakes."""
    E = policy_module(repo)
    checks = []
    try:
        pol = E.load(repo)
        checks.append((f"committed envelope state verifies offline: {pol['state']} ({pol['active']})", True))
    except Exception as exc:
        return [(f"committed envelope state verifies offline: {type(exc).__name__}: {exc}", False)]
    pub = [r for r in releases if r.get("draft") is False and r.get("published_at")]
    log = sorted([r for r in pub if r["tag_name"].startswith(TRANSITIONS)],
                 key=lambda r: epoch(r["published_at"]))
    if pol["state"] == "baseline":
        checks.append((f"baseline: no transition release exists ({[r['tag_name'] for r in log]})", not log))
        return checks
    p = json.loads(open(os.path.join(repo, E.POLICY_NAME), "rb").read())
    byname = {r["tag_name"]: r for r in log}
    latest = log[-1]["tag_name"] if log else None
    if pol["state"] == "aborted":
        ab = p["abort"]
        files = dict(ab, cutover_record="cutover/CR.json", cutover_signature="cutover/CR.sig",
                     evidence="cutover/EVIDENCE.json", evidence_signature="cutover/EVIDENCE.sig")
        anchor = byname.get(ab["anchor_release"])
        checks.append((f"anchor release {ab['anchor_release']} exists", anchor is not None))
        if anchor:
            checks += check_release(anchor, ANCHOR_ASSETS, files, repo, ab["anchor_published_utc"], "anchor", download)
        rel = byname.get(ab["abort_release"])
        checks.append((f"abort release {ab['abort_release']} exists", rel is not None))
        if rel:
            checks += check_release(rel, ABORT_ASSETS, ab, repo, ab["aborted_utc"], "abort", download)
        checks.append((f"abort release is the latest transition (latest: {latest})", latest == ab["abort_release"]))
        return checks
    c = p["cutover"]
    anchor = byname.get(c["anchor_release"])
    checks.append((f"anchor release {c['anchor_release']} exists", anchor is not None))
    if anchor:
        checks += check_release(anchor, ANCHOR_ASSETS, c, repo, c["activated_utc"], "anchor", download)
    if pol["state"] == "activated":
        checks.append((f"anchor release is the latest transition (latest: {latest})", latest == c["anchor_release"]))
        return checks
    rb = p["rollback"]
    rr = byname.get(rb["rollback_release"])
    checks.append((f"rollback release {rb['rollback_release']} exists", rr is not None))
    if rr:
        checks += check_release(rr, ROLLBACK_ASSETS, rb, repo, rb["rolled_back_utc"], "rollback", download)
    checks.append((f"rollback release is the latest transition (latest: {latest})", latest == rb["rollback_release"]))
    return checks


def main():
    slug = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("GITHUB_REPOSITORY") or "hourxiii-cloud/Zervan-Zero"
    try:
        rels = github_releases(slug)
        checks = check(REPO, rels, github_download)
    except Exception as exc:
        checks = [(f"could not establish the transition state from GitHub: {type(exc).__name__}: {exc}", False)]
    for c, ok in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {c}")
    res = bool(checks) and all(ok for _, ok in checks)
    print(f"ENVELOPE STATE ({slug}): {'PASS' if res else 'FAIL'}")
    return 0 if res else 1


if __name__ == "__main__":
    raise SystemExit(main())
