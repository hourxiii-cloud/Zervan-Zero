"""Central package index and extractor (Seat C, 2026-12-25; Human Gate ruling HG-2026-12-25-P1).

A package is the innermost ZIP named by a required unit's recorded Central location ("a.zip!dir/b.zip!member": the
package is "a.zip!dir/b.zip", the member is "member"). Under HG-2026-12-25-P1 each package lands in Zero intact,
byte-exact, at kit/layer1/packages/<name>/<member path exactly as inside the ZIP>, where <name> is the package ZIP's
file name without ".zip". PACKAGES.json lists every package with its full Central location, the package ZIP's SHA-256
and every member with its SHA-256, size and executable bit (from the ZIP's Unix mode; Git keeps only that bit); the gate checks every package folder against it (complete and exact).

  python3 -I -B packages.py build CENTRAL_CLONE OUT.json      # PACKAGES.json from Central (all refs; shallow refused)
  python3 -I -B packages.py extract CENTRAL_CLONE NAME ZERO    # write one package folder into a Zero tree

The index is deterministic: the same Central clone gives the same bytes. Each package must have exactly one version
across all refs (measured 2026-12-25: 83 packages, one version each); more than one stops the build, because which
version is authorized would be a Human Gate decision."""
import hashlib, io, json, os, re, subprocess, sys, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
REQUIRED = os.path.join(HERE, "REQUIRED_CENTRAL_488bbf9.json")
INDEX = os.path.join(HERE, "PACKAGES.json")
SCHEMA = "ZERVAN-CENTRAL-PACKAGES-v1"
PACKAGE_ROOT = "kit/layer1/packages/"
CENTRAL_COMMIT = "488bbf9468f41d248378730de90d125064471c5b"   # the register's source (REQUIRED_CENTRAL_488bbf9.json)
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.()+,-]*$")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def git(central, *a):
    cp = subprocess.run(["git", "-C", central, *a], capture_output=True)
    if cp.returncode != 0:
        raise SystemExit(f"git {' '.join(a[:2])} failed in {central!r}: {cp.stderr.decode('utf-8', 'replace').strip()[:200]}")
    return cp.stdout


def safe_member(p):
    segs = p.split("/")
    return (bool(p) and not p.startswith("/") and "\\" not in p and "\x00" not in p
            and all(s not in ("", ".", "..", ".git") for s in segs))


def prefixes(required):
    req = required["required"] if isinstance(required, dict) else required
    return sorted({r["central_location"].rsplit("!", 1)[0] for r in req if "!" in r["central_location"]})


def package_versions(central, prefix, commits, blob_cache):
    parts = prefix.split("!")
    top = parts[0]
    if top not in blob_cache:
        seen = set()
        for c in commits:
            out = subprocess.run(["git", "-C", central, "ls-tree", c, "--", top], capture_output=True).stdout.decode()
            for line in out.splitlines():
                meta, _, p = line.partition("\t")
                if p == top and meta.split()[1] == "blob":
                    seen.add(meta.split()[2])
        blob_cache[top] = sorted(seen)
    found = {}
    for b in blob_cache[top]:
        data = git(central, "cat-file", "blob", b)
        try:
            for member in parts[1:]:
                data = zipfile.ZipFile(io.BytesIO(data)).read(member)
            zipfile.ZipFile(io.BytesIO(data))
        except (KeyError, zipfile.BadZipFile):
            continue
        found[sha(data)] = data
    return found


