"""Common encoding (R3 A1): unsigned big-endian integers and lp(x) = u32(len) || x."""
import json
import struct


class ParseError(ValueError):
    pass


def u8(v): return struct.pack(">B", v)
def u16(v): return struct.pack(">H", v)
def u32(v): return struct.pack(">I", v)
def u64(v): return struct.pack(">Q", v)


def lp(x) -> bytes:
    if isinstance(x, str):
        x = x.encode("ascii")
    return u32(len(x)) + bytes(x)


class Reader:
    """Strict parser: every read is bounds-checked; trailing bytes are an error."""

    def __init__(self, data: bytes):
        self.d = bytes(data)
        self.i = 0

    def take(self, n: int) -> bytes:
        if n < 0 or self.i + n > len(self.d):
            raise ParseError("truncated")
        b = self.d[self.i:self.i + n]
        self.i += n
        return b

    def u8(self): return self.take(1)[0]
    def u16(self): return struct.unpack(">H", self.take(2))[0]
    def u32(self): return struct.unpack(">I", self.take(4))[0]
    def u64(self): return struct.unpack(">Q", self.take(8))[0]

    def lp(self, limit: int) -> bytes:
        n = self.u32()
        if n > limit:
            raise ParseError("length over limit")
        return self.take(n)

    def end(self):
        if self.i != len(self.d):
            raise ParseError("trailing bytes")


def canonical_json(obj) -> bytes:
    """RFC 8785 (JCS) for the subset this package emits: objects, arrays, strings, booleans,
    null and integers |n| < 2**53. Floats are refused (JCS number serialization is not needed here).
    Keys sorted by UTF-16 code units, as JCS requires."""
    def check(o):
        if isinstance(o, bool) or o is None or isinstance(o, str):
            return
        if isinstance(o, int):
            if abs(o) >= 2 ** 53:
                raise ValueError("integer outside I-JSON range; encode as string")
            return
        if isinstance(o, float):
            raise ValueError("floats not permitted in canonical records")
        if isinstance(o, list):
            for x in o:
                check(x)
            return
        if isinstance(o, dict):
            for k, v in o.items():
                if not isinstance(k, str):
                    raise ValueError("non-string key")
                check(v)
            return
        raise ValueError("unsupported type")

    def ser(o):
        if isinstance(o, dict):
            items = sorted(o.items(), key=lambda kv: kv[0].encode("utf-16-be"))
            return "{" + ",".join(json.dumps(k, ensure_ascii=False) + ":" + ser(v) for k, v in items) + "}"
        if isinstance(o, list):
            return "[" + ",".join(ser(x) for x in o) + "]"
        return json.dumps(o, ensure_ascii=False)

    check(obj)
    return ser(obj).encode("utf-8")
