"""Migration gate ratchet (PR-01). Runs the gate on this repository against kit/migration/REQUIRED_CENTRAL_488bbf9.json
with the Human Gate exclusions and rulings, prints the result by defect class against the recorded baseline, and exits:
  0  total defects are at or below the baseline (the gate itself may still be red: it is red until migration ends)
  1  total defects rose above the baseline (a change made the migration worse)
  2  the gate could not run
Usage: python3 -I -B kit/migration/gate_ratchet.py [--write-baseline]"""
import importlib.util, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
spec = importlib.util.spec_from_file_location("migration_gate", os.path.join(HERE, "migration_gate.py"))
G = importlib.util.module_from_spec(spec); spec.loader.exec_module(G)
load = lambda n: json.load(open(os.path.join(HERE, n)))
try:
    req = load("REQUIRED_CENTRAL_488bbf9.json")["required"]
    rep = G.gate(req, load("EXCLUSIONS.json"), load("RULINGS.json"), REPO)
except Exception as e:
    print(f"GATE COULD NOT RUN: {type(e).__name__}: {e}"); sys.exit(2)
total = sum(rep["by_class"].values())
bpath = os.path.join(HERE, "GATE_BASELINE.json")
if "--write-baseline" in sys.argv:
    json.dump({"total": total, "by_class": rep["by_class"], "required": rep["required"]}, open(bpath, "w"), indent=1)
    print(f"baseline written: {total} defects over {rep['required']} required units"); sys.exit(0)
base = json.load(open(bpath))
print(f"MIGRATION GATE: {rep['result']} — {total} defects over {rep['required']} required units (baseline {base['total']})")
for c in G.CLASSES:
    b, n = base["by_class"].get(c, 0), rep["by_class"].get(c, 0)
    if b or n: print(f"  {c:55} {b:5} -> {n:5}")
json.dump(rep, open(os.environ.get("GATE_REPORT", os.devnull), "w"), indent=1)
if total > base["total"]:
    print(f"RATCHET: FAIL — defects rose from {base['total']} to {total}"); sys.exit(1)
print(f"RATCHET: PASS — {'lowered by ' + str(base['total'] - total) if total < base['total'] else 'unchanged'}"); sys.exit(0)
