"""Check candidate load routes and byte bindings, not physical or historical truth."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROUTE = 'canonical/geometry/SCOPED_STATE_ADMISSION.json'


def validate(root=ROOT):
    a = json.loads((root / ROUTE).read_text())
    v = json.loads((root / 'VERSION.json').read_text())
    if a['release'] != v['version'] or v.get('scoped_state_admission') != ROUTE:
        raise ValueError('release/admission mismatch')
    if (a['authority'], a['human_gate'], a['producer'], a['work_id']) != ('NONE','ACTIVE','CHAT','NONE'):
        raise ValueError('control/producer drift')
    if a['original_modulus_recovered'] is not False or a['physical_runtime_validated'] is not False:
        raise ValueError('unsupported execution claim')
    if a['standing'] != 'CANDIDATE; CANONICAL SUPPLEMENT ONLY AFTER VERIFIED MAIN PUBLICATION':
        raise ValueError('standing drift')
    expected = ['change_requests/source/TEMPORAL_RESONANCE_EQUATIONS_2026_10_09.md',
                'contracts/question/WORLD_BOX_REPRESENTATION_V42_5_2.md',
                'canonical/geometry/RELATIONAL_FLOW_PRESSURE_VORTEX_CROSS_SCALE_GEOMETRY.md',
                'canonical/geometry/RELATIONAL_FLOW_MATHEMATICS.md',
                'canonical/geometry/SCOPED_STATE_MATHEMATICS.md']
    if a['load_order'] != expected:
        raise ValueError('full predecessor-first load required')
    paths = []
    for item in a['bindings']:
        p = Path(item['path'])
        if p.is_absolute() or '..' in p.parts or str(p) in paths:
            raise ValueError('unsafe/duplicate binding')
        paths.append(str(p))
        b = (root/p).read_bytes()
        if len(b) != item['size_bytes'] or any(hashlib.new(h,b).hexdigest()!=item[h]
                                               for h in ('sha256','sha512')):
            raise ValueError(f'artifact mismatch: {p}')
    needed = expected + ['tools/scoped_state_math.py', 'tools/validate_scoped_state_admission.py',
                         'tests/test_scoped_state_math.py', 'tests/test_scoped_state_admission.py',
                         'tools/validate_world_box_v42_5_2.py',
                         'verification/geometry/SCOPED_STATE_SOURCE_PACKAGE_INDEX.json']
    if set(paths) != set(needed):
        raise ValueError('binding set incomplete or unexpected')
    entry = (root/v['canonical_entry']).read_text()
    for path in [ROUTE, *expected]:
        if '/'+path not in entry:
            raise ValueError(f'entry load missing: {path}')
    initiation = (root/v['initiation_call']).read_text()
    if '/'+ROUTE not in initiation:
        raise ValueError('initiation admission missing')
    return a


if __name__ == '__main__':
    validate()
    print('SCOPED STATE ADMISSION: PASS — full source, predecessors, successor, code/tests and load routes')
    print('Original four-out/eight-in modulus and physical runtime: NOT VALIDATED')
