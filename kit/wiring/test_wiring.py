#!/usr/bin/env python3
"""What the 51 files restored from Central are used for, and what is still open (Human Gate decisions D-1 to D-5, 2026-12-30).

    python3 -I -B kit/wiring/test_wiring.py [<assembled layer>]             # started by verify_slim.py

kit/wiring/WIRING.tsv holds one row for each file. The checks here are the consumers it names. A check is evidence about a
file. It does not make the file part of how Zero runs: no row is functional. Where a contract speaks, it decides between
code and schema. Where it is silent, the difference is listed here by name, and nothing translates it.
Each check runs on a copy, and again on damaged copies, where it must fail. Needs jsonschema 4.26.0."""
import ast
import dataclasses
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
from importlib import metadata
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parent
JSONSCHEMA = "4.26.0"
AC08, AC10, AC11 = ("schemas/integrity/historical_fidelity_proof.schema.json",
                    "schemas/activation/evidence_ceiling_semantic_enforcement.schema.json",
                    "schemas/activation/human_gate_authority_semantic_enforcement.schema.json")
C08, C10, C11 = ("contracts/integrity/HISTORICAL_FIDELITY_PROOF.md", "contracts/activation/EVIDENCE_CEILING_SEMANTIC_ENFORCEMENT.md",
                 "contracts/activation/HUMAN_GATE_AUTHORITY_SEMANTIC_ENFORCEMENT.md")
V10, V11 = "tools/validate_evidence_ceiling_semantics.py", "tools/validate_human_gate_authority_semantics.py"
ANT, REGISTRY, WRITER = "Admission/LeafcutterAnt/", "compiler/operators/operator_registry.json", "proof_record.py"
FREEZE, POLICY, CDC = "schema/envelopes/freeze_manifest.md", "crypto/policies/", "chunking/fastcdc/1/"
STAGED = ("CLEAN_INITIALIZATION_REQUIREMENTS.md", "IN_CHANNEL_CANON_RESET_REQUIREMENTS.md")
SAME = (("make s5 002.py", "tools/make_s5_002.py"),
        ("canonical/v47.8/pipe-cavern-v47_3.html", "change_requests/v47.8/source/pipe-cavern-v47_3.html"))
DOCUMENTS = ("Admission Layer Clarification #U2014 Canonical Placement.md", "Admission/README.md", ANT + "README.md",
             "LLM_Output/DemoBundle_v0.1/README_DEMO.md", "Zervan_Evaluation_License_v0.1.md", "Zervan_Test_Readme.md",
             "docs/Recovery_Git_Forensics_Playbook.md", "compiler/README.md", "compiler/operators/operator_contract.md",
             POLICY + "README.md", FREEZE, CDC + "README.md", CDC + "DETERMINISM.md", "staged/v47.8_abcd/README_UPLOAD_ORDER.md",
             *("staged/incident_response/" + n for n in STAGED))
EMPTY = ("compiler/operators/README.md", "schema/envelopes/README.md")
REFERENCE = re.compile(r"(?<![\w/.-])\w[\w.#/-]*\.(?:md|json|ya?ml|py|sha512|html|zip|tsv|sh)\b|(?<![\w/.-])(?:[A-Za-z][\w-]*/)+(?=`)")
# D-1. field: (in the contract and not in the code, in the code and not in the contract, in the schema and not in the code).
AC10_OPEN = {"support_state": ({"RETRACTED"}, set(), {"RETRACTED"}), "causal_posture": ({"CORRELATION"}, set(), {"UNKNOWN"}),
             "assertion_strength": (set(), set(), set())}
# The contract gives no word list for these two. field: (only in the code, only in the schema).
AC10_SILENT = {"uncertainty_state": ({"MATERIAL", "RESOLVED"}, {"NONE", "UNRESOLVED", "CONTRADICTORY"}),
               "truth_posture": (set(), {"NOT_ASSERTED"})}


def load(root: Path, path: str):
    return json.loads((root / path).read_text(encoding="utf-8"))


def errors(schema: dict, value) -> list:
    from jsonschema import Draft202012Validator
    Draft202012Validator.check_schema(schema)
    return list(Draft202012Validator(schema).iter_errors(value))


def module(root: Path, name: str):
    """A module of the copy under `root`, never one loaded before from another copy."""
    for key in [k for k in sys.modules if k == "tools" or k.startswith(("tools.", "compiler"))]:
        del sys.modules[key]
    sys.path.insert(0, str(root))
    try:
        return importlib.import_module(name)
    finally:
        sys.path.remove(str(root))


def section(root: Path, path: str, number: int) -> str:
    return re.search(rf"^## {number}\. .*?(?=^## |\Z)", (root / path).read_text(encoding="utf-8"), re.M | re.S).group()


def words(root: Path, path: str, number: int) -> set[str]:
    """The words that a section of a contract lists, one to a line, in code marks."""
    return set(re.findall(r"^(?:-|\d+\.) `([A-Z_]+)`[;.]?$", section(root, path, number), re.M))


def proof_writer(root: Path):
    spec = importlib.util.spec_from_file_location("proof_record", root / "proof_record.py")
    found = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(found)
    return found


