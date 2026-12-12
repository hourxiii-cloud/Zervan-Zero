"""INK key registry and Bouncer authorization service — test doubles with the interfaces the spec requires.
They model behavior for qualification; they are not production INK/Bouncer."""
import json

from .enc import canonical_json

PERMIT, DENY = "PERMIT", "DENY"
VALID, REVOKED, EXPIRED, UNREACHABLE = "VALID", "REVOKED", "EXPIRED", "UNREACHABLE"


class INK:
    def __init__(self):
        self.keys = {}
        self.revoked = set()

    def register(self, kid: bytes, pk: bytes):
        self.keys[kid] = pk

    def revoke(self, kid: bytes):
        self.revoked.add(kid)

    def resolve(self, kid: bytes):
        if kid in self.revoked:
            return None
        return self.keys.get(kid)


def scope_bytes(ops):
    return canonical_json({"ops": sorted(ops)})


def scope_ops(scope: bytes):
    o = json.loads(scope.decode("utf-8"))
    if canonical_json(o) != scope:
        raise ValueError("scope not canonical")
    ops = o["ops"]
    if not all(isinstance(x, int) and 0 <= x <= 255 for x in ops):
        raise ValueError("bad ops")
    return set(ops)


class Bouncer:
    def __init__(self, clock):
        self.clock = clock
        self.grants = {}  # auth_ref -> dict(kid, ops, expiry, state)
        self.reachable = True
        self.subscribers = []
        self.push_enabled = False

    def grant(self, auth_ref: bytes, kid: bytes, ops, ttl: float):
        self.grants[auth_ref] = {"kid": kid, "ops": set(ops), "expiry": self.clock.now() + ttl, "state": VALID}

    def admit(self, kid: bytes, auth_ref: bytes, scope: bytes):
        if not self.reachable:
            return DENY
        g = self.grants.get(auth_ref)
        if not g or g["kid"] != kid or g["state"] != VALID or self.clock.now() >= g["expiry"]:
            return DENY
        try:
            ops = scope_ops(scope)
        except Exception:
            return DENY
        return PERMIT if ops <= g["ops"] else DENY

    def expiry(self, auth_ref: bytes):
        g = self.grants.get(auth_ref)
        return g["expiry"] if g else 0.0

    def status(self, auth_ref: bytes):
        if not self.reachable:
            return UNREACHABLE
        g = self.grants.get(auth_ref)
        if not g:
            return REVOKED
        if g["state"] == REVOKED:
            return REVOKED
        if self.clock.now() >= g["expiry"]:
            return EXPIRED
        return VALID

    def revoke(self, auth_ref: bytes):
        if auth_ref in self.grants:
            self.grants[auth_ref]["state"] = REVOKED
        if self.push_enabled:
            for cb in list(self.subscribers):
                cb(auth_ref)

    def subscribe(self, cb):
        self.subscribers.append(cb)
