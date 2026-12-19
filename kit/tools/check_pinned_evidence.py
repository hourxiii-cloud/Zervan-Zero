#!/usr/bin/env python3
"""Pinned-evidence check for slim Zero.

Every JSON record in the assembled Layer 1 tree (layer1/ + kit/layer1/) that pins a file by SHA-256
is resolved, and the bytes found are hashed. This is the "resolve inherited dependencies through the
registered source paths and preserved hash references" step of the Layer 1 initiation statement.

    python3 -I -B kit/tools/check_pinned_evidence.py <assembled_root> <kit/PINNED_EVIDENCE_RECORD.json>

A reference resolves when a file with the pinned SHA-256 is found at the pinned path, taken from the
repository root or from any folder above the record (records inside a package use package-relative
paths). Each reference ends in one of three states:
  MATCH     the pinned bytes are present.
  MISMATCH  a file is at the path but its bytes differ (an older pin, superseded by a later record).
  MISSING   no file at the path.
Every MISMATCH and MISSING must be listed, with its reason, in PINNED_EVIDENCE_RECORD.json. An unlisted
one fails the check, and so does a listed one that no longer occurs, so the record stays exact.
Exit 0 = PASS, 1 = FAIL. Nothing is written.
"""
import hashlib
import json
import os
import re
import sys

HEX = re.compile(r"^[0-9a-f]{64}$")
PATHKEYS = ("path", "file", "filename", "artifact", "archive", "source", "transport", "zip", "location")


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def pins(root):
    out = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x != ".git"]
        for f in files:
            if not f.endswith(".json"):
                continue
            src = os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/")
            try:
                with open(os.path.join(d, f), encoding="utf-8") as fh:
                    obj = json.load(fh)
            except Exception:
                continue

            def walk(o):
                if isinstance(o, dict):
                    h = o.get("sha256")
                    if isinstance(h, str) and HEX.match(h):
                        for k, v in o.items():
                            if isinstance(v, str) and k in PATHKEYS:
                                out.append((src, v, h))
                    for k, v in o.items():
                        if isinstance(v, str) and HEX.match(v) and k.endswith("_sha256"):
                            base = k[: -len("_sha256")]
                            for pk in (base, base + "_path", base + "_file"):
                                if isinstance(o.get(pk), str):
                                    out.append((src, o[pk], v))
                    for v in o.values():
                        walk(v)
                elif isinstance(o, list):
                    for v in o:
                        walk(v)

            walk(obj)
    return out


def resolve(root, src, ref, h):
    rel = ref.lstrip("/")
    if not re.search(r"[./]", rel):
        return None  # a status word, not a path
    bases = [""]
    d = os.path.dirname(src)
    while d:
        bases.append(d)
        d = os.path.dirname(d)
    cands = [os.path.join(b, rel) for b in bases]
    found = [c for c in cands if os.path.isfile(os.path.join(root, c))]
    for c in found:
        if sha(os.path.join(root, c)) == h:
            return ("MATCH", c)
    if found:
        return ("MISMATCH", found[0])
    return ("MISSING", rel)


def main():
    root, record_path = sys.argv[1], sys.argv[2]
    with open(record_path, encoding="utf-8") as fh:
        record = json.load(fh)
    listed = {(e["record"], e["reference"], e["sha256"]): e for e in record["exceptions"]}
    counts = {"MATCH": 0, "MISMATCH": 0, "MISSING": 0}
    seen, problems, hit = set(), [], set()
    for src, ref, h in pins(root):
        key = (src, ref, h)
        if key in seen:
            continue
        seen.add(key)
        r = resolve(root, src, ref, h)
        if r is None:
            continue
        state, where = r
        counts[state] += 1
        if state == "MATCH":
            continue
        e = listed.get(key)
        if e is None:
            problems.append(f"UNLISTED {state}: {ref} (sha256 {h[:16]}…) pinned by {src}")
        elif e["state"] != state:
            problems.append(f"STATE CHANGED {e['state']} -> {state}: {ref} pinned by {src}")
        else:
            hit.add(key)
    for key, e in listed.items():
        if key not in hit:
            problems.append(f"LISTED BUT NOT OCCURRING (update the record): {e['reference']} pinned by {e['record']}")
    print(f"PINNED EVIDENCE: {counts['MATCH']} resolved, {counts['MISMATCH']} superseded, "
          f"{counts['MISSING']} absent; {len(listed)} recorded exceptions")
    if problems:
        print("PINNED EVIDENCE: FAIL")
        for p in problems:
            print(" -", p)
        return 1
    print("PINNED EVIDENCE: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