OWN = {"provenance_route": ["proof:a"], "authority_state": "NONE", "human_gate_state": "ACTIVE"}


def ac08(root: Path) -> str:
    """W-04 the AC-08 record writer: one record for a proven and a blocked history, complete, and refused when it is not"""
    hf, w = module(root, "tools.historical_fidelity"), proof_writer(root)
    try:
        schema = load(root, AC08)
    except FileNotFoundError:
        return "no schema, no record"
    good = hf.make_valid_record()
    for history, disposition in ((good, "PROVEN"), (dataclasses.replace(good, replay_question_reference="question:now"), "BLOCKED")):
        try:
            record = w.write(hf, schema, history, **OWN)
        except w.NotExpressible as e:
            return f"{disposition} record refused: {e}"
        result = hf.evaluate(history)
        if (record["proof_disposition"], record["proof_id"], tuple(record["blocking_reasons"])) != (disposition, result.proof_id, result.blocking_reasons):
            return "the record does not state the result"
        if w.witnesses(record) != [dataclasses.asdict(x) for x in history.proof_witnesses]:
            return "a witness lost a fact"
        for name in w.FROM_INPUT:
            value = getattr(history, name)
            want = [dataclasses.asdict(e) for e in value] if name.endswith("edges") else list(value) if isinstance(value, tuple) else value
            if record[name] != want:
                return f"{name} is not the input's"
        if len(re.findall(r"^- ", section(root, C08, 2), re.M)) != len(record) - 1:
            return "the record does not have the 26 items of contract section 2 and the schema version"
        for name in record:                                              # each field is needed, and no other is taken
            if not errors(schema, {k: v for k, v in record.items() if k != name}):
                return f"accepted without {name}"
        for name, wrong in {"schema_version": "2.0", "authority_state": "FULL", "human_gate_state": "DISABLED", "proof_disposition": "TRUE",
                            "blocking_reasons": ["OTHER"], "object_id": "room:a", "extra": 1, "proof_witnesses": [], "provenance_route": []}.items():
            if not errors(schema, record | {name: wrong}):
                return f"accepted with {name} = {wrong!r}"
    for name in OWN:                                                     # nothing is filled in
        for given in ({k: v for k, v in OWN.items() if k != name}, OWN | {name: None}, OWN | {name: ""}):
            try:
                w.write(hf, schema, good, **given)
                return f"written without a stated {name}"
            except (TypeError, w.NotExpressible):
                pass
    # Open: these three reasons to block are in the schema's own list, but a record that has one cannot meet the schema.
    for change, reason in (({"historical_state_root": ""}, "HISTORICAL_STATE_ROOT_MISSING"), ({"proof_witnesses": ()}, "PROOF_WITNESS_MISSING"),
                           ({"historical_provenance_route": ()}, "PROVENANCE_MISSING")):
        history = dataclasses.replace(good, **change)
        if reason not in hf.evaluate(history).blocking_reasons:
            return f"{reason} is not reported"
        try:
            w.write(hf, schema, history, **OWN)
            return f"{reason}: now expressible; correct the open list"
        except w.NotExpressible:
            pass
    other = dataclasses.replace(good, historical_question_reference="question:b", replay_question_reference="question:b",
                                proof_witnesses=good.proof_witnesses + (hf.HistoricalWitness("question:b", good.historical_state_root, 99),))
    if hf.evaluate(other) != hf.evaluate(good):
        return "the proof ID now tells two questions apart; correct the open list"
    return ""


def ac10(root: Path) -> str:
    """W-03 AC-10: every difference between contract, code and schema is a listed one"""
    code, claim = module(root, "tools.validate_evidence_ceiling_semantics"), load(root, AC10)["$defs"]["semantic_claim"]["properties"]
    names = {"support_state": ("SUPPORT_STRENGTH", 4), "causal_posture": ("CAUSAL_STRENGTH", 5), "assertion_strength": ("ASSERTION_STRENGTH", 3)}
    for field, (table, number) in names.items():
        contract, own, schema = words(root, C10, number), set(getattr(code, table)), set(claim[field]["enum"])
        if (contract - own, own - contract, schema - own) != AC10_OPEN[field]:
            return f"{field}: {sorted(contract - own)} {sorted(own - contract)} {sorted(schema - own)}"
        if (contract - schema, schema - contract) != (({"CORRELATION"}, {"UNKNOWN"}) if field == "causal_posture" else (set(), set())):
            return f"{field}: schema against contract"
    for field, table in (("uncertainty_state", "UNCERTAINTY_STRENGTH"), ("truth_posture", "TRUTH_POSTURE")):
        own, schema = set(getattr(code, table)), set(claim[field]["enum"])
        if (own - schema, schema - own) != AC10_SILENT[field]:
            return f"{field}: {sorted(own - schema)} {sorted(schema - own)}"
    base = dict.fromkeys(claim, "x")
    base["object"] = base.pop("object_or_value")
    if "- object or value;" not in section(root, C10, 2) or code.validate_claim_shape(base):
        return "the 18 names of a claim differ in more than object / object_or_value"
    return "" if len(claim) == 18 else f"{len(claim)} fields in the schema's claim"


