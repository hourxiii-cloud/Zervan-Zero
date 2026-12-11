"""Developmental remasking branch; not the recovered native modulus.

124 is a declared lattice baseline, not register width. Added mask positions
expose bits already present in supplied raw input. Raw input is retained.
"""
from tools.scoped_state_math import unsigned, encode_unsigned


def indices(values, width):
    if type(values) not in (list, tuple):
        raise ValueError('explicit bit positions required')
    if any(type(i) is not int or i < 0 or i >= width for i in values):
        raise ValueError('position outside raw input')
    if len(set(values)) != len(values):
        raise ValueError('duplicate bit position')
    return set(values)


def selected_value(raw, positions):
    # LSB-indexed source positions; pack ascending positions into output LSBs.
    return sum(((raw >> source) & 1) << output
               for output, source in enumerate(sorted(positions)))


def remask(raw, width, active, remove, expose, source_ref, baseline=124):
    if type(baseline) is not int or baseline != 124:
        raise ValueError('this developmental branch fixes baseline at 124 units')
    raw, width = unsigned(raw), unsigned(width)
    encode_unsigned(raw, width)
    active, remove, expose = [indices(x, width) for x in (active, remove, expose)]
    if len(remove) != 4 or len(expose) != 8:
        raise ValueError('exactly four removed and eight exposed positions required')
    if not remove <= active:
        raise ValueError('removed positions must currently be active')
    if expose & active:
        raise ValueError('exposed positions must currently be masked out')
    if type(source_ref) is not str or not source_ref.strip():
        raise ValueError('raw source attribution required')
    new = (active - remove) | expose
    return dict(standing='DEVELOPMENTAL_BRANCH_ONLY', baseline_units=baseline,
                source_ref=source_ref, raw=raw, raw_width=width,
                old_positions=sorted(active), removed_positions=sorted(remove),
                exposed_positions=sorted(expose), new_positions=sorted(new),
                old_selected=selected_value(raw, active),
                new_selected=selected_value(raw, new),
                old_active_width=len(active), new_active_width=len(new),
                active_width_change=len(new)-len(active),
                removed_value=selected_value(raw, remove),
                exposed_value=selected_value(raw, expose),
                created_raw_bits=0,
                recovered_original_modulus=False)
