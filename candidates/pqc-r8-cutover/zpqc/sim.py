"""Deterministic slot simulator: one envelope opportunity per direction per slot at 48.1875 Hz.
Envelopes pass through Genesis pack/unpack (512 B). Optional loss / delay (reorder) / duplication / filter."""
import random

from . import genesis
from .session import Clock


class Channel:
    def __init__(self, rng, loss=0.0, max_delay=0, dup=0.0, drop_fn=None, tamper_fn=None, delay_fn=None):
        self.rng, self.loss, self.max_delay, self.dup = rng, loss, max_delay, dup
        self.drop_fn, self.tamper_fn, self.delay_fn = drop_fn, tamper_fn, delay_fn
        self.q = []  # (deliver_slot, order, env)
        self.n = 0
        self.stats = {"sent": 0, "lost": 0, "dup": 0, "delivered": 0}
        self.log = []  # (send_slot, deliver_slot, envelope) for replay tests

    def put(self, slot, env, index):
        self.stats["sent"] += 1
        if self.drop_fn and self.drop_fn(index, env):
            self.stats["lost"] += 1
            return
        if self.rng.random() < self.loss:
            self.stats["lost"] += 1
            return
        if self.tamper_fn:
            env = self.tamper_fn(index, env)
        copies = 2 if self.rng.random() < self.dup else 1
        if copies == 2:
            self.stats["dup"] += 1
        for _ in range(copies):
            d = slot + 1 + (self.rng.randint(0, self.max_delay) if self.max_delay else 0)
            if self.delay_fn:
                d += self.delay_fn(index, env)
            self.n += 1
            self.q.append((d, self.n, env))
            self.log.append((slot, d, env))

    def take(self, slot):
        due = sorted([x for x in self.q if x[0] <= slot], key=lambda x: (x[0], x[1]))
        self.q = [x for x in self.q if x[0] > slot]
        self.stats["delivered"] += len(due)
        return [x[2] for x in due]


class Link:
    def __init__(self, a, b, clock: Clock, seed=1, **chan):
        rng = random.Random(seed)
        self.a, self.b, self.clock = a, b, clock
        ab = {k[3:]: v for k, v in chan.items() if k.startswith("ab_")}
        ba = {k[3:]: v for k, v in chan.items() if k.startswith("ba_")}
        common = {k: v for k, v in chan.items() if not (k.startswith("ab_") or k.startswith("ba_"))}
        self.ab = Channel(rng, **{**common, **ab})
        self.ba = Channel(rng, **{**common, **ba})
        self.sent = {a.name: 0, b.name: 0}
        self.hooks = []

    def step(self):
        slot = self.clock.slot
        for env in self.ab.take(slot):
            self.b.receive(*genesis.unpack(env))
        for env in self.ba.take(slot):
            self.a.receive(*genesis.unpack(env))
        for ep, ch in ((self.a, self.ab), (self.b, self.ba)):
            out = ep.tick()
            if out is not None:
                env = genesis.pack(*out)
                ch.put(slot, env, self.sent[ep.name])
                self.sent[ep.name] += 1
        for h in self.hooks:
            h(slot)
        self.clock.slot += 1

    def run(self, n=None, until=None, limit=200000):
        k = 0
        while True:
            if n is not None and k >= n:
                return
            if until is not None and until():
                return
            if k >= limit:
                raise RuntimeError("simulation limit reached")
            self.step()
            k += 1