def members_of(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    out, seen = [], set()
    for i in z.infolist():
        if i.is_dir():
            continue
        if not safe_member(i.filename):
            raise SystemExit(f"unsafe member path {i.filename!r}")
        if i.filename in seen:
            raise SystemExit(f"duplicate member {i.filename!r}")
        seen.add(i.filename)
        b = z.read(i)
        mode = (i.external_attr >> 16) & 0o777 if i.create_system == 3 else 0   # Unix mode, when the ZIP records one
        out.append({"path": i.filename, "sha256": sha(b), "size": len(b), "executable": bool(mode & 0o100)})
    dirs = {"/".join(p["path"].split("/")[:k]) for p in out for k in range(1, p["path"].count("/") + 1)}
    clash = sorted(dirs & seen)
    if clash:
        raise SystemExit(f"a member path is also a folder: {clash[:3]}")
    return sorted(out, key=lambda m: m["path"]), z


def name_of(prefix):
    base = prefix.rsplit("!", 1)[-1].rsplit("/", 1)[-1]
    if not base.lower().endswith(".zip"):
        raise SystemExit(f"package location does not end in a ZIP: {prefix!r}")
    return base[:-4]


def build(central, out_path):
    if git(central, "rev-parse", "--is-shallow-repository").decode().strip() != "false":
        raise SystemExit("refusing a shallow clone: every ref and commit is needed")
    if git(central, "rev-parse", "HEAD").decode().strip() != CENTRAL_COMMIT:
        raise SystemExit(f"Central must be checked out at {CENTRAL_COMMIT} (the register's source)")
    required = json.load(open(REQUIRED))
    commits = git(central, "rev-list", "--all").decode().split()
    cache, pkgs, names = {}, [], {}
    for prefix in prefixes(required):
        vers = package_versions(central, prefix, commits, cache)
        if len(vers) != 1:
            raise SystemExit(f"{prefix!r}: {len(vers)} versions in Central (exactly one required)")
        (zsha, data), = vers.items()
        name = name_of(prefix)
        if not NAME_RE.match(name):
            raise SystemExit(f"package name not allowed: {name!r}")
        if name in names:
            raise SystemExit(f"package name collision: {name!r} for {names[name]!r} and {prefix!r}")
        names[name] = prefix
        members, _ = members_of(data)
        pkgs.append({"name": name, "location": prefix, "zip_sha256": zsha, "members": members})
    doc = {"schema": SCHEMA, "central_commit": CENTRAL_COMMIT,
           "ruling": "HG-2026-12-25-P1", "root": PACKAGE_ROOT,
           "packages": sorted(pkgs, key=lambda p: p["name"])}
    tmp = out_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, indent=1, sort_keys=True, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, out_path)
    print(f"{len(pkgs)} packages, {sum(len(p['members']) for p in pkgs)} members -> {out_path}")


def extract(central, name, zero):
    idx = json.load(open(INDEX))
    pkg = next((p for p in idx["packages"] if p["name"] == name), None)
    if pkg is None:
        raise SystemExit(f"no package {name!r} in {INDEX}")
    commits = git(central, "rev-list", "--all").decode().split()
    vers = package_versions(central, pkg["location"], commits, {})
    if list(vers) != [pkg["zip_sha256"]]:
        raise SystemExit(f"Central's package ZIP does not match the index for {name!r}")
    members, z = members_of(vers[pkg["zip_sha256"]])
    if members != pkg["members"]:
        raise SystemExit(f"members differ from the index for {name!r}")
    dest = os.path.join(zero, PACKAGE_ROOT, name)
    if os.path.lexists(dest):
        raise SystemExit(f"{dest} already exists")
    q = zero                                       # PR-12 qualification X5b: never write through a symbolic link
    for part in PACKAGE_ROOT.rstrip("/").split("/"):
        q = os.path.join(q, part)
        if os.path.islink(q):
            raise SystemExit(f"{q} is a symbolic link; refusing to write through it")
    for m in members:
        p = os.path.join(dest, m["path"])
        os.makedirs(os.path.dirname(p), exist_ok=True)
        b = z.read(m["path"])
        assert sha(b) == m["sha256"]
        with open(p, "wb") as fh:
            fh.write(b)
        os.chmod(p, 0o755 if m["executable"] else 0o644)
    print(f"{name}: {len(members)} files written to {dest}")


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "build":
        build(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 5 and sys.argv[1] == "extract":
        extract(sys.argv[2], sys.argv[3], sys.argv[4])
    else:
        raise SystemExit(__doc__)
