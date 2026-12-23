"""New bounded arithmetic successor; not the recovered four-out/eight-in modulus.

Compare one unsigned scalar under identical declared Room/Box/question/frame/
snapshot/time/quantity/unit scope. Matching is conditional on supplied evidence.
No runtime, physical truth, optical/RF mechanism, or authority is established.
"""
from copy import deepcopy

SCOPE_KEYS = {'question_id', 'room_id', 'box_id', 'frame_id', 'snapshot_id',
              'time_id', 'quantity', 'unit'}


def unsigned(value):
    if type(value) is not int or value < 0:
        raise ValueError('nonnegative integer required; unknown is not zero')
    return value


def partition(value, modulus):
    value, modulus = unsigned(value), unsigned(modulus)
    if modulus == 0:
        raise ValueError('positive modulus required')
    return divmod(value, modulus)


def lattice_volume(extent, dimensions=3):
    extent, dimensions = unsigned(extent), unsigned(dimensions)
    if not extent or not dimensions:
        raise ValueError('positive extent and dimensions required')
    return extent ** dimensions


def encode_unsigned(value, width):
    value, width = unsigned(value), unsigned(width)
    if width == 0 or value >= 2 ** width:
        raise ValueError('positive width and representable value required')
    return format(value, f'0{width}b')


def decode_unsigned(bits):
    if type(bits) is not str or not bits or set(bits) - {'0', '1'}:
        raise ValueError('nonempty raw binary string required')
    return int(bits, 2)


def check_scope(scope):
    if type(scope) is not dict or set(scope) != SCOPE_KEYS:
        raise ValueError('complete typed scope required')
    if any(type(v) is not str or not v.strip() for v in scope.values()):
        raise ValueError('nonempty scope identifiers required')


def compare_states(candidates, observation):
    """Return every candidate, with an exact scalar comparison disposition.

    Values are nonnegative integers or None. Candidate bit width is encoding
    metadata, not an observation of extra information. An observation must be
    scoped and attributable. Unknown value remains unresolved. Different scope
    blocks comparison rather than refuting a state. Original records are copied.
    These are computational dispositions, not canonical qualification standings.
    """
    if type(candidates) is not list or not candidates:
        raise ValueError('nonempty candidate list required')
    if type(observation) is not dict or set(observation) != {'scope', 'value', 'source_ref'}:
        raise ValueError('typed observation required')
    check_scope(observation['scope'])
    if type(observation['source_ref']) is not str or not observation['source_ref'].strip():
        raise ValueError('observation source reference required')
    actual = observation['value']
    if actual is not None:
        unsigned(actual)
    seen, result = set(), []
    for candidate in candidates:
        if type(candidate) is not dict or set(candidate) != {'id', 'scope', 'value', 'width'}:
            raise ValueError('typed candidate required')
        cid = candidate['id']
        if type(cid) is not str or not cid.strip() or cid in seen:
            raise ValueError('distinct nonempty candidate identities required')
        seen.add(cid)
        check_scope(candidate['scope'])
        if candidate['scope'] != observation['scope']:
            raise ValueError('scope mismatch: do not compare different objects or intervals')
        width = unsigned(candidate['width'])
        if width == 0:
            raise ValueError('positive encoding width required')
        expected = candidate['value']
        if expected is not None:
            encode_unsigned(expected, width)
        disposition = ('UNRESOLVED' if actual is None or expected is None else
                       'OBSERVATION_MATCH' if expected == actual else
                       'OBSERVATION_CONTRADICTION')
        result.append({'candidate': deepcopy(candidate), 'observation': deepcopy(observation),
                       'disposition': disposition,
                       'evidence_ceiling': 'EXACT_SCOPED_SCALAR_COMPARISON_ONLY'})
    return result
