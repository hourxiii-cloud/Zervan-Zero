"""Verify frozen Zervan packages brought into this repository against the frozen R8 manifest.

  python3 -I -B kit/tools/verify_zero.py list
  python3 -I -B kit/tools/verify_zero.py zip <package.zip>
  python3 -I -B kit/tools/verify_zero.py extract <package.zip> <extracted_dir>

`zip`     : the zip's SHA-256 must equal a source hash recorded in the R8 manifest.
`extract` : additionally, every file in the zip must exist byte-for-byte under <extracted_dir>.
            A nested zip may be left as a .zip file, or extracted into a folder with the same path minus
            ".zip"; when that folder exists it is verified recursively the same way.
            Files in <extracted_dir> that are not in the zip are reported as EXTRA (fail).
Exit 0 = PASS, 1 = FAIL, 2 = manifest integrity failure. Nothing is modified."""
import hashlib
import io
import json
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # slim layout: kit/tools/ -> repo root
MANIFEST = os.path.join(ROOT, "manifests",
                        "ZERVAN_51_1_0_RevB_MOBILE_MANIFEST_WITH_VISUAL_INVENTORY_R8_FULL_CLEAN_FREEZE_AJ.json")
MANIFEST_SHA256 = "e80397429ab87d41e911a3ef59fa87a9502bb2dd1ea5694a8e683f01df4a99c0"  # R8, FULL AND CLEAN FREEZE (AJ)


def sha256(b):
    return hashlib.sha256(b).hexdigest()


def load_manifest():
    raw = open(MANIFEST, "rb").read()
    if sha256(raw) != MANIFEST_SHA256:
        print("MANIFEST INTEGRITY FAIL: R8 manifest hash does not match the pinned value")
        sys.exit(2)
    m = json.loads(raw)
    table = {}
    for a in m["mobile_archives"]:
        for s in a["source_files"]:
            table[s["sha256"]] = s
    return m, table


def compare_zip(zbytes, directory, prefix=""):
    """Return list of problems comparing zip members to files under directory."""
    problems = []
    z = zipfile.ZipFile(io.BytesIO(zbytes))
    members = {}
    for info in z.infolist():
        if info.is_dir():
            continue
        name = info.filename
        if name.startswith("/") or ".." in name.split("/"):
            problems.append("UNSAFE PATH in zip: %s%s" % (prefix, name))
            continue
        members[name] = info
    for name, info in members.items():
        data = z.read(info)
        path = os.path.join(directory, *name.split("/"))
        if os.path.isfile(path):
            if sha256(open(path, "rb").read()) != sha256(data):
                problems.append("MISMATCH %s%s" % (prefix, name))
        else:
            folder = path[:-4] if name.lower().endswith(".zip") else None
            if folder and os.path.isdir(folder):
                pass  # verified below as an extracted nested zip
            else:
                problems.append("MISSING %s%s" % (prefix, name))
        if name.lower().endswith(".zip"):
            folder = path[:-4]
            if os.path.isdir(folder):
                problems += compare_zip(data, folder, prefix + name + "!/")
    expected = set()
    for name in members:
        expected.add(os.path.normpath(os.path.join(directory, *name.split("/"))))
    nested_dirs = [os.path.normpath(os.path.join(directory, *n.split("/")))[:-4]
                   for n in members if n.lower().endswith(".zip")]
    for dp, dn, fn in os.walk(directory):
        if any(os.path.normpath(dp) == d or os.path.normpath(dp).startswith(d + os.sep) for d in nested_dirs):
            continue
        for f in fn:
            p = os.path.normpath(os.path.join(dp, f))
            if p not in expected:
                problems.append("EXTRA %s%s" % (prefix, os.path.relpath(p, directory)))
    return problems


def main(argv):
    if not argv or argv[0] not in ("list", "zip", "extract"):
        print(__doc__)
        return 64
    m, table = load_manifest()
    if argv[0] == "list":
        for h, s in table.items():
            print("%-40s %-24s %s  %s" % (s["role"], s["status"], h[:16], s["original_filename"]))
        print("instantiation_set:", ", ".join(x[:8] for x in m["instantiation_set"]))
        return 0
    zbytes = open(argv[1], "rb").read()
    h = sha256(zbytes)
    s = table.get(h)
    if s is None:
        print("FAIL: %s (sha256 %s) is not a source package in the R8 manifest" % (argv[1], h))
        return 1
    tag = " [INSTANTIATION SET]" if h in m["instantiation_set"] else ""
    print("ZIP PASS: %s = %s (%s)%s" % (os.path.basename(argv[1]), s["role"], s["status"], tag))
    if argv[0] == "zip":
        return 0
    probs = compare_zip(zbytes, argv[2])
    if probs:
        print("EXTRACT FAIL: %d problem(s)" % len(probs))
        for p in probs[:200]:
            print("  " + p)
        return 1
    print("EXTRACT PASS: every file in %s is present byte-for-byte under %s" % (os.path.basename(argv[1]), argv[2]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
