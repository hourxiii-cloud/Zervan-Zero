#!/usr/bin/env python3
"""What the 55 files restored from Central are used for, and what is still open (Human Gate decisions D-1 to D-5, 2026-12-30).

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
FREEZE, POLICY, CDC, V478 = "schema/envelopes/freeze_manifest.md", "crypto/policies/", "chunking/fastcdc/1/", "staged/v47.8_abcd/"
OWN_FILES = {"WIRING.tsv", "REFERENCES.tsv", "RESTORED_FILES.tsv", "REQUIRED.json", "VERIFY.txt", "proof_record.py", "examples", "PYTHON_NAMES_FASTCDC", "PACKAGE_ZIPS.json", "packages"}
STAGED = ("CLEAN_INITIALIZATION_REQUIREMENTS.md", "IN_CHANNEL_CANON_RESET_REQUIREMENTS.md")
SAME = (("make s5 002.py", "tools/make_s5_002.py"),
        ("canonical/v47.8/pipe-cavern-v47_3.html", "change_requests/v47.8/source/pipe-cavern-v47_3.html"))
DOCUMENTS = ("Admission Layer Clarification #U2014 Canonical Placement.md", "Admission/README.md", ANT + "README.md",
             "LLM_Output/DemoBundle_v0.1/README_DEMO.md", "Zervan_Evaluation_License_v0.1.md", "Zervan_Test_Readme.md",
             "docs/Recovery_Git_Forensics_Playbook.md", "compiler/README.md", "compiler/operators/operator_contract.md",
             POLICY + "README.md", FREEZE, CDC + "README.md", CDC + "DETERMINISM.md", "staged/v47.8_abcd/README_UPLOAD_ORDER.md",
             *("staged/incident_response/" + n for n in STAGED))
EMPTY = ("compiler/operators/README.md", "schema/envelopes/README.md")
SKYFALL_SPEC = "candidate/skyfall/v48.1.3/skyfall_buffer_leap_clean_frozen_v48_1_3/SPECIFICATION.md"
FRESH = (SKYFALL_SPEC, C08, EMPTY[0], WRITER)
REFERENCE = re.compile(r"(?<![\w/.-])\w[\w.#/-]*\.(?:md|json|ya?ml|py|sha512|html|zip|tsv|sh)\b|(?<![\w/.-])(?:[A-Za-z][\w-]*/)+(?=`)")
# D-1. field: (in the contract and not in the code, in the code and not in the contract, in the schema and not in the code).
AC10_OPEN = {"support_state": ({"RETRACTED"}, set(), {"RETRACTED"}), "causal_posture": ({"CORRELATION"}, set(), {"UNKNOWN"}),
             "assertion_strength": (set(), set(), set())}
# The contract gives no word list for these two. field: (only in the code, only in the schema).
AC10_SILENT = {"uncertainty_state": ({"MATERIAL", "RESOLVED"}, {"NONE", "UNRESOLVED", "CONTRADICTORY"}),
               "truth_posture": (set(), {"NOT_ASSERTED"})}


def load(root: Path, path: str):
    return json.loads((root / path).read_text(encoding="utf-8"))


SOUND: set[str] = set()                                                  # schemas that were already checked themselves


def errors(schema: dict, value) -> list:
    from jsonschema import Draft202012Validator
    text = json.dumps(schema)
    if text not in SOUND:
        Draft202012Validator.check_schema(schema)
        SOUND.add(text)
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
    contract, readme = ((root / "compiler" / n).read_text(encoding="utf-8") for n in ("operators/operator_contract.md", "README.md"))
    if "- Example: normalize.cert_event\n" not in contract or "- generated_pipeline.py (ephemeral)\n" not in readme:
        return "the operator contract or the compiler README no longer describes these operators and that compiler"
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


def resolve(root: Path, there_is: list[str], document: str, reference: str) -> str:
    """The one place that a reference can mean: beside the document, or from the root, else the only file or folder of that name."""
    name, folder = reference.rstrip("/"), reference.endswith("/")
    there = lambda p: (root / p).is_dir() if folder else (root / p).is_file()
    for place in ((Path(document).parent / name).as_posix(), name):
        if there(place):
            return place
    last = name.rsplit("/", 1)[-1].lower()
    same = sorted(p for p in there_is if p.rsplit("/", 1)[-1].lower() == last and there(p))
    return same[0] if len(same) == 1 else "" if not same else f"one of {len(same)}: {same[0]}"


def names(root: Path) -> list[str]:
    """Every file and folder of the layer, without what this test adds to its copy."""
    out = []
    for folder, folders, files in os.walk(root):
        inside = os.path.relpath(folder, root).replace(os.sep, "/") + "/" if folder != str(root) else ""
        if not inside:
            folders[:] = [d for d in folders if d not in OWN_FILES]
        out += [inside + n for n in (*folders, *files) if inside or n not in OWN_FILES]
    return out


def code(root: Path) -> dict[str, str]:
    return {p: (root / p).read_text(encoding="utf-8", errors="replace") for p in names(root) if p.endswith(".py")}


def reason(root: Path, sources: dict[str, str], document: str, reference: str) -> str | None:
    """Why a named file is not there. The document may hold it, or name it as something that no code of Zero writes or reads."""
    name = reference.rsplit("/", 1)[-1]
    if re.search(rf"^## JSON Schema: {re.escape(name)}$", (root / document).read_text(encoding="utf-8"), re.M):
        return "stands only inside this document"
    return None if any(name in text for text in sources.values()) else "no code in Zero names it"


def part(root: Path) -> str:
    """W-14 PART.json describes part A exactly as the v47.8 assembly manifest does"""
    own, whole = load(root, V478 + "PART.json"), load(root, V478 + "ASSEMBLY_MANIFEST.json")
    first = whole["parts"][0]
    want = {"schema": "zervan-abcd-upload-part/v1", "job": first["job"], "order": first["order"], "total_jobs": len(whole["parts"]),
            "payload_member": first["payload_member"], "payload_bytes": first["bytes"], "payload_sha256": first["sha256"], "next_job": whole["parts"][1]["job"]}
    return "" if own == want else "PART.json differs from the manifest's part A"


def label(root: Path, there_is: list[str], sources: dict[str, str], entry: list[str]) -> str:
    """One label, proven. There are two. Any other word has no rule here, so it is refused."""
    document, reference, word, where = entry
    place = resolve(root, there_is, document, reference)
    if word == "live":                                                   # it means exactly this one file or folder, and that is there
        good = place == where != ""
    else:                                                                # nothing of that name is anywhere, and the reason is true
        good = word == "unavailable" and place == "" and where == reason(root, sources, document, reference)
    return "" if good else f"{document}: {reference} is not proven to be {word}, {where} (found: {place or 'nowhere'})"


def references(root: Path) -> str:
    """W-13 every file that the restored documents name is labeled live or unavailable, and the label is proven, not trusted"""
    listed = [l.split("\t") for l in (root / "REFERENCES.tsv").read_text(encoding="utf-8").splitlines()[1:]]
    if any(len(r) != 4 for r in listed):
        return "a row without its four parts"
    found = [(d, r) for d in DOCUMENTS for r in sorted({m.group() for m in REFERENCE.finditer((root / d).read_text(encoding="utf-8"))})]
    if sorted(found) != sorted((r[0], r[1]) for r in listed):
        return f"not labeled, or labeled and not there: {sorted(set(found) ^ {(r[0], r[1]) for r in listed}) or 'twice'}"
    there_is, sources = names(root), code(root)
    for entry in listed:
        got = label(root, there_is, sources, entry)
        if got:
            return got
    for path in EMPTY:
        if (root / path).read_bytes() != b"\n":
            return f"{path} is not empty"
    # Two documents stop in the middle. They do so in Central too.
    for path, end in ((DOCUMENTS[0], "Correct placement:"), ("docs/Recovery_Git_Forensics_Playbook.md", "Find commits affecting a file:")):
        if (root / path).read_text(encoding="utf-8").rstrip().splitlines()[-1] != end:
            return f"{path} no longer stops in the middle; correct the record"
    return ""


RECEIPTS = ("candidate/azimuth/CR-001/qualified/INTAKE_RECEIPT.json", "canonical/azimuth/CR001_GOVERNANCE_RECORD.md",
            "staged/v47.8_abcd/COUNT_DOMAIN_ARITHMETIC_ADDENDUM.json", "verification/v48.1.3/CR_2026_10_15_V4813_GOLD_PROMOTION_RECEIPT.json")
ADMISSION = "canonical/azimuth/AZIMUTH_CR001_REV3_ADMISSION.json"
GOLD = "ZERVAN_CR_2026_10_15_v4813_GOLD_CLEAN_FULL_FREEZE.zip"


def receipts(root: Path) -> str:
    """W-14 the four records of 2026-12-31: the claims that Zero can check are true. The rest of their text is history and is not judged"""
    intake, addendum, gold = (load(root, RECEIPTS[n]) for n in (0, 2, 3))
    zips, admission, manifest = load(root, "PACKAGE_ZIPS.json"), load(root, ADMISSION), load(root, V478 + "ASSEMBLY_MANIFEST.json")
    if [p["revision"] for p in intake["packages"]] != ["rev1", "rev2", "rev3"]:
        return "the intake receipt does not list rev1 to rev3"
    for p in intake["packages"]:
        name = p["filename"].removesuffix(".zip")
        if zips.get(name) != p["sha256"]:
            return f"{p['revision']}: not the ZIP of {name}"
    source = hashlib.sha256((root / admission["source"]["path"]).read_bytes()).hexdigest()
    if not source == admission["source"]["sha256"] == intake["packages"][2]["sha256"]:
        return "rev3: the admitted source is another ZIP"
    now = (root / RECEIPTS[1]).read_text(encoding="utf-8").split("## Historical developmental record")[0]
    for label_, key in (("Object", "object"), ("Standing", "standing"), ("Human Gate decision", "human_gate_decision"), ("Baseline", "baseline"), ("Authority", "authority")):
        if re.findall(rf"^{label_}: (.+)$", now, re.M) != [admission[key]]:
            return f"the governance record and the admission differ: {label_}"
    a, c = addendum["source_archive"], addendum["calculation"]
    if (a["bytes"], a["sha256"], a["sha512"]) != (manifest["final_bytes"], manifest["final_sha256"], manifest["final_sha512"]):
        return "the addendum names another archive than the manifest"
    if c["occupied"] + c["vacant"] != 124 ** 3 or c["capacity"] != f"124^3 = {124 ** 3:,}" or f"= {124 ** 3 + 1:,}" not in c["possible_integer_count_values"]:
        return "the count-domain arithmetic is wrong"
    data, t = (root / GOLD).read_bytes(), gold["transport_artifact"]
    if (t["path"], t["sha256"], t["sha512"]) != (GOLD, hashlib.sha256(data).hexdigest(), hashlib.sha512(data).hexdigest()):
        return "the GOLD receipt names another ZIP"
    if gold["version"] != (root / "VERSION").read_text(encoding="utf-8").strip():
        return "the GOLD receipt is for another release"
    for key in ("admission", "decision_record"):
        if not (root / gold[key]).is_file():
            return f"the GOLD receipt names a file that is not there: {gold[key]}"
    for name, record in ((RECEIPTS[0], intake), (RECEIPTS[2], addendum), (RECEIPTS[3], gold)):
        if (record["authority"], record["human_gate"]) != ("NONE", "ACTIVE"):
            return f"{name}: authority or Human Gate differs"
    return ""


def first_byte(p: Path) -> None:
    data = p.read_bytes()
    p.write_bytes((b"1" if data[:1] == b"0" else b"0") + data[1:])


def one_more_name(p: Path) -> None:
    p.write_text(p.read_text(encoding="utf-8") + "\nSee `unlisted.md`\n", encoding="utf-8")


def other_hash(p: Path) -> None:
    p.write_text(re.sub(r"[0-9a-f]{64}", lambda m: ("1" if m[0][0] == "0" else "0") + m[0][1:], p.read_text(encoding="utf-8"), count=1), encoding="utf-8")


BYTE, NAME, HASH = "first byte replaced", "names one more file", "first SHA-256 changed"
RF = None                                                                # kit/tools/test_restored_files.py, loaded in main


def check_of(name: str):
    """A check by the name that a row gives it: `RF x` of kit/tools/test_restored_files.py, or `WR x` of this file."""
    kind, _, key = name.partition(" ")
    return {"RF": RF.CHECKS, "WR": CHECKS}.get(kind, {}).get(key)


def damaged(root: Path, f, path: str, change) -> str:
    """What the check says about a copy in which this one file is changed. The file is put back."""
    p = root / path
    old = p.read_bytes() if p.exists() else None
    new = [d for d in p.parents if not d.exists()]
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        change(p)
        return f(root)
    except Exception as e:                                               # a crash is not a refusal
        return f"crash {type(e).__name__}: {e}"
    finally:
        p.unlink(missing_ok=True)
        if old is not None:
            p.write_bytes(old)
        for folder in new:
            folder.rmdir()


class Evidence:
    """What really happens when the named checks run. Kept, because many rows name the same check."""
    def __init__(self):
        self.runs, self.damages = {}, {}

    def run(self, root: Path, name: str) -> tuple:
        """(what the check says, every function that was at work)"""
        if name not in self.runs:
            called = set()
            sys.setprofile(lambda f, event, arg: called.add(f"{Path(f.f_code.co_filename).stem}.{f.f_code.co_name}") if event == "call" else None)
            try:
                said = check_of(name)(root)
            finally:
                sys.setprofile(None)
            self.runs[name] = said, called
        return self.runs[name]

    def refuses(self, root: Path, name: str, path: str, damage: str, expected: str) -> bool:
        """The check, run on a copy with this damage to this file, says the expected words. `as listed` is the first damage to it in DAMAGE."""
        change, words = {BYTE: first_byte, NAME: one_more_name, HASH: other_hash}.get(damage), expected
        if damage == "as listed":
            change, words = next(((c, w) for n, p, c, w in LISTED if ("WR " + n, p) == (name, path)), (None, ""))
        if words != expected:
            return False
        if (name, path, damage) not in self.damages:
            self.damages[name, path, damage] = damaged(root, check_of(name), path, change)
        said = self.damages[name, path, damage]
        return said != "" and not said.startswith("crash") and (expected in said if damage == "as listed" else expected == said)


EVIDENCE = None
CONSUMER = {"test_restored_files": "kit/tools/test_restored_files.py", "test_wiring": "kit/wiring/test_wiring.py", "proof_record": "kit/wiring/proof_record.py"}
# What a check can say about a file it covers. pairs and references cover two kinds each; see `state`.
STATE = {"RF files": "KEPT, NEVER RUN", "RF manifests": "VERIFIED BY OWN RECORDS", "RF freeze": "VERIFIED BY OWN RECORDS", "WR part": "VERIFIED BY OWN RECORDS",
         "WR ac08": "WRITER BUILT, NO CALLER", "WR ac10": "MISMATCH OPEN", "WR ac11": "MISMATCH OPEN", "WR policy": "POLICY MISSING",
         "WR declarations": "HISTORY; SUCCESSOR IN kit/wiring/examples", "WR operators": "DESCRIBED, NOT BUILT", "WR freeze_schema": "DESCRIBED, NOT BUILT",
         "WR chunker": "DESCRIBED, NOT BUILT", "WR receipts": "NAMED CLAIMS CHECKED"}
# Code that names one of the 55. None of it uses the file: the assembler is never run, and validate.py reads the canonical pair.
NAMED_BY = {"staged/v47.8_abcd/ASSEMBLY_MANIFEST.json": {"staged/v47.8_abcd/assemble_abcd.py"}, "staged/v47.8_abcd/PART.json": {"staged/v47.8_abcd/assemble_abcd.py"},
            **{f"staged/incident_response/{n}": {"freeze/middleware/revision2/verification/middleware_revision2/validate.py",
                                                "verification/middleware_revision2/validate.py"} for n in STAGED}}


def state(path: str, check: str) -> str:
    if check == "WR pairs":
        return "SAME AS ITS PAIR EXCEPT ONE LINE" if path.startswith("staged/") else "SAME AS ITS PAIR, NEVER RUN" if path.endswith(".py") else "SAME AS ITS PAIR"
    if check == "WR references":
        return "EMPTY IN CENTRAL" if path in EMPTY else "DOCUMENT"
    return STATE.get(check, "")


def origin(root: Path, path: str, check: str) -> str:
    """The contract, record or partner that the check holds this file against."""
    if check == "RF manifests":
        for name in RF.MANIFESTS:
            files = [(Path(name).parent / re.split(r" [ *]", l, maxsplit=1)[1]).as_posix() for l in (root / name).read_text(encoding="utf-8").splitlines() if l.strip()]
            if path in files:
                return name
    if check == "WR pairs":
        partner = {a: b for a, b in SAME} | {b: a for a, b in SAME} | {f"staged/incident_response/{n}": f"canonical/incident_response/{n}" for n in STAGED}
        return partner[path]
    if check == "RF freeze" and not path.endswith("ASSEMBLY_MANIFEST.json") or check == "WR part" and path.endswith("PART.json"):
        return V478 + "ASSEMBLY_MANIFEST.json"
    if check == "WR part":
        return "nothing: that check is for PART.json"
    if check == "WR receipts":
        return dict(zip(RECEIPTS, ("the package index of Zero", ADMISSION, V478 + "ASSEMBLY_MANIFEST.json", GOLD))).get(path, "nothing: not one of the four records")
    return {"WR ac08": C08, "WR ac10": C10, "WR ac11": C11, "WR declarations": ANT + "admission_declaration.schema.json"}.get(check, "itself")


def row(root: Path, r: list[str]) -> str:
    """One row of the table. Nothing in it is trusted: its named check is run, and run again on a copy in which exactly this file is damaged."""
    path, digest, against, consumer, call, positive, negative, ci, functional, final = r
    if check_of(positive) is None:
        return f"no check {positive}"
    said, called = EVIDENCE.run(root, positive)
    if said:
        return f"{positive} fails: {said}"
    module = {"RF": "test_restored_files", "WR": "test_wiring"}[positive[:2]]
    chain = [f"{module}.{'exact' if positive == 'RF files' else check_of(positive).__name__}"] + ["proof_record.write"] * (positive == "WR ac08")
    if call != " > ".join(chain) or not set(chain) <= called or consumer != CONSUMER[chain[-1].split(".")[0]]:
        return f"{positive} does not use it by way of {call} in {consumer}"
    test, _, rest = negative.partition(": ")
    damage, _, expected = rest.partition(" => ")
    if test != positive or not EVIDENCE.refuses(root, positive, path, damage, expected):
        return f"{positive} does not notice this damage to it: {rest}"
    if f"\n  {ci}:\n    runs-on: " not in (root / "VERIFY.txt").read_text(encoding="utf-8"):
        return f"not run by {ci}"
    if functional != "no":
        return "called functional, and no code that Zero runs needs it"
    if against != origin(root, path, positive) or final != state(path, positive):
        return f"held against {against}, {final}: not what {positive} does"
    return "" if hashlib.sha256((root / path).read_bytes()).hexdigest() == digest else "another file"


def table(root: Path) -> str:
    """W-01 the table: exactly the 55 restored files, and each point of each row is proven by running it"""
    listed = [l.split("\t") for l in (root / "WIRING.tsv").read_text(encoding="utf-8").splitlines()[1:]]
    want = {l.split("\t")[0]: l.split("\t")[3] for l in (root / "RESTORED_FILES.tsv").read_text(encoding="utf-8").splitlines()[1:]}
    want |= {CDC + u["path"].rsplit("/", 1)[-1]: u["body_sha256"] for u in load(root, "REQUIRED.json")}
    if [(r[0], r[1]) for r in listed] != list(want.items()):
        return "not the 55 files of Central, each once and in order"
    for r in listed:
        if len(r) != 10:
            return f"{r[0]}: not ten points"
        got = row(root, r)
        if got:
            return f"{r[0]}: {got}"
    sources = code(root)
    for path in want:
        parts = path.split("/")
        name = parts[-1] if parts[-1] not in ("README.md", "SHA256SUMS", "MANIFEST.sha256") else "/".join(parts[-2:])
        by = {p for p, text in sources.items() if name in text}
        if by != NAMED_BY.get(path, set()):
            return f"{path}: code names it: {sorted(by ^ NAMED_BY.get(path, set()))}"
    return ""


CHECKS = {"table": table, "ac08": ac08, "ac10": ac10, "ac11": ac11, "declarations": declarations, "operators": operators, "policy": policy,
          "freeze_schema": freeze_schema, "chunker": chunker, "pairs": pairs, "part": part, "references": references, "receipts": receipts}


def main() -> int:
    global RF, EVIDENCE, LISTED
    results = []

    def check(name: str, good: bool, got: str = "") -> None:
        results.append(bool(good))
        print(("PASS  " if good else "FAIL  ") + name + (f": {got}" if got and not good else ""))

    version = metadata.version("jsonschema")
    check(f"WR jsonschema is the pinned {JSONSCHEMA}", version == JSONSCHEMA, version)
    spec = importlib.util.spec_from_file_location("test_restored_files", KIT / "tools" / "test_restored_files.py")
    RF = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(RF)
    EVIDENCE, LISTED = Evidence(), DAMAGE()
    real = [Path(sys.argv[1]).resolve()] if len(sys.argv) > 1 else [KIT.parent / "layer1", KIT / "layer1"]
    with tempfile.TemporaryDirectory() as td:
        copy = Path(td).resolve() / "copy"
        for r in real:                                                   # everything but the large packages; three of their files are read
            shutil.copytree(r, copy, dirs_exist_ok=True, symlinks=True, ignore=lambda d, names: {"packages", ".git"} & set(names))
            for name in (RF.PART.format(j, j) for j in "BCD"):
                if (r / name).is_file():
                    (copy / name).parent.mkdir(parents=True)
                    shutil.copy2(r / name, copy / name)
        for name in ("WIRING.tsv", "REFERENCES.tsv", "examples", "proof_record.py"):
            (shutil.copytree if (HERE / name).is_dir() else shutil.copy2)(HERE / name, copy / name)
        shutil.copy2(KIT / "RESTORED_FILES.tsv", copy / "RESTORED_FILES.tsv")
        required = json.loads((KIT / "migration/REQUIRED_CENTRAL_488bbf9.json").read_text(encoding="utf-8"))["required"]
        (copy / "REQUIRED.json").write_text(json.dumps([u for u in required if u["path"].startswith("Chunking/FastCDC/1/")]), encoding="utf-8")
        index = json.loads((KIT / "migration/PACKAGES.json").read_text(encoding="utf-8"))["packages"]
        (copy / "PACKAGE_ZIPS.json").write_text(json.dumps({p["name"]: p["zip_sha256"] for p in index}), encoding="utf-8")
        job, steps = ((KIT.parent / n).read_text(encoding="utf-8") for n in (".github/workflows/slim-verify.yml", "kit/verify_slim.py"))
        started = "kit/verify_slim.py" in job and all(f'"{n}"' in steps for n in ("test_wiring.py", "test_restored_files.py"))
        (copy / "VERIFY.txt").write_text(job if started else "", encoding="utf-8")
        own = {"chunking", "Admission"}
        naming = sorted(p.relative_to(copy).as_posix() for p in copy.rglob("*.py") if b"fastcdc" in p.read_bytes().lower() and p.parts[0] not in own)
        (copy / "PYTHON_NAMES_FASTCDC").write_text("\n".join(naming), encoding="utf-8")
        for name, f in CHECKS.items():
            got = f(copy)
            check("WR " + " ".join(f.__doc__.split()), got == "", got)
        if not all(results):
            print(f"{sum(results)}/{len(results)} checks passed")
            return 1

        kept = EVIDENCE.runs                                             # a run is kept while the files that it reads stay as they are
        for name, path, change, expected in LISTED:
            EVIDENCE.runs = {} if path in FRESH else kept
            got = damaged(copy, CHECKS[name], path, change)
            check(f"WR {name} notices {Path(path).name}: {expected}", expected in got and not got.startswith("crash"), got or "accepted")

        EVIDENCE.runs = kept
        # False entries. Every point of every row is replaced by nothing, by made-up words and by every other row's value,
        # and so is every group of points that could cover for each other.
        def lies(rows: list[list[str]], groups: tuple, more, judge) -> tuple[int, list]:
            told, believed = 0, []
            for entry in rows:
                false = [tuple(o[c] if c in g else entry[c] for c in range(len(entry))) for g in groups for o in rows]
                false += [(*entry[:c], word, *entry[c + 1:]) for g in groups if len(g) == 1 for c in g for word in ("", "made up")] + more(entry)
                for lie in dict.fromkeys(false):
                    if list(lie) != entry:
                        told += 1
                        if not judge(list(lie)):
                            believed.append([(c, w) for c, w in enumerate(lie) if c == 0 or w != entry[c]])
            return told, believed

        def of_table(e: list[str]) -> list[tuple]:
            """Lies that fit this row: what a check says when it does not notice, or crashes, and call paths that lead further."""
            words = [(4, e[4] + " > test_wiring.load"), (4, "test_wiring.main"), (5, "WR table"), (5, "RF nothing"), (7, "gate"), (8, "yes"),
                     (6, f"{e[5]}: as listed => "), (6, f"{e[5]}: as listed => e")]
            for kind, change in ((BYTE, first_byte), (NAME, one_more_name), (HASH, other_hash)):
                said = damaged(copy, check_of(e[5]), e[0], change)
                if said == "" or said.startswith("crash"):
                    words.append((6, f"{e[5]}: {kind} => {said}"))
            return [(*e[:c], w, *e[c + 1:]) for c, w in words]
        rows, entries = ([l.split("\t") for l in (copy / n).read_text(encoding="utf-8").splitlines()[1:]] for n in ("WIRING.tsv", "REFERENCES.tsv"))
        told, believed = lies(rows, (*((c,) for c in range(1, 10)), (3, 4), (5, 6), (4, 5, 6), (3, 4, 5, 6), (2, 3, 4, 5, 6, 9)), of_table, lambda r: row(copy, r))
        check(f"WR each of {told} false entries in the table is refused", told > 3000 and not believed, str(believed[:3]))
        there_is, sources = names(copy), code(copy)
        told, believed = lies(entries, ((2,), (3,), (2, 3)), lambda e: [(*e[:2], w, x) for w in ("historical", "intentionally empty", "Live", "live", "unavailable") for x in (e[3], "")],
                              lambda e: label(copy, there_is, sources, e))
        check(f"WR each of {told} false entries in the references is refused", told > 500 and not believed, str(believed[:3]))
        check("WR the copy is whole again", all(f(copy) == "" for f in CHECKS.values()))
    print(f"{sum(results)}/{len(results)} wiring checks passed")
    return 0 if all(results) else 1


def swap(old: str, new: str, count: int = 1):
    def change(p: Path) -> None:
        text = p.read_text(encoding="utf-8")
        assert old in text, (p, old)
        p.write_text(text.replace(old, new, count), encoding="utf-8")
    return change


def DAMAGE() -> tuple:
    """(check, file, change, words that the check must say)"""
    put = lambda text: lambda p: p.write_text(text, encoding="utf-8")
    ex = "examples/admission_declaration.example.{}.json".format
    last = "chunking/fastcdc/1/profile.json\t"
    return (
        ("table", "WIRING.tsv", swap(last, "chunking/fastcdc/1/other.json\t"), "not the 55 files"),
        ("table", "WIRING.tsv", lambda p: p.write_text(p.read_text() + p.read_text().splitlines()[-1] + "\n"), "not the 55 files"),
        ("table", "WIRING.tsv", swap("\tverify\tno\t", "\tverify\tyes\t"), "called functional"),
        ("table", "WIRING.tsv", swap("\tDOCUMENT\n", "\tDOCUMENT\tx\n"), "not ten points"),
        ("table", "RESTORED_FILES.tsv", swap("0eb5dfb8", "0eb5dfb9"), "not the 55 files"),
        ("table", "REQUIRED.json", swap("7ae52a91", "7ae52a92"), "not the 55 files"),
        ("table", "tools/new_user.py", put("open('schemas/integrity/historical_fidelity_proof.schema.json')\n"), "code names it: ['tools/new_user.py']"),
        ("table", "VERIFY.txt", put("other"), "not run by verify"),
        ("table", WRITER, lambda p: p.write_text(p.read_text().replace("def write(", "def other(") + "\n\nwrite = other\n"), "does not use it by way of"),
        ("table", SKYFALL_SPEC, first_byte, "RF manifests fails"),
        ("table", C08, swap("- proof identifier;\n", ""), "WR ac08 fails"),
        ("table", EMPTY[0], put("x\n"), "WR references fails: compiler/operators/README.md is not empty"),
        ("receipts", RECEIPTS[1], swap("Standing: CANONICAL_CONCEPTUAL", "Standing: OPERATIONAL"), "the governance record and the admission differ: Standing"),
        ("receipts", RECEIPTS[1], swap("Human Gate decision: APPROVE", "Human Gate decision: DENY"), "differ: Human Gate decision"),
        ("receipts", RECEIPTS[1], swap("Object: AZIMUTH_CR001_REV3", "Object: AZIMUTH_CR001_REV2"), "differ: Object"),
        ("receipts", RECEIPTS[1], swap("Baseline: vTemporal.48.1.3", "Baseline: vTemporal.47.8.0"), "differ: Baseline"),
        ("receipts", RECEIPTS[1], swap("Authority: NONE", "Authority: FULL"), "differ: Authority"),
        ("receipts", RECEIPTS[1], swap("Standing: CANON", "Standing: X\nStanding: CANON"), "differ: Standing"),
        ("receipts", RECEIPTS[0], swap("73e24f16", "73e24f17"), "rev3: not the ZIP"),
        ("receipts", RECEIPTS[0], swap('"rev2",\n      "file', '"rev4",\n      "file'), "does not list rev1 to rev3"),
        ("receipts", RECEIPTS[0], swap('"authority": "NONE"', '"authority": "FULL"'), "authority or Human Gate differs"),
        ("receipts", RECEIPTS[2], swap("599800", "599801"), "arithmetic is wrong"),
        ("receipts", RECEIPTS[2], swap('"124^3 = 1,906,624"', '"124^3 = 1,906,625"'), "arithmetic is wrong"),
        ("receipts", RECEIPTS[2], swap("inclusive = 1,906,625", "inclusive = 1,906,624"), "arithmetic is wrong"),
        ("receipts", RECEIPTS[2], swap("8032b690", "8032b691"), "another archive"),
        ("receipts", RECEIPTS[2], swap("56464957", "56464958"), "another archive"),
        ("receipts", RECEIPTS[2], swap('"human_gate": "ACTIVE"', '"human_gate": "OFF"'), "authority or Human Gate differs"),
        ("receipts", RECEIPTS[3], swap("719ccbf2", "719ccbf3"), "another ZIP"),
        ("receipts", RECEIPTS[3], swap("vTemporal.48.1.3", "vTemporal.48.1.4"), "another release"),
        ("receipts", RECEIPTS[3], swap("GOLD_ADMISSION", "GOLD_ADMITTED"), "a file that is not there"),
        ("receipts", RECEIPTS[3], swap("GOLD_HUMAN_GATE_DECISION", "GOLD_DECISION"), "a file that is not there"),
        ("receipts", RECEIPTS[3], swap('"authority": "NONE"', '"authority": "FULL"'), "authority or Human Gate differs"),
        ("receipts", GOLD, first_byte, "another ZIP"),
        ("receipts", "canonical/azimuth/AZIMUTH_CR001_REV3_CANONICAL_SOURCE.zip", first_byte, "the admitted source is another ZIP"),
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
        ("references", "REFERENCES.tsv", swap("\tlive\tModules/Beagle", "\tlive\tModules/None"), "is not proven to be live, Modules/None"),
        ("references", "REFERENCES.tsv", swap("\tlive\tAccelerator", "\tAccelerator"), "without its four parts"),
        ("references", "REFERENCES.tsv", swap("\tlive\tAccelerator", "\thistorical\tAccelerator"), "not proven to be historical"),
        ("references", "REFERENCES.tsv", swap("\tlive\tAccelerator", "\tintentionally empty\tAccelerator"), "not proven to be intentionally empty"),
        ("references", "tools/writer.py", put("open('admission_route.json')\n"), "admission_route.json is not proven to be unavailable"),
        ("references", "docs/active_channel_limits.json", put("{}"), "one of 2"),
        ("part", V478 + "PART.json", swap('"order": 1', '"order": 2'), "differs from the manifest's part A"),
        ("part", V478 + "ASSEMBLY_MANIFEST.json", swap('"bytes": 14116240', '"bytes": 14116241'), "differs from the manifest's part A"),
        ("operators", "compiler/operators/operator_contract.md", swap("- Example: normalize.cert_event", "- Example: other"), "no longer describes these operators"),
        ("operators", "compiler/README.md", swap("- generated_pipeline.py (ephemeral)", "- other.py"), "no longer describes these operators"),
        ("references", "runtime/zervan_verify.py", put("x"), "runtime/zervan_verify.py is not proven to be unavailable"),
        ("references", EMPTY[1], put("text\n"), "is not empty"),
        ("references", "docs/Recovery_Git_Forensics_Playbook.md", lambda p: p.write_text(p.read_text() + "\nmore\n"), "stops in the middle"))


if __name__ == "__main__":
    raise SystemExit(main())
