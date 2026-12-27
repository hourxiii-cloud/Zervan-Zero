"""Bounded synthetic prototype tests; not a Zervan runtime or parent validator."""
import collections, copy, hashlib, json, random, statistics, time, zlib
from pathlib import Path

ROOT = Path(__file__).parent
SEED = 1060003
rng = random.Random(SEED)
cases = []

def record(name, expected, actual, detail=None):
    cases.append(dict(name=name, expected=expected, actual=actual,
                      passed=expected == actual, detail=detail))

def balance(start, adds, removes, end, units, adjustment=0, evidence=None):
    if any(x is None for x in (start, adds, removes, end, adjustment)):
        return 'UNKNOWN'
    if len(set(units)) != 1:
        return 'UNIT_MISMATCH'
    if adjustment and not evidence:
        return 'UNSUPPORTED_ADJUSTMENT'
    return 'CONSISTENT' if end == start + adds - removes + adjustment else 'RESIDUAL'

def handoff(sent, received, pending=(), rejected=(), transform=None,
            sent_version=1, received_version=1, current=True):
    if not current or sent_version != received_version:
        return 'TEMPORAL_UNRESOLVED'
    expected = list(sent) if transform is None else transform(list(sent))
    actual = list(received) + list(pending) + list(rejected)
    return 'RECONCILED' if collections.Counter(expected) == collections.Counter(actual) else 'IDENTITY_MISMATCH'

def dispositions(ids, rows):
    allowed = {'kept', 'excluded', 'deferred', 'contradicted', 'unresolved', 'NULL'}
    if any(status not in allowed for _, status in rows):
        return 'INVALID_STATUS'
    return 'COMPLETE' if collections.Counter(ids) == collections.Counter(i for i, _ in rows) else 'INCOMPLETE'

record('known balance', 'CONSISTENT', balance(10,4,2,12,['item']*5))
record('missing is not zero', 'UNKNOWN', balance(10,None,2,8,['item']*5))
record('incompatible units', 'UNIT_MISMATCH', balance(10,4,2,12,['item','second','item','item','item']))
record('balancing plug', 'UNSUPPORTED_ADJUSTMENT', balance(10,4,2,99,['item']*5,87))
record('attributed correction', 'CONSISTENT', balance(10,4,2,13,['item']*5,1,'fixture:event7'))
record('stale handoff', 'TEMPORAL_UNRESOLVED', handoff(['x'],['x'],current=False))
record('different versions', 'TEMPORAL_UNRESOLVED', handoff(['x'],['x'],received_version=2))
record('pending acknowledged', 'RECONCILED', handoff(['a','b'],['a'],pending=['b']))
record('pending double counted', 'IDENTITY_MISMATCH', handoff(['a','b'],['a','b'],pending=['b']))
record('declared expansion', 'RECONCILED', handoff(['a'],['a:0','a:1'],transform=lambda ids:[i+':'+str(j) for i in ids for j in range(2)]))
record('undeclared expansion', 'IDENTITY_MISMATCH', handoff(['a'],['a:0','a:1']))
record('NULL and plurality retained', 'COMPLETE', dispositions(['a','b','c'],[('a','kept'),('b','kept'),('c','NULL')]))
record('duplicate disposition conceals omitted candidate', 'INCOMPLETE', dispositions(['a','b'],[('a','kept'),('a','excluded')]))

# Labelled injected faults, using fresh identifiers rather than previous fixtures.
fuzz = collections.Counter()
for n in range(1000):
    ids = [f'f{n}:{i}' for i in range(rng.randint(3,40))]
    received = ids[:]; rng.shuffle(received)
    record(f'fuzz:{n}:valid', 'RECONCILED', handoff(ids,received)); fuzz['valid'] += 1
    wrong = received[:]; wrong[0] = f'foreign:{n}'
    record(f'fuzz:{n}:substitution', 'IDENTITY_MISMATCH', handoff(ids,wrong)); fuzz['identity_faults'] += 1
    assert len(wrong) == len(ids)  # arithmetic count check cannot detect this fault
    duplicate = received[:]; duplicate[0] = duplicate[1]
    record(f'fuzz:{n}:echo', 'IDENTITY_MISMATCH', handoff(ids,duplicate)); fuzz['identity_faults'] += 1
    record(f'fuzz:{n}:loss', 'IDENTITY_MISMATCH', handoff(ids,received[:-1])); fuzz['count_faults'] += 1
    record(f'fuzz:{n}:extra', 'IDENTITY_MISMATCH', handoff(ids,received+[f'extra:{n}'])); fuzz['count_faults'] += 1
    rows = [(i,'kept') for i in ids]; rows[-1] = (ids[0],'unresolved')
    record(f'fuzz:{n}:dispositions', 'INCOMPLETE', dispositions(ids,rows)); fuzz['disposition_faults'] += 1

