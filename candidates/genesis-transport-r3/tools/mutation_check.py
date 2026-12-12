"""Attack the candidate: apply one defect at a time to a temporary copy and require the named suite to FAIL.
The unmodified copy must PASS every suite first. Usage: mutation_check.py <out.json> [frozen model.py]"""
import json, os, shutil, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUITES = ["test_reference.py", "test_transport.py", "test_authenticated_interaction.py", "test_auth_first_regressions.py"]
MUTANTS = [
    ("M1 authentication checked after policy", "gtx/gate.py",
     "        # 1. Authentication first. Nothing else is evaluated or revealed before it.\n",
     "        if req.revolution != revolution or req.phase != phase:\n            return Decision(False, \"PHASE_MISMATCH\")\n", "test_auth_first_regressions.py"),
    ("M2 replay check removed", "gtx/gate.py",
     "        if req.nonce in self.used_nonces or req.nonce <= self.highest - REPLAY_WINDOW:\n            return Decision(False, \"REPLAY\")\n", "", "test_authenticated_interaction.py"),
    ("M3 loaded envelope not bound into HMAC", "gtx/gate.py",
     "req.nonce, env_hash, req.env_hash), \"sha384\")", "req.nonce, req.env_hash, req.env_hash), \"sha384\")", "test_authenticated_interaction.py"),
    ("M4 nonce committed on denial", "gtx/transport.py",
     "        d = self.gate.decide(self.revolution, self.phase, self.env_hash, req)\n",
     "        self.gate.commit(req)\n        d = self.gate.decide(self.revolution, self.phase, self.env_hash, req)\n", "test_authenticated_interaction.py"),
    ("M5 partial envelope delivered", "gtx/transport.py",
     "            if len(parts) != C.TRANSACTIONS:\n                self.stats[\"incomplete\"] += 1\n                continue\n",
     "            if len(parts) != C.TRANSACTIONS:\n                parts = {t: parts.get(t, bytes(C.TRANSACTION_BYTES)) for t in C.TRANSACTION_ORDER}\n", "test_transport.py"),
    ("M6 duplicate/late suppression removed", "gtx/transport.py",
     "            if r <= self.last:\n                self.stats[\"duplicate_or_late\"] += 1\n                continue\n", "", "test_transport.py"),
    ("M7 transaction emitted at the wrong phase", "gtx/transport.py",
     "if executed and self.phase % 8 == 0:", "if executed and self.phase % 8 == 1:", "test_transport.py"),
    ("M8 denial leaves revolution intact (idle does not withdraw)", "gtx/transport.py",
     "        if self.env is not None:\n            self.broken = True\n        mv, _ = self._record(False)",
     "        mv, _ = self._record(False)", "test_auth_first_regressions.py"),
    ("M9 retired 4,060-bit figure reintroduced", "gtx/constants.py",
     "ENVELOPE_BITS = 4096\n", "ENVELOPE_BITS = 4096\nLEGACY_BITS = 4060\n", "test_reference.py"),
    ("M10 seeded default keys restored (B-GTX-R1-01)", "gtx/transport.py",
     "        if not isinstance(keys, dict) or set(keys) != set(C.STREAMS):\n"
     "            raise ValueError(\"Link requires provisioned keys for exactly both streams (no default keys)\")\n",
     "        _r = random.Random(seed)\n"
     "        keys = keys or {C.STREAM_AB: _r.randbytes(48), C.STREAM_BA: _r.randbytes(48)}\n", "test_transport.py"),
    ("M11 shared default link id restored", "gtx/transport.py",
     "        if not isinstance(link_id, bytes) or len(link_id) != 48:\n"
     "            raise ValueError(\"Link requires a provisioned 48-byte link id (no default id)\")\n",
     "        link_id = link_id or bytes(range(48))\n", "test_transport.py"),
    ("M12 replay window pruning removed (unbounded memory)", "gtx/gate.py",
     "        if len(self.used_nonces) > 2 * REPLAY_WINDOW:", "        if False:", "test_transport.py"),
    ("M13 malformed request dereferenced in the denial audit", "gtx/transport.py",
     "getattr(req, \"nonce\", None), False, d.reason))", "req.nonce, False, d.reason))", "test_auth_first_regressions.py"),
    ("M14 gate validity window not validated", "gtx/gate.py",
     "        if not (_uint(valid_from, U64) and _uint(valid_until, U64)) or valid_from > valid_until:\n",
     "        if False:\n", "test_transport.py"),
    ("M15 signer identity override restored", "gtx/gate.py",
     "    def sign(self, revolution, phase, env_hash, nonce=None) -> Request:",
     "    def sign(self, revolution, phase, env_hash, nonce=None, link_id=None) -> Request:", "test_transport.py"),
    # R3: O-6 admission at Link construction
    ("M16 Link built without O-6 admission", "gtx/transport.py",
     "        self.o6_binding = o6.require(link_id, admissions, now)", "        self.o6_binding = None", "test_transport.py"),
    ("M17 admitted link id not compared with the Link id", "gtx/o6.py",
     "        if adm.link_id != link_id:\n", "        if False:\n", "test_transport.py"),
    ("M18 admission not re-confirmed against its trust store", "gtx/o6.py",
     "            binds.append(adm.confirm(store, now))", "            binds.append(adm.binding)", "test_transport.py"),
    ("M19 substitute admission objects accepted", "gtx/o6.py",
     "        if not isinstance(adm, O.Admission) or not isinstance(store, O.TrustStore):\n", "        if False:\n",
     "test_transport.py"),
]


def run(root, suite, model):
    args = [sys.executable, "-I", "-B", os.path.join(root, "tests", suite)] + ([model] if suite == "test_reference.py" and model else [])
    return subprocess.run(args, capture_output=True, text=True, timeout=600).returncode


def copy():
    d = tempfile.mkdtemp(prefix="gtx_mut_")
    for sub in ("gtx", "tests"):
        shutil.copytree(os.path.join(ROOT, sub), os.path.join(d, sub))
    return d


def main(out, model=None):
    rep = {"baseline": {}, "mutants": []}
    base = copy()
    for s in SUITES:
        rep["baseline"][s] = "PASS" if run(base, s, model) == 0 else "FAIL"
    shutil.rmtree(base)
    for name, f, old, new, suite in MUTANTS:
        d = copy()
        p = os.path.join(d, f)
        src = open(p).read()
        if src.count(old) != 1:
            rep["mutants"].append({"mutant": name, "result": "FAIL", "reason": "mutation target not found exactly once"})
            shutil.rmtree(d)
            continue
        open(p, "w").write(src.replace(old, new))
        rc = run(d, suite, model)
        rep["mutants"].append({"mutant": name, "suite": suite, "suite_exit": rc, "result": "PASS" if rc != 0 else "FAIL"})
        shutil.rmtree(d)
    rep["result"] = "PASS" if all(v == "PASS" for v in rep["baseline"].values()) and all(m["result"] == "PASS" for m in rep["mutants"]) else "FAIL"
    json.dump(rep, open(out, "w"), indent=2)
    print(rep["result"], [(m["mutant"].split()[0], m["result"]) for m in rep["mutants"]])
    return 0 if rep["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None))
