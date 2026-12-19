#!/usr/bin/env python3
"""Pinned-evidence check for slim Zero.

Resolves every SHA-256 value in every JSON record of the assembled Layer 1 tree (layer1/ + kit/layer1/).
This is the "resolve inherited dependencies through the registered source paths and preserved hash
references" step of the Layer 1 initiation statement, made exhaustive: no SHA-256 value is skipped.

    python3 -I -B kit/tools/check_pinned_evidence.py <assembled_root> <kit/PINNED_EVIDENCE_RECORD.json> [<archive_dir>]

<archive_dir> (kit/historical_pins) holds superseded historical versions copied from the Central archive. It is
not part of the assembled tree and does not change any classification; a record entry that names
"bytes_in_kit_archive" is confirmed against it.

Each SHA-256 value (64 lowercase hex characters, under any key, or as the value of a key that is itself a
path) is classified:
  MATCH        it names a file (by a path paired with it) and that file has these bytes.
  MEMBER_MATCH it names a member of a transport archive ("*in_transport" keys) and the member has these bytes.
  FOUND        it has no paired path, and a file with these bytes is in the tree (or inside an archive in it).
  MISMATCH     its paired path exists in the tree with different bytes.
  MISSING      its paired path does not exist in the tree.
  UNRESOLVED   it has no paired path and no file in the tree has these bytes.
MATCH, MEMBER_MATCH and FOUND pass. Every MISMATCH, MISSING and UNRESOLVED must be listed in the record
with a non-empty reason; where the entry names "bytes_in_tree", the checker confirms those bytes are
there. An unlisted one fails, a listed one that no longer occurs fails, and so does an
unreadable JSON record or a path that leaves the tree. Exit 0 = PASS, 1 = FAIL. Nothing is written.

Pairing: within one JSON object, a SHA-256 value under key K is paired with
  - every sibling string value that looks like a file reference, when K is "sha256"; or
  - the sibling whose key is K without "_sha256" (or that stem plus "_path", "_file", "_archive",
    "_zip"), when K ends in "_sha256"; or
  - K itself, when K looks like a file reference.
A reference resolves from the tree root or from any folder above the record (package-relative paths).
"""
import hashlib
import io
import json
import os
import re
import sys
import zipfile

HEX = re.compile(r"^[0-9a-f]{64}$")
FILEISH = re.compile(r"(/|\.[A-Za-z][A-Za-z0-9]{0,7}$|^VERSION$|^README$|^Makefile$)")
STEM_SUFFIXES = ("", "_path", "_file", "_archive", "_zip")


def safe(text):
    """Printable single line: control characters (newlines included) are escaped, so record content cannot
    start a new output line such as a CI workflow command."""
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in str(text))


def sha_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha(p):
    with open(p, "rb") as f:
        return sha_bytes(f.read())


def inside(root, rel):
    full = os.path.normpath(os.path.join(root, rel))
    return full == root or full.startswith(root + os.sep)


def bases_of(src):
    out = [""]
    d = os.path.dirname(src)
    while d:
        out.append(d)
        d = os.path.dirname(d)
    return out


def collect(root):
    """Yield (record, key_path, sha, kind, ref, transport) for every SHA-256 value; and read errors."""
    items, errors = [], []
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if x != ".git")
        for f in sorted(files):
            if not f.endswith(".json"):
                continue
            src = os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/")
            try:
                with open(os.path.join(d, f), encoding="utf-8") as fh:
                    obj = json.load(fh)
            except Exception as exc:
                errors.append(f"unreadable JSON record {src}: {type(exc).__name__}")
                continue

            def walk(o, kp, transport):
                if isinstance(o, dict):
                    # a transport archive named in this object applies to "*in_transport" members below it
                    for k, v in o.items():
                        if isinstance(v, dict) and isinstance(v.get("path"), str) and v["path"].endswith(".zip") \
                                and "transport" in k:
                            transport = v["path"]
                    for k, v in o.items():
                        here = f"{kp}/{k}"
                        if isinstance(v, str) and HEX.match(v):
                            refs = []
                            member = None
                            if k == "sha256":
                                for k2, v2 in o.items():
                                    if k2 == k or not isinstance(v2, str) or HEX.match(v2):
                                        continue
                                    if "in_transport" in k2:
                                        member = v2
                                    elif FILEISH.search(v2) and len(v2) < 400 and "\n" not in v2:
                                        refs.append(v2)
                            elif k.endswith("_sha256") or k.endswith("_sha256_before") or k.endswith("_sha256_after"):
                                stem = k.split("_sha256")[0]
                                for suf in STEM_SUFFIXES:
                                    v2 = o.get(stem + suf)
                                    if isinstance(v2, str) and not HEX.match(v2) and FILEISH.search(v2):
                                        refs.append(v2)
                            elif FILEISH.search(k):
                                refs.append(k)
                            if member is not None:
                                items.append((src, here, v, "member", member, transport))
                            elif refs:
                                for r in dict.fromkeys(refs):
                                    items.append((src, here, v, "path", r, None))
                            else:
                                items.append((src, here, v, "unpaired", None, None))
                        else:
                            walk(v, here, transport)
                elif isinstance(o, list):
                    for i, v in enumerate(o):
                        walk(v, f"{kp}[{i}]", transport)

            walk(obj, "", None)
    return items, errors


