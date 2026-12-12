"""Suite 1 — Rev-B reference figures, timing, rotation closure, frozen-model cross-check, retired figures absent.
Usage: test_reference.py [frozen skyfall/model.py]   (the frozen file is parsed, never executed)"""
import ast, hashlib, json, math, os, random, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from fractions import Fraction
from gtx import constants as C, envelope as E

checks = {}
def check(name, ok):
    checks[name] = bool(ok)
    if not ok:
        raise AssertionError(name)

# Allocation
check("envelope_bytes_bits", C.ENVELOPE_BYTES == 512 and C.ENVELOPE_BITS == 4096 and C.ENVELOPE_BYTES * 8 == C.ENVELOPE_BITS)
check("transactions_4x128", C.TRANSACTIONS * C.TRANSACTION_BYTES == C.ENVELOPE_BYTES)
check("slots_128x4", C.SLOTS * C.SLOT_BYTES == C.ENVELOPE_BYTES and C.SLOTS_PER_TRANSACTION * C.TRANSACTIONS == C.SLOTS)
check("allocation_381_127_4", (C.PAYLOAD_BYTES, C.IDENTITY_BYTES, C.TURNOVER_BYTES) == (381, 127, 4))
check("allocation_sum", C.PAYLOAD_BYTES + C.IDENTITY_BYTES + C.TURNOVER_BYTES == C.ENVELOPE_BYTES)
check("bits_3048_1016_32", (C.PAYLOAD_BYTES * 8, C.IDENTITY_BYTES * 8, C.TURNOVER_BYTES * 8) == (3048, 1016, 32))
check("turnover_slot_127_in_T4", C.TURNOVER_SLOT == 127 and C.TURNOVER_SLOT // C.SLOTS_PER_TRANSACTION == 3)
# Timing (exact rationals)
check("movement_1542", C.MOVEMENT_HZ == 1542)
check("revolution_48_1875", C.REVOLUTION_HZ == Fraction(771, 16) and float(C.REVOLUTION_HZ) == 48.1875)
check("stroke_96_375", C.STROKE_HZ == Fraction(771, 8))
check("transaction_192_75", C.TRANSACTION_HZ == Fraction(771, 4))
check("identities", C.REVOLUTION_HZ * 32 == C.MOVEMENT_HZ and C.TRANSACTION_HZ * 8 == C.MOVEMENT_HZ and C.STROKE_HZ * 16 == C.MOVEMENT_HZ)
check("bit_rate_per_direction", C.ENVELOPE_BITS * C.REVOLUTION_HZ == 197376 and C.PAYLOAD_BYTES * 8 * C.REVOLUTION_HZ == Fraction(293751, 2))
check("phase_11_25", C.PHASE_DEGREES == Fraction(45, 4) and C.PHASE_DEGREES * 32 == 360)
check("quarters", C.QUARTERS == {"N": (1, 8), "E": (9, 16), "S": (17, 24), "W": (25, 32)})
check("cardinals", C.CARDINALS == {"N": 1, "E": 9, "S": 17, "W": 25})

# Rotation closure (pure Python; extrinsic xyz with equal axis angles, as in the Nov 21 reference model)
def rx(a): c, s = math.cos(a), math.sin(a); return [[1, 0, 0], [0, c, -s], [0, s, c]]
def ry(a): c, s = math.cos(a), math.sin(a); return [[c, 0, s], [0, 1, 0], [-s, 0, c]]
def rz(a): c, s = math.cos(a), math.sin(a); return [[c, -s, 0], [s, c, 0], [0, 0, 1]]
def mm(a, b): return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
def ang(m): return math.degrees(math.acos(max(-1.0, min(1.0, (m[0][0] + m[1][1] + m[2][2] - 1) / 2))))
target = math.radians(11.25)
lo, hi = 0.0, math.radians(11.25)  # solve equal per-axis angle giving an 11.25 degree step
for _ in range(200):
    mid = (lo + hi) / 2
    if ang(mm(rz(mid), mm(ry(mid), rx(mid)))) < 11.25: lo = mid
    else: hi = mid
A = (lo + hi) / 2
R = mm(rz(A), mm(ry(A), rx(A)))
P = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
for _ in range(32): P = mm(R, P)
check("per_axis_angle_6_628", abs(math.degrees(A) - 6.628001690075734) < 1e-9)
check("step_11_25", abs(ang(R) - 11.25) < 1e-9)
check("closure_32", max(abs(P[i][j] - (i == j)) for i in range(3) for j in range(3)) < 1e-9)
check("orthogonal_det1", abs(R[0][0]*(R[1][1]*R[2][2]-R[1][2]*R[2][1]) - R[0][1]*(R[1][0]*R[2][2]-R[1][2]*R[2][0]) + R[0][2]*(R[1][0]*R[2][1]-R[1][1]*R[2][0]) - 1) < 1e-12)

# Serialization round trips
rng = random.Random(20261211)
for i in range(1000):
    ident, pay, turn = rng.randbytes(127), rng.randbytes(381), rng.randbytes(4)
    env = E.pack(ident, pay, turn)
    check("roundtrip_%d" % i, E.unpack(env) == (ident, pay, turn) and E.join(E.split(env)) == env
          and env[508:512] == turn and env[0] == ident[0] and env[1:4] == pay[0:3])
for n, args in enumerate([(126, 381, 4), (128, 381, 4), (127, 380, 4), (127, 382, 4), (127, 381, 3), (127, 381, 5)]):
    try: E.pack(bytes(args[0]), bytes(args[1]), bytes(args[2])); ok = False
    except ValueError: ok = True
    check("allocation_rejected_%d" % n, ok)

# Retired figures must not appear as numeric literals in the transport code
retired = {4060, 4064, 4080, 2040, 460}
found = []
for f in sorted(os.listdir(os.path.join(ROOT, "gtx"))):
    if f.endswith(".py"):
        for node in ast.walk(ast.parse(open(os.path.join(ROOT, "gtx", f)).read())):
            if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and node.value in retired:
                found.append((f, node.value))
check("retired_figures_absent", not found)

# Frozen model cross-check
frozen = {"result": "NOT RUN", "reason": "frozen model path not supplied"}
if len(sys.argv) > 1 and sys.argv[1]:
    src = open(sys.argv[1], "rb").read()
    rb = None
    for node in ast.parse(src.decode()).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "REV_B" for t in node.targets):
            rb = ast.literal_eval(node.value)
    check("frozen_REV_B_found", rb is not None)
    b = E.budget()
    check("frozen_envelope", rb["envelope_bytes"] == 512 and rb["envelope_bits"] == 4096)
    check("frozen_transactions", rb["transactions"] == 4 and rb["transaction_bytes"] == 128 and rb["slots_per_transaction"] == 32)
    check("frozen_slot", rb["slot_bytes"] == 4 and rb["identity_bytes_per_data_slot"] == 1 and rb["payload_bytes_per_data_slot"] == 3)
    check("frozen_revolution_bits", (rb["payload_bits_per_revolution"], rb["identity_bits_per_revolution"], rb["turnover_bits_per_revolution"]) == (3048, 1016, 32))
    check("frozen_timing", Fraction(rb["movement_hz"]) == C.MOVEMENT_HZ and Fraction(rb["revolution_hz"]) == C.REVOLUTION_HZ
          and Fraction(rb["stroke_hz"]) == C.STROKE_HZ and Fraction(rb["transaction_hz"]) == C.TRANSACTION_HZ
          and rb["movements_per_revolution"] == 32 and Fraction(rb["phase_degrees"]) == C.PHASE_DEGREES)
    check("frozen_quarters", {k: tuple(v) for k, v in rb["quarter_ranges"].items()} == C.QUARTERS and rb["cardinals"] == C.CARDINALS)
    for t, q in (("T1", "N"), ("T2", "E"), ("T3", "S"), ("T4", "W")):
        l = rb["transaction_layouts"][t]
        check("frozen_layout_" + t, l["quarter"] == q and l["anchor_phase"] == C.CARDINALS[q]
              and C.TRANSACTION_OF_QUARTER[q] == t
              and (l["identity_bits"], l["payload_bits"], l["turnover_bits"]) == (b[t]["identity_bits"], b[t]["payload_bits"], b[t]["turnover_bits"]))
    check("frozen_turnover_slot", rb["turnover_slot_global"] == 127)
    frozen = {"result": "PASS", "file": os.path.basename(sys.argv[1]), "sha256": hashlib.sha256(src).hexdigest(),
              "version": rb.get("version")}

print(json.dumps({"suite": "reference", "status": "PASS", "checks": len(checks), "passed": sum(checks.values()),
                  "per_axis_degrees": math.degrees(A), "frozen_model": frozen}, indent=2))
