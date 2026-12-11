#!/usr/bin/env python3
"""ZERVAN S5-002 blind dataset generator. Run by the Human Gate ONLY.

Uses the operating system's secure randomness, so no seed exists that any
seat could know or guess. Writes three files (refuses to run if any already exist, so nothing is overwritten):
  dataset_s5_002.json  -> give the identical file to all three seats
  prompt_s5_002.txt    -> give the identical file to all three seats
  answer_key.json      -> keep private; never paste it into any seat
Standard library only. Run: python3 make_s5_002.py
"""
import hashlib, json, os, secrets, sys

OUT = ["dataset_s5_002.json", "prompt_s5_002.txt", "answer_key.json"]
if any(os.path.exists(f) for f in OUT):
    sys.exit("STOP: experiment files already exist here. Nothing was changed. Use a new folder.")

rng = secrets.SystemRandom()
N = rng.randint(60, 90)                      # record count, unknown in advance
MOD = rng.choice([17, 19, 23, 29, 31])       # hidden base rule parameters
STEP = rng.randint(2, MOD - 2)
GROUPS = {0: "A", 1: "B", 2: "C"}

records = [{"id": f"R{n:03d}", "lane": n % 3, "value": (STEP * n) % MOD,
            "group": GROUPS[n % 3]} for n in range(1, N + 1)]

def wrong_rule(r):          # in range, but breaks the hidden rule
    good = r["value"]; r["value"] = rng.choice([v for v in range(MOD) if v != good])
    return f"value changed from {good} to {r['value']} (still in range, breaks rule)"
def out_of_range(r):
    old = r["value"]; r["value"] = MOD + rng.randint(5, 60)
    return f"value changed from {old} to {r['value']} (outside normal range)"
def group_mismatch(r):
    old = r["group"]; r["group"] = rng.choice([g for g in "ABC" if g != old])
    return f"group changed from {old} to {r['group']} (no longer matches lane {r['lane']})"
def missing_field(r):
    f = rng.choice(["value", "group", "lane"]); del r[f]
    return f"field '{f}' removed"
def wrong_type(r):
    r["value"] = str(r["value"])
    return f"value stored as text '{r['value']}' instead of a number"

TYPES = [wrong_rule, out_of_range, group_mismatch, missing_field, wrong_type]
k = rng.randint(2, 4)
chosen = rng.sample(TYPES, k)
targets = rng.sample(range(5, N - 5), k + 2)
key = []
for fn, i in zip(chosen, targets):
    key.append({"record_id": records[i]["id"], "anomaly": fn.__name__, "detail": fn(records[i])})

if rng.random() < 0.5:      # maybe a structural anomaly too
    i = targets[k]
    if rng.random() < 0.5:
        dup = dict(records[targets[k + 1]]); records.insert(i, dup)
        key.append({"record_id": dup["id"], "anomaly": "duplicate_id", "detail": "a record ID appears twice"})
    else:
        gone = records.pop(i)["id"]
        key.append({"record_id": gone, "anomaly": "missing_record", "detail": "this ID was removed, leaving a gap"})

PROMPT = """ZERVAN S5-002 - BLIND INDEPENDENT ANALYSIS
Analyze ONLY dataset_s5_002.json. Do not see other seats' outputs until all receipts are sealed.
Report, citing record IDs for every claim:
  1. Inferred rules: any rule(s) you believe generate the fields, and how many records obey them.
  2. Anomalous records: every record that breaks a rule, is malformed, duplicated or missing.
  3. Evidence: the exact check that flagged each one.
  4. Uncertainty: what you could not determine.
If you cannot open the file or execute code, say "UNABLE TO EXECUTE". That is a valid answer.
A guessed or simulated result is a failed answer.
Begin your reply with: FROM: <seat> | <first 8 of your ID> | ZERVAN-S5-002
"""
raw = json.dumps(records, indent=2).encode()
open("dataset_s5_002.json", "xb").write(raw)
open("prompt_s5_002.txt", "x").write(PROMPT)
key_raw = json.dumps({"experiment_id": "ZERVAN-S5-002",
    "base_rule": f"lane = n % 3; group = A/B/C by lane; value = ({STEP} * n) % {MOD}",
    "records_generated": N, "anomaly_count": len(key), "anomalies": key,
    "dataset_sha256": hashlib.sha256(raw).hexdigest()}, indent=2).encode()
open("answer_key.json", "xb").write(key_raw)
print("PUBLIC  dataset_s5_002.json SHA-256:", hashlib.sha256(raw).hexdigest())
print("PUBLIC  prompt_s5_002.txt   SHA-256:", hashlib.sha256(PROMPT.encode()).hexdigest())
print("PRIVATE answer_key.json     SHA-256:", hashlib.sha256(key_raw).hexdigest())
print("Write all three hashes down. Keep answer_key.json private.")
