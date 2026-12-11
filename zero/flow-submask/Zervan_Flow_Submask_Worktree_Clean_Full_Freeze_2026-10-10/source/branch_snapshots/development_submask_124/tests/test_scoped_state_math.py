import copy
import unittest
from tools.scoped_state_math import (SCOPE_KEYS, compare_states, partition,
                                     lattice_volume, encode_unsigned, decode_unsigned)


def scope():
    return dict(question_id='q:byte', room_id='room:test', box_id='box:one',
                frame_id='frame:unsigned', snapshot_id='snapshot:one', time_id='time:one',
                quantity='register-value', unit='unsigned-integer')


def candidate(i, value=None):
    return dict(id=f's{i}', scope=scope(), value=i if value is None else value, width=8)


def observation(value):
    return dict(scope=scope(), value=value, source_ref='synthetic:observed-register')


class ScopedStateTests(unittest.TestCase):
    def test_lattice_arithmetic(self):
        self.assertEqual(lattice_volume(124), 1906624)

    def test_epoch_partition_is_integer_identity(self):
        q, r = partition(lattice_volume(124), 365)
        self.assertEqual((q, r), (5223, 229))
        self.assertEqual(q*365+r, lattice_volume(124))

    def test_register_roundtrip_every_byte(self):
        for i in range(256):
            bits = encode_unsigned(i, 8)
            self.assertEqual(len(bits), 8)
            self.assertEqual(decode_unsigned(bits), i)

    def test_every_observation_against_all_byte_states(self):
        states = [candidate(i) for i in range(256)]
        for observed in range(256):
            out = compare_states(states, observation(observed))
            self.assertEqual(len(out), 256)
            self.assertEqual([x['candidate']['value'] for x in out
                              if x['disposition'] == 'OBSERVATION_MATCH'], [observed])
            self.assertEqual(sum(x['disposition'] == 'OBSERVATION_CONTRADICTION'
                                 for x in out), 255)

    def test_173_cannot_validate_174(self):
        self.assertEqual(compare_states([candidate(174)], observation(173))[0]['disposition'],
                         'OBSERVATION_CONTRADICTION')

    def test_unknown_observation_preserves_all_states(self):
        out = compare_states([candidate(i) for i in range(256)], observation(None))
        self.assertTrue(all(x['disposition'] == 'UNRESOLVED' for x in out))

    def test_unknown_candidate_is_not_zero(self):
        c = candidate(0); c['value'] = None
        self.assertEqual(compare_states([c], observation(0))[0]['disposition'], 'UNRESOLVED')

    def test_each_scope_coordinate_blocks_unrelated_observation(self):
        for key in SCOPE_KEYS:
            o = observation(173); o['scope'][key] = 'different'
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'scope mismatch'):
                compare_states([candidate(173)], o)

    def test_source_reference_required(self):
        for value in ('', None, 0, ' '):
            o = observation(173); o['source_ref'] = value
            with self.assertRaises(ValueError):
                compare_states([candidate(173)], o)

    def test_inputs_and_alternatives_preserved(self):
        cs = [candidate(173), candidate(174)]; o = observation(173)
        before = copy.deepcopy((cs, o)); out = compare_states(cs, o)
        self.assertEqual((cs, o), before)
        out[0]['candidate']['scope']['box_id'] = 'changed return'
        self.assertEqual((cs, o), before)

    def test_encoding_width_is_not_new_information(self):
        self.assertEqual(decode_unsigned(encode_unsigned(124, 7)),
                         decode_unsigned(encode_unsigned(124, 8)))

    def test_overflow_and_bad_bits_rejected(self):
        for value, width in [(256,8),(-1,8),(1,0),(True,8),(1,False)]:
            with self.assertRaises(ValueError): encode_unsigned(value, width)
        for bits in ['', '102', 101, None]:
            with self.assertRaises(ValueError): decode_unsigned(bits)

    def test_invalid_arithmetic_rejected(self):
        for value in (None, True, -1, 1.5):
            with self.assertRaises(ValueError): partition(value,365)
        with self.assertRaises(ValueError): partition(124,0)
        with self.assertRaises(ValueError): lattice_volume(124,0)

    def test_duplicates_and_extra_fields_rejected(self):
        with self.assertRaises(ValueError): compare_states([candidate(1),candidate(1)],observation(1))
        o=observation(1);o['authority']='CANONICAL'
        with self.assertRaises(ValueError): compare_states([candidate(1)],o)

    def test_invalid_observation_values_rejected(self):
        for value in (True,-1,1.5,'173',float('nan')):
            with self.assertRaises(ValueError): compare_states([candidate(173)],observation(value))


if __name__ == '__main__': unittest.main()