def ac11(root: Path) -> str:
    """W-02 AC-11: every difference between contract, code and schema is a listed one"""
    code, state = module(root, "tools.validate_human_gate_authority_semantics"), load(root, AC11)["$defs"]["governed_state"]
    fields, own = set(state["properties"]), set(code._baseline())
    if (fields - own, own - fields) != ({"state_id"}, {"authority_state", "human_gate_state"}):
        return f"fields: {sorted(fields - own)} {sorted(own - fields)}"
    if "state_id" in (root / C11).read_text(encoding="utf-8"):
        return "the contract now speaks about state_id"
    contract = words(root, C11, 5)
    if contract != {"PENDING", "APPROVED", "DENIED"} or set(state["properties"]["human_gate_decision"]["enum"]) - contract != {"NOT_REQUIRED"}:
        return "the decision words differ in more than NOT_REQUIRED"
    base = code._baseline()
    if code.validate_human_gate_authority_transition(base, base) or not code.validate_human_gate_authority_transition(base, base | {"human_gate_decision": "NOT_REQUIRED"}):
        return "the check does not refuse NOT_REQUIRED"
    listed = {k: v for k, v in base.items() if k in fields} | {"state_id": "s"}
    record = {"schema_version": "1.0", "activation_control": "AC-11", "source_state": listed, "downstream_state": listed,
              "authority_state": "NONE", "human_gate_state": "ACTIVE"}
    if errors(load(root, AC11), record):
        return "the code's own baseline differs from the schema in more than those three fields"
    return ""


def declarations(root: Path) -> str:
    """W-05 the two old examples still fail today's schema and are kept; the two new ones meet it, and their hashes and decisions are true"""
    schema, rules = load(root, ANT + "admission_declaration.schema.json"), load(root, ANT + "thresholds.json")["rules"]
    for name, count in (("chunked", 13), ("no_chunk", 10)):
        n = len(errors(schema, load(root, f"{ANT}admission_declaration.example.{name}.json")))
        if n != count:
            return f"old {name}: {n} errors, expected {count}"
        new = json.loads((root / "examples" / f"admission_declaration.example.{name}.json").read_text(encoding="utf-8"))
        if errors(schema, new):
            return f"new {name}: {errors(schema, new)[0].message[:90]}"
        for key, path in (("thresholds_sha512", ANT + "thresholds.json"), ("active_channel_limits_sha512", "Admission/active_channel_limits.json")):
            if new["inputs"][key] != hashlib.sha512((root / path).read_bytes()).hexdigest():
                return f"new {name}: {key}"
        if {new["route_binding"]["admission_route_sha512"], new["inputs"]["admission_route_sha512"]} != {"0" * 128} or "an example has no route" not in new["notes"]:
            return f"new {name}: the route is not marked as absent"
        rule, limits = rules[new["threshold_used"]], load(root, "Admission/active_channel_limits.json")["limits"]
        need = [e["byte_size"] > rule["decision"]["max_inline_bytes"] for e in new["evidence_set"]]
        if [e["chunking_required"] for e in new["evidence_set"]] != need or (new["chunking_required_any"], new["chunking_required_all"]) != (any(need), all(need)):
            return f"new {name}: the decision does not follow the threshold"
        if new.get("chunking") != (rule["chunking"] if any(need) else None):
            return f"new {name}: chunking is not the rule's"
        big = any(e["byte_size"] > limits["max_single_file_bytes"] for e in new["evidence_set"])
        if new["route_binding"]["reason_codes"] != ["EXCEEDS_CHANNEL_LIMITS" if big else "MULTI_FILE_EVIDENCE_SET"] or not (big or len(new["evidence_set"]) > 1):
            return f"new {name}: the reason is not true"
        if not all("." + e["filename"].rsplit(".", 1)[1] in limits["supported_file_types"] for e in new["evidence_set"]):
            return f"new {name}: a file type that the channel refuses"
        own = module(root, "compiler.zervan_compiler").canonical_json_bytes({k: v for k, v in new.items() if k != "integrity"})
        method = new["integrity"]["canonicalization_method_id"]
        if new["integrity"]["declaration_sha512"] != hashlib.sha512(own).hexdigest() or method not in (root / POLICY / "README.md").read_text(encoding="utf-8"):
            return f"new {name}: its own hash"
        for key in set(new) - {"evidence_type", "notes"}:                # the two that the schema leaves optional
            if not errors(schema, {k: v for k, v in new.items() if k != key}):
                return f"accepted without {key}"
    # Open: each of the two documents must hold the hash of the other, so no pair can hold both hashes truly.
    route = load(root, "Admission/admission_route.schema.v2.json")["properties"]["inputs"]["required"]
    if "admission_declaration_sha512" not in route:                      # the other half: `inputs` above holds admission_route_sha512
        return "route and declaration no longer need each other's hash; correct the open list"
    return ""