# Multi-Box ledger: independently replay movements to reconstruct locations.
box_count=64; tokens=4096; event_count=20000
initial={f't{i}':rng.randrange(box_count) for i in range(tokens)}
locations=initial.copy(); events=[]
for index in range(event_count):
    token=f't{rng.randrange(tokens)}'; source=locations[token]
    dest=rng.randrange(box_count-1); dest += dest >= source
    events.append(dict(id=index,token=token,source=source,destination=dest))
    locations[token]=dest
replay=initial.copy(); adds=[0]*box_count; removes=[0]*box_count
for event in events:
    assert replay[event['token']] == event['source']
    replay[event['token']]=event['destination']
    removes[event['source']]+=1; adds[event['destination']]+=1
record('ledger identity replay', True, replay==locations)
starts=collections.Counter(initial.values()); ends=collections.Counter(locations.values())
for box in range(box_count):
    record(f'ledger box:{box}', 'CONSISTENT', balance(starts[box],adds[box],removes[box],ends[box],['token']*5))
record('internal transfers conserve global quantity', tokens, sum(ends.values()))
record('internal transfer cancellation', 0, sum(adds)-sum(removes))

# Deliberately compensate two Box errors; global total still passes.
bad_ends=ends.copy(); bad_ends[0]+=1; bad_ends[1]-=1
record('compensating errors evade aggregate', tokens, sum(bad_ends.values()))
record('compensating error local0', 'RESIDUAL', balance(starts[0],adds[0],removes[0],bad_ends[0],['token']*5))
record('compensating error local1', 'RESIDUAL', balance(starts[1],adds[1],removes[1],bad_ends[1],['token']*5))

# Explicit boundary counterexamples: arithmetic alone cannot certify semantics.
record('false premise still balances', 'CONSISTENT', balance(999,4,2,1001,['item']*5))
roots=['source0','source0','source0']
record('three views share one witness root', 1, len(set(roots)))
budget=5; performed=0
while performed < budget: performed+=1
record('unresolved recheck stops at budget', budget, performed)

payload={'question':'fresh synthetic transfer/reconstruction inquiry', 'seed':SEED,
         'producer':'single Python prototype','authority':'NONE','human_gate':'ACTIVE',
         'initial':initial,'events':events,'final':locations,
         'accounts':{'start':{str(k):v for k,v in starts.items()},'add':adds,'remove':removes,'end':{str(k):v for k,v in ends.items()}},
         'box_key_encoding':'decimal string of integer Box index; add/remove arrays indexed by that integer',
         'unresolved':['physical truth','native integration'],
         'dependencies':['all events from same synthetic generator'],
         'formula':'end=start+add-remove','units':'identified token','scope':list(range(box_count))}
raw=json.dumps(payload,sort_keys=True,separators=(',',':')).encode()
(ROOT/'synthetic_input.json').write_bytes(raw)
compression=[]
for level in (1,6,9):
    times=[]; restores=[]
    for repeat in range(3):
        start=time.perf_counter_ns(); encoded=zlib.compress(raw,level); times.append((time.perf_counter_ns()-start)/1e6)
        start=time.perf_counter_ns(); restored=zlib.decompress(encoded); restores.append((time.perf_counter_ns()-start)/1e6)
    record(f'codec level{level} bytes', True, raw==restored)
    reconstructed=json.loads(restored)
    record(f'codec level{level} relationships', True, reconstructed==payload)
    compression.append(dict(level=level,raw_bytes=len(raw),compressed_bytes=len(encoded),ratio=len(raw)/len(encoded),
                            compression_ms_median=statistics.median(times),restoration_ms_median=statistics.median(restores)))
encoded=zlib.compress(raw,6)
damaged=bytearray(encoded); damaged[len(damaged)//2]^=1
try:
    recovered=zlib.decompress(damaged); corruption_detected=(recovered!=raw)
except zlib.error:
    corruption_detected=True
record('one-bit damaged codec rejected or differs', True, corruption_detected)
try:
    zlib.decompress(encoded[:-5]); truncated_rejected=False
except zlib.error:
    truncated_rejected=True
record('truncated return rejected', True, truncated_rejected)
summary={'question':payload['question'],'final':locations}
summary_raw=json.dumps(summary).encode()
summary_restored=json.loads(zlib.decompress(zlib.compress(summary_raw)))
record('round-trip incomplete summary does not restore obligations', True, 'events' not in summary_restored)

results={'seed':SEED,'scope':'synthetic Python prototype and codec tests only',
         'ledger':{'boxes':box_count,'tokens':tokens,'events':event_count},
         'checks':len(cases),'passed':sum(c['passed'] for c in cases),'failed':sum(not c['passed'] for c in cases),
         'fuzz_counts':dict(fuzz),'compression':compression,'cases':cases,
         'input_sha256':hashlib.sha256(raw).hexdigest(),'input_sha512':hashlib.sha512(raw).hexdigest()}
(ROOT/'results.json').write_text(json.dumps(results,indent=2)+'\n')
print(json.dumps({k:v for k,v in results.items() if k!='cases'},indent=2))
assert results['failed']==0
