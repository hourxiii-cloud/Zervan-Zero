import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from zpqc import crypto, sim, constants as C, session as S  # noqa: E402
from zpqc.authority import INK, Bouncer  # noqa: E402


class Pair:
    """Initiator/Responder pair on a simulated Genesis link."""
    def __init__(self, ops=(1, 2), grant_ops=None, ttl=1e9, seed=1, start=True, **chan):
        self.clock = S.Clock()
        self.ink = INK()
        self.bouncer = Bouncer(self.clock)
        self.skI, self.pkI = crypto.dsa_generate()
        self.skR, self.pkR = crypto.dsa_generate()
        self.kI, self.kR = crypto.kid_of(self.pkI), crypto.kid_of(self.pkR)
        self.ink.register(self.kI, self.pkI)
        self.ink.register(self.kR, self.pkR)
        self.auth = b"auth-ref-1"
        self.bouncer.grant(self.auth, self.kI, grant_ops if grant_ops is not None else ops, ttl)
        self.ops = list(ops)
        self.I = S.Endpoint("I", "I", self.skI, self.pkI, self.ink, self.bouncer, self.clock,
                            peer_kid=self.kR, auth_ref=self.auth, ops=ops)
        self.R = S.Endpoint("R", "R", self.skR, self.pkR, self.ink, self.bouncer, self.clock)
        self.L = sim.Link(self.I, self.R, self.clock, seed=seed, **chan)
        if start:
            self.I.start(self.ops)

    def establish(self, limit=3000):
        self.L.run(until=lambda: self.I.state in ("ADMITTED", "TERMINATED") and
                   self.R.state in ("ADMITTED", "TERMINATED", "PRE"), limit=limit)
        # let R's beacon stop
        self.L.run(n=4)
        return self.I.state == "ADMITTED" and self.R.state == "ADMITTED"

    def run(self, n):
        self.L.run(n=n)

    def run_until(self, f, limit=200000):
        self.L.run(until=f, limit=limit)