def operators(root: Path) -> str:
    """W-06 the operator registry: cert_event is there; noop.echo and a Run Plan compiler were never built"""
    entries = {e["id"]: e["entrypoint"] for e in load(root, REGISTRY)["operators"]}
    there = {i: (root / p).is_file() for i, p in entries.items()}
    if there != {"normalize.cert_event": True, "noop.echo": False}:
        return f"operators: {there}"
    if re.search(r"operator_registry|run_plan|generated_pipeline", (root / "compiler/zervan_compiler.py").read_text(encoding="utf-8")):
        return "the compiler now names the registry or a Run Plan; correct the record"
    return ""


def policy(root: Path) -> str:
    """W-07 the crypto policy is missing: crypto_policy.yaml is the Python code of a verifier"""
    text = (root / POLICY / "crypto_policy.yaml").read_text(encoding="utf-8")
    try:
        names = {n.name for n in ast.parse(text).body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
    except SyntaxError:
        names = set()
    if "verify_manifest" not in names:
        return "crypto_policy.yaml is no longer that Python code; correct the record"
    if "zervan://crypto/policy/1" in text or "`policy.id: zervan://crypto/policy/1`" not in (root / POLICY / "README.md").read_text(encoding="utf-8"):
        return "the policy's identity"
    return "runtime/zervan_verify.py is there now; correct the record" if (root / "runtime/zervan_verify.py").exists() else ""


def embedded(root: Path) -> dict:
    return json.loads(re.search(r"^```json\n(.*?)^(?:```|\Z)", (root / FREEZE).read_text(encoding="utf-8") + "\n", re.M | re.S).group(1))


def freeze_schema(root: Path) -> str:
    """W-08 the schema inside freeze_manifest.md is valid and usable; the file it names, and a writer, were never built"""
    schema = embedded(root)
    ref, day = {"path": "a", "sha256": "0" * 64}, "2026-12-30T00:00:00Z"
    value = {"schema_version": "1.0.0", "artifact_class": "freeze_manifest", "artifact_id": "example-1", "created_utc": day, "pass": 1,
             "authority_posture": {"mode": "CONTROLLED", "posture": "READ-ONLY", "mutation": "DISABLED", "discovery": "DISABLED"},
             "context": {"run_id": "r", **{k: ref for k in ("init_manifest_ref", "hydration_receipt_ref", "admission_ref", "normalization_ref")}},
             "inventory": {"input_artifacts": [{"ref": "a", "sha256": "0" * 64, "role": "dataset"}], "evidence_binding": {"binding_type": "file"}},
             "entities": [{"entity_id": "e", "entity_type": "file"}],
             "claims": [{"claim_id": "c", "claim_type": "measurement", "subject_ref": "e", "predicate": "has_value", "value": 1, "units": "count",
                         "context": {"scope": "s", "time_window": {"start_utc": day, "end_utc": day}}, "confidence": {"level": "high"},
                         "provenance": {"evidence_ref": "a", "method_ref": "m"}}],
             "uncertainty": {"unknowns": [], "exclusions": [], "resolution_limits": []},
             "freeze_seal": {"freeze_sha256": "0" * 64, "sealed_utc": day, "envelope_ref": ref}}
    if errors(schema, value):
        return "a complete manifest is refused"
    for name in value:
        if not errors(schema, {k: v for k, v in value.items() if k != name}):
            return f"accepted without {name}"
    for name, wrong in (("pass", 2), ("claims", []), ("extra", 1), ("artifact_class", "other")):
        if not errors(schema, value | {name: wrong}):
            return f"accepted with {name} = {wrong!r}"
    return "freeze_manifest.schema.json is there now; correct the record" if (root / FREEZE).with_suffix(".schema.json").exists() else ""


def chunker(root: Path) -> str:
    """W-09 the FastCDC profile is consistent, the schema's rules name it, and no code implements it"""
    p, readme = load(root, CDC + "profile.json"), (root / CDC / "README.md").read_text(encoding="utf-8")
    if p["method_id"] != "zervan://chunking/fastcdc/1" or "Method ID: zervan://chunking/fastcdc/1" not in readme or f"`{p['profile_name']}`" not in (root / CDC / "DETERMINISM.md").read_text(encoding="utf-8"):
        return "the profile's identity"
    size = p["parameters"]["chunk_size_bytes"]
    if not 0 < size["min"] < size["avg"] < size["max"]:
        return "the profile's sizes"
    rules = load(root, ANT + "thresholds.json")["rules"].values()
    if {(r["chunking"]["engine_ref"], r["chunking"]["profile_ref"]) for r in rules} != {("FastCDC", "FastCDC/1")}:
        return "a threshold rule names another profile"
    # Open: every rule asks for chunks larger than the profile allows.
    if not all(r["chunking"]["target_chunk_bytes"] > size["max"] for r in rules):
        return "a rule now fits the profile; correct the open list"
    found = [f for f in (root / "PYTHON_NAMES_FASTCDC").read_text(encoding="utf-8").splitlines() if f]
    return f"code that names FastCDC: {found[0]}; correct the record" if found else ""


def pairs(root: Path) -> str:
    """W-10 W-11 W-12 each staged incident file differs from its canonical pair in the Canonical: line only; the other pairs are the same bytes"""
    for name in STAGED:
        a, b = ((root / d / "incident_response" / name).read_bytes().splitlines(True) for d in ("staged", "canonical"))
        diff = [(x, y) for x, y in zip(a, b) if x != y]
        if len(a) != len(b) or diff != [(b"Canonical: FALSE\n", b"Canonical: TRUE\n")]:
            return f"{name}: differs in more than the Canonical: line"
    for one, two in SAME:
        if (root / one).read_bytes() != (root / two).read_bytes():
            return f"{one} and {two} differ"
    return ""


def references(root: Path) -> str:
    """W-13 every file that the restored documents name is labeled, and each label is true"""
    listed = [l.split("\t") for l in (root / "REFERENCES.tsv").read_text(encoding="utf-8").splitlines()[1:]]
    if any(len(r) != 4 or not all(r) or r[2] not in ("live", "historical", "unavailable", "intentionally empty") for r in listed):
        return "a row without its four parts"
    found = [(d, r) for d in DOCUMENTS for r in sorted({m.group() for m in REFERENCE.finditer((root / d).read_text(encoding="utf-8"))})]
    if sorted(found) != sorted((r[0], r[1]) for r in listed):
        return f"not labeled, or labeled and not there: {sorted(set(found) ^ {(r[0], r[1]) for r in listed}) or 'twice'}"
    for document, reference, label, where in listed:
        if label == "live" and not (root / where).exists():
            return f"{document}: {reference} is called live and is not there"
        if label == "unavailable" and any((root / p).exists() for p in (reference, os.path.join(os.path.dirname(document), reference))):
            return f"{document}: {reference} is called unavailable and is there"
    for path in EMPTY:
        if (root / path).read_bytes() != b"\n":
            return f"{path} is not empty"
    # Two documents stop in the middle. They do so in Central too.
    for path, end in ((DOCUMENTS[0], "Correct placement:"), ("docs/Recovery_Git_Forensics_Playbook.md", "Find commits affecting a file:")):
        if (root / path).read_text(encoding="utf-8").rstrip().splitlines()[-1] != end:
            return f"{path} no longer stops in the middle; correct the record"
    return ""


STATES = {"VERIFIED BY OWN RECORDS", "KEPT, NEVER RUN", "DOCUMENT", "WRITER BUILT, NO CALLER", "MISMATCH OPEN", "DESCRIBED, NOT BUILT",
          "POLICY MISSING", "SAME AS ITS PAIR", "SAME AS ITS PAIR, NEVER RUN", "SAME AS ITS PAIR EXCEPT ONE LINE", "EMPTY IN CENTRAL",
          "HISTORY; SUCCESSOR IN kit/wiring/examples"}


def table(root: Path) -> str:
    """W-01 the table: exactly the 51 restored files, each with its seven points, and none called functional"""
    listed = [l.split("\t") for l in (root / "WIRING.tsv").read_text(encoding="utf-8").splitlines()[1:]]
    want = [l.split("\t")[0] for l in (root / "RESTORED_FILES.tsv").read_text(encoding="utf-8").splitlines()[1:]]
    want += [CDC + n for n in ("DETERMINISM.md", "README.md", "profile.json")]
    if [r[0] for r in listed] != want:
        return "not the 51 files, each once and in order"
    for r in listed:
        if len(r) != 10 or not all(c.strip() for c in r) or r[9] not in STATES or r[7] != "verify":
            return f"{r[0]}: a point is missing or not known"
        if r[8] != "no":
            return f"{r[0]}: called functional, and no code that Zero runs needs it"
        if hashlib.sha256((root / r[0]).read_bytes()).hexdigest() != r[1]:
            return f"{r[0]}: another file"
        if not (KIT.parent / r[3]).is_file():
            return f"{r[0]}: the consumer {r[3]} is not there"
        for test in re.findall(r"W-\d\d", r[5] + r[6]):
            if not any(test in (f.__doc__ or "") for f in CHECKS.values()):
                return f"{r[0]}: no test {test}"
    return ""


CHECKS = {"table": table, "ac08": ac08, "ac10": ac10, "ac11": ac11, "declarations": declarations, "operators": operators, "policy": policy,
          "freeze_schema": freeze_schema, "chunker": chunker, "pairs": pairs, "references": references}


def main() -> int:
    results = []

    def check(name: str, good: bool, got: str = "") -> None:
        results.append(bool(good))
        print(("PASS  " if good else "FAIL  ") + name + (f": {got}" if got and not good else ""))

    version = metadata.version("jsonschema")
    check(f"WR jsonschema is the pinned {JSONSCHEMA}", version == JSONSCHEMA, version)
    real = [Path(sys.argv[1]).resolve()] if len(sys.argv) > 1 else [KIT.parent / "layer1", KIT / "layer1"]
    with tempfile.TemporaryDirectory() as td:
        copy = Path(td).resolve() / "copy"
        for r in real:                                                   # everything but the large packages, which no check here reads
            shutil.copytree(r, copy, dirs_exist_ok=True, symlinks=True, ignore=lambda d, names: {"packages", ".git"} & set(names))
        for name in ("WIRING.tsv", "REFERENCES.tsv", "examples", "proof_record.py"):
            (shutil.copytree if (HERE / name).is_dir() else shutil.copy2)(HERE / name, copy / name)
        shutil.copy2(KIT / "RESTORED_FILES.tsv", copy / "RESTORED_FILES.tsv")
        own = {"chunking", "Admission"}
        naming = sorted(p.relative_to(copy).as_posix() for p in copy.rglob("*.py") if b"fastcdc" in p.read_bytes().lower() and p.parts[0] not in own)
        (copy / "PYTHON_NAMES_FASTCDC").write_text("\n".join(naming), encoding="utf-8")
        for name, f in CHECKS.items():
            got = f(copy)
            check("WR " + " ".join(f.__doc__.split()), got == "", got)
        if not all(results):
            print(f"{sum(results)}/{len(results)} checks passed")
            return 1

        def damaged(name: str, path: str, change) -> str:
            p = copy / path
            old = p.read_bytes() if p.exists() else None
            p.parent.mkdir(parents=True, exist_ok=True)
            change(p)
            try:
                return CHECKS[name](copy)
            except Exception as e:                                       # a crash is not a refusal
                return f"crash {type(e).__name__}: {e}"
            finally:
                p.unlink(missing_ok=True)
                if old is not None:
                    p.write_bytes(old)

        def swap(old: str, new: str, count: int = 1):
            def change(p: Path) -> None:
                text = p.read_text(encoding="utf-8")
                assert old in text, (p, old)
                p.write_text(text.replace(old, new, count), encoding="utf-8")
            return change
        put = lambda text: lambda p: p.write_text(text, encoding="utf-8")
        ex = "examples/admission_declaration.example.{}.json".format
        for name, path, change, expected in DAMAGE(swap, put, ex):
            got = damaged(name, path, change)
            check(f"WR {name} notices {Path(path).name}: {expected}", expected in got and not got.startswith("crash"), got or "accepted")
        check("WR the copy is whole again", all(f(copy) == "" for f in CHECKS.values()))
    print(f"{sum(results)}/{len(results)} wiring checks passed")
    return 0 if all(results) else 1


def DAMAGE(swap, put, ex) -> tuple:
    row = "chunking/fastcdc/1/profile.json\t"
    return (
        ("table", "WIRING.tsv", swap(row, "chunking/fastcdc/1/other.json\t"), "not the 51 files"),
        ("table", "WIRING.tsv", lambda p: p.write_text(p.read_text() + p.read_text().splitlines()[-1] + "\n"), "not the 51 files"),
        ("table", "WIRING.tsv", swap("\tverify\tno\t", "\tverify\tyes\t"), "called functional"),
        ("table", "WIRING.tsv", swap("\tverify\tno\t", "\tother\tno\t"), "a point is missing"),
        ("table", "WIRING.tsv", swap("\tDOCUMENT\n", "\tDOCUMENT\tx\n"), "a point is missing"),
        ("table", "WIRING.tsv", swap("\tempty in Central\t", "\t \t"), "a point is missing"),
        ("table", "WIRING.tsv", swap("\tDOCUMENT\n", "\tCONNECTED\n"), "a point is missing"),
        ("table", "WIRING.tsv", swap("\tkit/wiring/proof_record.py\t", "\tkit/wiring/none.py\t"), "the consumer"),
        ("table", "WIRING.tsv", swap("\tW-04\t", "\tW-44\t"), "no test W-44"),
        ("table", EMPTY[0], put("x\n"), "another file"),
        ("ac08", AC08, Path.unlink, "no schema, no record"),
        ("ac08", AC08, swap('"const": "NONE"', '"type": "string"'), "accepted with authority_state"),
        ("ac08", AC08, swap('"const": "ACTIVE"', '"type": "string"'), "accepted with human_gate_state"),
        ("ac08", AC08, swap('    "authority_state",\n    "human_gate_state"\n  ]', '    "authority_state"\n  ]'), "accepted without human_gate_state"),
        ("ac08", AC08, swap('"additionalProperties": false', '"additionalProperties": true'), "accepted with extra"),
        ("ac08", WRITER, swap("name: getattr(result, name) for", "name: getattr(result, name) if name != 'proof_id' else 'x' for"), "does not state the result"),
        ("ac08", WRITER, swap("dataclasses.asdict(witness)", "{'reference': witness.reference}"), "a witness lost a fact"),
        ("ac08", WRITER, swap("getattr(history, name) for name in FROM_INPUT", "getattr(history, name.replace('historical_question', 'replay_question')) for name in FROM_INPUT"), "historical_question_reference is not the input's"),
        ("ac08", WRITER, swap("authority_state, human_gate_state) ->", "human_gate_state, authority_state='NONE') ->"), "written without a stated authority_state"),
        ("ac08", WRITER, swap('"human_gate_state": human_gate_state', '"human_gate_state": human_gate_state or "ACTIVE"'), "written without a stated human_gate_state"),
        ("ac08", WRITER, swap("    if errors:", "    if False:"), "written without a stated"),
        ("ac08", "tools/historical_fidelity.py", swap('reasons.add("PROOF_WITNESS_MISSING")', "pass"), "PROOF_WITNESS_MISSING is not reported"),
        ("ac08", AC08, swap('"minItems": 1,\n      "items": {\n        "type": "string"', '"minItems": 0,\n      "items": {\n        "type": "string"'), "accepted with proof_witnesses"),
        ("ac08", AC08, swap('["PROVEN", "BLOCKED"]', '["PROVEN"]'), "BLOCKED record refused"),
        ("ac08", AC08, swap('"proof_witnesses": {\n      "$ref": "#/$defs/nonempty_string_array"', '"proof_witnesses": {\n      "$ref": "#/$defs/string_array"'), "accepted with proof_witnesses"),
        ("ac08", C08, swap("- proof identifier;\n", ""), "the 26 items of contract"),
        ("ac08", "tools/historical_fidelity.py", swap('"blocking_reasons": list(ordered),', '"blocking_reasons": list(ordered), "q": record.historical_question_reference,'), "tells two questions apart"),
        ("ac08", "tools/historical_fidelity.py", swap("    regenerated_rendering_claimed_historical: bool = False\n", "    regenerated_rendering_claimed_historical: bool = False\n    new_input: str = ''\n"), "input fields without a rule"),
        ("ac10", AC10, swap('            "RETRACTED",\n', ""), "support_state"),
        ("ac10", AC10, swap('            "ASSOCIATION",\n', '            "ASSOCIATION",\n            "CORRELATION",\n'), "causal_posture"),
        ("ac10", AC10, swap('            "CONTRADICTORY",\n', ""), "uncertainty_state"),
        ("ac10", AC10, swap('"NOT_ASSERTED"', '"NONE"'), "truth_posture"),
        ("ac10", AC10, swap('            "PLAUSIBLE",\n', ""), "assertion_strength"),
        ("ac10", V10, swap('    "UNKNOWN": 0,\n    "UNRESOLVED": 1,', '    "RETRACTED": 0,\n    "UNKNOWN": 0,\n    "UNRESOLVED": 1,'), "support_state"),
        ("ac10", V10, swap('        "object",\n', '        "object_or_value",\n'), "18 names"),
        ("ac10", C10, swap("- `CORRELATION`;\n", ""), "causal_posture"),
        ("ac10", C10, swap("- object or value;", "- object;"), "18 names"),
        ("ac11", AC11, swap('            "NOT_REQUIRED",\n', ""), "NOT_REQUIRED"),
        ("ac11", AC11, swap('"state_id"', '"state_name"', 2), "fields: ['state_name']"),
        ("ac11", AC11, swap('            "PUBLICATION_READY",\n', ""), "more than those three fields"),
        ("ac11", C11, swap("- `DENIED`.", "- `DENIED`;\n- `DEFERRED`."), "the decision words differ"),
        ("ac11", V11, swap('        "human_gate_state": "ACTIVE",\n', '        "human_gate_state": "OFF",\n'), "does not refuse NOT_REQUIRED"),
        ("ac11", C11, swap("## 6.", "state_id\n\n## 6."), "speaks about state_id"),
        ("ac11", V11, swap('        "DENIED",\n', '        "DENIED",\n        "NOT_REQUIRED",\n'), "does not refuse NOT_REQUIRED"),
        ("ac11", V11, swap('        "claim_authority_state": "NONE",\n', '        "claim_authority_state": "NONE",\n        "other": 1,\n'), "fields: ['state_id']"),
        ("declarations", ANT + "admission_declaration.example.chunked.json", swap('"declared_by"', '"declared_x"'), "old chunked"),
        ("declarations", ANT + "admission_declaration.example.no_chunk.json", swap('"schema_version": "1.0.0"', '"schema_version": "zervan://admission/leafcutterant/admission_declaration/1"'), "old no_chunk"),
        ("declarations", ex("chunked"), swap('"byte_size": 10737418240', '"byte_size": 1073'), "does not follow the threshold"),
        ("declarations", ex("chunked"), swap('"target_chunk_bytes": 134217728', '"target_chunk_bytes": 134217729'), "chunking is not the rule's"),
        ("declarations", ex("chunked"), swap("EXCEEDS_CHANNEL_LIMITS", "MULTI_FILE_EVIDENCE_SET"), "the reason is not true"),
        ("declarations", ex("chunked"), swap("10gb.csv", "10gb.parquet"), "a file type that the channel refuses"),
        ("declarations", ex("no_chunk"), swap('"declared_by": "example"', '"declared_by": "someone"'), "its own hash"),
        ("declarations", ex("no_chunk"), swap("an example has no route", "a route exists"), "not marked as absent"),
        ("declarations", ex("no_chunk"), swap('"posture": "READ_ONLY"', '"posture": "READ-ONLY"'), "'READ_ONLY' was expected"),
        ("declarations", ex("no_chunk"), swap("0" * 128, "1" * 128), "not marked as absent"),
        ("declarations", ex("chunked"), swap('"chunking_required": true', '"chunking_required": false'), "does not follow the threshold"),
        ("declarations", ex("chunked"), swap('"chunking_required_all": true', '"chunking_required_all": false'), "does not follow the threshold"),
        ("declarations", ex("no_chunk"), lambda p: p.write_text(json.dumps((lambda d: d | {"evidence_set": d["evidence_set"][:1]})(json.loads(p.read_text())))), "the reason is not true"),
        ("declarations", ex("chunked"), swap("canonicalization/envelope/1", "canonicalization/envelope/2"), "its own hash"),
        ("declarations", ANT + "admission_declaration.schema.json", swap('    "declared_by",\n', ""), "accepted without declared_by"),
        ("declarations", ANT + "thresholds.json", swap('"time_basis": "UTC"', '"time_basis": "utc"'), "thresholds_sha512"),
        ("declarations", "Admission/active_channel_limits.json", swap('"AUTO"', '"auto"'), "active_channel_limits_sha512"),
        ("declarations", "Admission/admission_route.schema.v2.json", swap('        "admission_declaration_sha512",\n', ""), "no longer need each other"),
        ("operators", REGISTRY, swap("cert_event_normalizer.py", "none.py"), "operators: "),
        ("operators", "compiler/operators/noop_echo.py", put("x = 1\n"), "operators: "),
        ("operators", "compiler/zervan_compiler.py", swap("import json\n", "import json  # operator_registry\n"), "names the registry"),
        ("policy", POLICY + "crypto_policy.yaml", put("policy:\n  id: zervan://crypto/policy/1\n"), "no longer that Python"),
        ("policy", POLICY + "crypto_policy.yaml", swap("import base64\n", "import base64  # zervan://crypto/policy/1\n"), "identity"),
        ("policy", POLICY + "README.md", swap("policy.id: zervan://crypto/policy/1", "policy.id: other"), "identity"),
        ("policy", "runtime/zervan_verify.py", put("x = 1\n"), "zervan_verify.py is there now"),
        ("freeze_schema", FREEZE, swap('    "uncertainty",\n    "freeze_seal"\n', '    "uncertainty"\n'), "accepted without freeze_seal"),
        ("freeze_schema", FREEZE, swap('"const": "freeze_manifest"', '"const": "other"'), "a complete manifest is refused"),
        ("freeze_schema", FREEZE, swap('"enum": [1]', '"enum": [1, 2]'), "accepted with pass"),
        ("freeze_schema", FREEZE, swap('"minItems": 1,\n      "items": {\n        "type": "object",\n        "additionalProperties": false,\n        "required": [\n          "claim_id"', '"items": {\n        "type": "object",\n        "additionalProperties": false,\n        "required": [\n          "claim_id"'), "accepted with claims"),
        ("freeze_schema", "schema/envelopes/freeze_manifest.schema.json", put("{}"), "is there now"),
        ("chunker", CDC + "profile.json", swap('"min": 2097152', '"min": 20971520'), "sizes"),
        ("chunker", CDC + "profile.json", swap("fastcdc/1", "fastcdc/2"), "identity"),
        ("chunker", CDC + "README.md", swap("Method ID: zervan://chunking/fastcdc/1", "Method ID: other"), "identity"),
        ("chunker", CDC + "DETERMINISM.md", swap("`FastCDC Baseline Profile A`", "`Other`", -1), "identity"),
        ("chunker", ANT + "thresholds.json", swap("FastCDC/1", "FastCDC/2"), "another profile"),
        ("chunker", ANT + "thresholds.json", swap('"target_chunk_bytes": 67108864', '"target_chunk_bytes": 8388608'), "fits the profile"),
        ("chunker", "PYTHON_NAMES_FASTCDC", put("tools/chunk.py"), "code that names FastCDC"),
        ("pairs", "staged/incident_response/" + STAGED[0], swap("Canonical: FALSE", "Canonical: TRUE"), "differs in more"),
        ("pairs", "canonical/incident_response/" + STAGED[1], lambda p: p.write_text(p.read_text() + "x\n"), "differs in more"),
        ("pairs", SAME[0][1], lambda p: p.write_bytes(p.read_bytes() + b"\n"), "make s5 002.py and"),
        ("pairs", SAME[1][0], lambda p: p.write_bytes(p.read_bytes() + b"\n"), "pipe-cavern"),
        ("references", "Admission/README.md", swap("## What This Layer Is", "See `other.md`"), "not labeled"),
        ("references", "REFERENCES.tsv", swap("\tlive\tModules/Beagle", "\tlive\tModules/None"), "called live and is not there"),
        ("references", "REFERENCES.tsv", swap("\tlive\tAccelerator", "\tnew\tAccelerator"), "without its four parts"),
        ("references", "runtime/zervan_verify.py", put("x"), "called unavailable and is there"),
        ("references", EMPTY[1], put("text\n"), "is not empty"),
        ("references", "docs/Recovery_Git_Forensics_Playbook.md", lambda p: p.write_text(p.read_text() + "\nmore\n"), "stops in the middle"))


if __name__ == "__main__":
    raise SystemExit(main())
