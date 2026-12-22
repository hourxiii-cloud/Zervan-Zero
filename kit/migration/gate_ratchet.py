"""Migration gate ratchet (PR-01). Runs the gate on this repository against kit/migration/REQUIRED_CENTRAL_488bbf9.json
with the Human Gate exclusions and rulings, compares with GATE_BASELINE.json and exits:
  0  no regression (the gate itself stays red until migration ends)
  1  regression: the required set changed, a requirement that was satisfied is now failing, or total defects rose
  2  the gate could not run (including an empty or unreadable required set)
Exclusions and rulings are consistency-checked by the gate, not authenticated: their authority is the Human Gate's merge
under branch protection. Any change to them is printed so reviewers see it.
Usage: python3 -I -B kit/migration/gate_ratchet.py [--write-baseline]"""
import hashlib, importlib.util, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
FILES = ("REQUIRED_CENTRAL_488bbf9.json", "EXCLUSIONS.json", "RULINGS.json")


def file_sha(name):
    return hashlib.sha256(open(os.path.join(HERE, name), "rb").read()).hexdigest()


def failing_map(rep):
    return {f["identity"]: f["class"] for f in rep["failures"]}


def compare(base, rep, hashes):
    """Return (regressions, notes). Pure, so the self-test can exercise it."""
    reg, notes = [], []
    if hashes[FILES[0]] != base["sha256"][FILES[0]]:
        reg.append(f"required set changed ({base['sha256'][FILES[0]][:12]}… → {hashes[FILES[0]][:12]}…): "
                   "the required set is fixed at PR-01; changing it needs a Human Gate ruling and a new baseline")
    for n in FILES[1:]:
        if hashes[n] != base["sha256"][n]:
            notes.append(f"{n} changed ({base['sha256'][n][:12]}… → {hashes[n][:12]}…): review it — authority is the Human Gate's merge")
    before, now = base["failing"], failing_map(rep)
    newly = sorted(i for i in now if i not in before)
    if newly:
        reg.append(f"{len(newly)} requirement(s) satisfied at baseline now fail, e.g. " +
                   "; ".join(f"{i} [{now[i][:3].strip()}]" for i in newly[:5]))
    moved = sorted(i for i in now if i in before and before[i] != now[i])
    if moved:
        notes.append(f"{len(moved)} requirement(s) changed defect class (still failing), e.g. " +
                     "; ".join(f"{i} {before[i][:3].strip()}→{now[i][:3].strip()}" for i in moved[:5]))
    total = sum(rep["by_class"].values())
    if total > base["total"]:
        reg.append(f"total defects rose from {base['total']} to {total}")
    return reg, notes


def main():
    spec = importlib.util.spec_from_file_location("migration_gate", os.path.join(HERE, "migration_gate.py"))
    G = importlib.util.module_from_spec(spec); spec.loader.exec_module(G)
    try:
        load = lambda n: json.load(open(os.path.join(HERE, n)))
        req = load(FILES[0])["required"]
        rep = G.gate(req, load(FILES[1]), load(FILES[2]), REPO)
    except Exception as e:
        print(f"GATE COULD NOT RUN: {type(e).__name__}: {e}"); return 2
    hashes = {n: file_sha(n) for n in FILES}
    total = sum(rep["by_class"].values())
    bpath = os.path.join(HERE, "GATE_BASELINE.json")
    if "--write-baseline" in sys.argv:
        json.dump({"total": total, "by_class": rep["by_class"], "required": rep["required"], "sha256": hashes,
                   "failing": failing_map(rep)}, open(bpath, "w"), indent=1, sort_keys=True)
        print(f"baseline written: {total} defects over {rep['required']} required units"); return 0
    base = json.load(open(bpath))
    print(f"MIGRATION GATE: {rep['result']} — {total} defects over {rep['required']} required units (baseline {base['total']})")
    for c in G.CLASSES:
        b, n = base["by_class"].get(c, 0), rep["by_class"].get(c, 0)
        if b or n:
            print(f"  {c:75} {b:5} -> {n:5}")
    if os.environ.get("GATE_REPORT"):
        json.dump(rep, open(os.environ["GATE_REPORT"], "w"), indent=1)
    reg, notes = compare(base, rep, hashes)
    for n in notes:
        print("NOTE:", n)
    if reg:
        for r in reg:
            print("REGRESSION:", r)
        print("RATCHET: FAIL"); return 1
    print(f"RATCHET: PASS — {'lowered by ' + str(base['total'] - total) if total < base['total'] else 'no change'}; "
          "no requirement regressed; required set unchanged")
    return 0


if __name__ == "__main__":
    sys.exit(main())