def index_zip(data, label, by_hash, depth=0):
    """Index archive members (nested archives too) so a digest of a packaged file is found."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return
    for n in z.namelist():
        if n.endswith("/"):
            continue
        b = z.read(n)
        by_hash.setdefault(sha_bytes(b), []).append(f"{label}!{n}")
        if n.endswith(".zip") and depth < 3:
            index_zip(b, f"{label}!{n}", by_hash, depth + 1)


def classify(root, by_hash, item):
    src, kp, h, kind, ref, transport = item
    if kind == "unpaired":
        hits = by_hash.get(h)
        return ("FOUND", hits[0]) if hits else ("UNRESOLVED", None)
    if kind == "member":
        if not transport:
            return ("MISSING", ref)
        for b in bases_of(src):
            zp = os.path.join(b, transport.lstrip("/"))
            if not inside(root, zp):
                return ("OUTSIDE", zp)
            if os.path.isfile(os.path.join(root, zp)):
                try:
                    z = zipfile.ZipFile(os.path.join(root, zp))
                    names = [n for n in z.namelist() if n == ref or n.endswith("/" + ref)]
                    if any(sha_bytes(z.read(n)) == h for n in names):
                        return ("MEMBER_MATCH", f"{zp}!{ref}")
                    return ("MISMATCH" if names else "MISSING", f"{zp}!{ref}")
                except zipfile.BadZipFile:
                    return ("MISMATCH", zp)
        return ("MISSING", transport)
    rel = ref.lstrip("/")
    found = []
    for b in bases_of(src):
        c = os.path.join(b, rel)
        if not inside(root, c):
            return ("OUTSIDE", c)
        if os.path.isfile(os.path.join(root, c)):
            found.append(c)
    for c in found:
        if sha(os.path.join(root, c)) == h:
            return ("MATCH", c)
    return ("MISMATCH", found[0]) if found else ("MISSING", rel)


def main():
    root = os.path.normpath(os.path.abspath(sys.argv[1]))
    with open(sys.argv[2], encoding="utf-8") as fh:
        record = json.load(fh)
    problems = []
    listed = {}
    for e in record["exceptions"]:
        key = (e["record"], e["key"], e["sha256"])
        if not str(e.get("reason", "")).strip():
            problems.append(f"RECORD ENTRY WITHOUT REASON: {e['record']} {e['key']}")
        listed[key] = e
    by_hash = {}
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x != ".git"]
        for f in files:
            p = os.path.join(d, f)
            rel = os.path.relpath(p, root).replace(os.sep, "/")
            by_hash.setdefault(sha(p), []).append(rel)
            if f.endswith(".zip"):
                index_zip(open(p, "rb").read(), rel, by_hash)
    archive_hash = {}
    if len(sys.argv) > 3:
        adir = os.path.normpath(os.path.abspath(sys.argv[3]))
        repo = os.path.dirname(os.path.dirname(adir))
        for d, dirs, files in os.walk(adir):
            for f in files:
                p = os.path.join(d, f)
                archive_hash.setdefault(sha(p), []).append(os.path.relpath(p, repo).replace(os.sep, "/"))
    for key, e in listed.items():
        if e.get("bytes_in_kit_archive") and e["bytes_in_kit_archive"] not in archive_hash.get(key[2], []):
            problems.append(f"KIT ARCHIVE COPY MISSING OR WRONG: {e['bytes_in_kit_archive']} for sha256 {key[2][:16]}…")
        if e.get("bytes_in_tree") and e["bytes_in_tree"] not in by_hash.get(key[2], []):
            problems.append(f"RECORDED LOCATION WRONG: {e['bytes_in_tree']} does not hold sha256 {key[2][:16]}…")
    items, errors = collect(root)
    problems += errors
    counts, hit, states = {}, set(), {}
    for it in items:
        state, where = classify(root, by_hash, it)
        src, kp, h = it[0], it[1], it[2]
        key = (src, kp, h)
        # one SHA-256 value paired with several references passes if any reference matches
        prev = states.get(key)
        rank = {"MATCH": 0, "MEMBER_MATCH": 0, "FOUND": 0, "MISMATCH": 1, "MISSING": 2, "UNRESOLVED": 3, "OUTSIDE": 4}
        if prev is None or rank[state] < rank[prev[0]]:
            states[key] = (state, where, it)
    for key, (state, where, it) in states.items():
        counts[state] = counts.get(state, 0) + 1
        if state in ("MATCH", "MEMBER_MATCH", "FOUND"):
            continue
        if state == "OUTSIDE":
            problems.append(f"PATH LEAVES THE TREE: {where} pinned by {key[0]} {key[1]}")
            continue
        e = listed.get(key)
        if e is None:
            problems.append(f"UNLISTED {state}: {it[4] or '(no path)'} sha256 {key[2][:16]}… at {key[0]} {key[1]}")
        elif e["state"] != state:
            problems.append(f"STATE CHANGED {e['state']} -> {state}: {key[0]} {key[1]}")
        else:
            hit.add(key)
    for key, e in listed.items():
        if key not in hit:
            problems.append(f"LISTED BUT NOT OCCURRING (update the record): {e['record']} {e['key']}")
    total = sum(counts.values())
    summary = ", ".join(f"{k} {counts[k]}" for k in sorted(counts))
    print(f"PINNED EVIDENCE: {total} SHA-256 values checked ({summary}); {len(listed)} recorded exceptions")
    if problems:
        print("PINNED EVIDENCE: FAIL")
        for p in problems:
            print(" -", safe(p))
        return 1
    print("PINNED EVIDENCE: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
