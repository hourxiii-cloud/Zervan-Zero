"""W1 node process: one ZERVAN node on its own clock, its own vault, its own O-6 trust store, talking to its peer over
a real UDP socket (through the impairment relay). One Genesis envelope (512 B) per datagram, at most one per revolution.

Usage: node.py <config.json>
Config: {"role": "A"|"B", "port", "relay_port", "ctl_port", "workdir", "ppm", "offset_ns", "asym_ns",
         "pqc_dir", "gtx_dir"}. The vault library comes from ZPQC_VAULT_LIB (this node's own production build).

Startup: the node creates its identity key (K1) inside its vault, writes the public key to <workdir>/<role>.pk and waits
for <workdir>/provision.json from the TEST gate (root public key, signed O-6 records, link id, peer key, gate keys for
the Genesis streams). Signed records published later as <workdir>/records/NNNN.hex are applied on the "reload" command.
The transport starts only with a confirmed O-6 Admission for this node's end of the link.

Each revolution boundary (on this node's Chronos ring, see chronos.py): the PQC endpoint is ticked; if it has an
envelope, all 32 movements are authorized by the Genesis gate (gtx Stream + Signer, frozen GTX R3 code) and the
envelope goes out as one datagram. Received datagrams get a revolution identity from the Chronos sync (or none); the
PQC session authenticates every envelope and enforces its own sequence and replay rules.

Control (test orchestration only, localhost JSON over UDP, not part of the protocol under test): status, start,
reset, rekey, reload, step_clock, set_asym, data, stop."""
import hashlib
import json
import os
import select
import socket
import struct
import sys
import time


def main(cfg_path):
    cfg = json.load(open(cfg_path))
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sys.path.insert(0, cfg["pqc_dir"])
    sys.path.insert(0, cfg["gtx_dir"])
    from w1 import chronos as CH, ring as RG
    from zpqc import crypto, custody as O, session as S, authority as AU, constants as PC
    from gtx import envelope as E, gate as G, transport as GT

    role, wd = cfg["role"], cfg["workdir"]
    peer_role = "B" if role == "A" else "A"
    mono0 = time.monotonic_ns()
    unix_ms0 = int(time.time() * 1000)

    class NodeClock:
        """This node's local clock: monotonic time scaled by (1 + ppm) plus an offset; steps are test injections."""
        def __init__(self):
            self.ppm = cfg.get("ppm", 0.0) * 1e-6
            self.off = float(cfg.get("offset_ns", 0.0))
            self.slot = 0

        def local_ns(self):
            return (time.monotonic_ns() - mono0) * (1 + self.ppm) + self.off

        def real_wait(self, local_dt_ns):
            return max(local_dt_ns, 0.0) / (1 + self.ppm) / 1e9

        def now(self):  # session clock: seconds on this node's clock
            return self.local_ns() / 1e9

        def now_ms(self):  # session / O-6 calendar clock (UTC ms on this node's clock)
            return unix_ms0 + int(self.local_ns() / 1e6)

    clk = NodeClock()
    sk, pk = crypto.dsa_generate()
    kid = crypto.kid_of(pk)
    open(os.path.join(wd, role + ".pk.tmp"), "w").write(pk.hex())
    os.replace(os.path.join(wd, role + ".pk.tmp"), os.path.join(wd, role + ".pk"))
    prov_path = os.path.join(wd, "provision.json")
    while not os.path.exists(prov_path):
        time.sleep(0.05)
    prov = json.load(open(prov_path))
    root_pk = bytes.fromhex(prov["root_pk"])
    link_id = bytes.fromhex(prov["link_id"])
    peer_pk = bytes.fromhex(prov["pk_" + peer_role])
    peer_kid = crypto.kid_of(peer_pk)
    store = O.TrustStore(prov["env"], root_pk, sk, clk.now_ms() // 1000)
    applied = set()

    def apply_records():
        rdir = os.path.join(wd, "records")
        n = 0
        for fn in sorted(os.listdir(rdir)):
            if fn in applied or not fn.endswith(".hex"):
                continue
            w = bytes.fromhex(open(os.path.join(rdir, fn)).read().strip())
            t = O.parse(w).type
            fn_ = {O.DELEGATE: store.accept_delegation, O.BASE_LIST: store.accept_base_list,
                   O.ADDITION: store.accept_addition, O.ISSUE: store.accept_issue, O.RENEW: store.accept_renew}[t]
            fn_(w, clk.now_ms() // 1000)
            applied.add(fn)
            n += 1
        return n
    apply_records()

    ink = AU.INK()
    ink.register(kid, pk)
    ink.register(peer_kid, peer_pk)
    bouncer = AU.Bouncer(clk)
    auth = b"w1-auth"
    kid_i = kid if role == "A" else peer_kid
    bouncer.grant(auth, kid_i, (1, 2), 1e9)
    ops = (1, 2)
    sid_out = 1 if role == "A" else 2
    gkey = bytes.fromhex(prov["gate_key_%d" % sid_out])
    stream = GT.Stream(sid_out, G.Gate(link_id, gkey, sid_out))
    signer = G.Signer(gkey, link_id, sid_out)

    st = {"ep": None, "sync": None, "data_on": False, "sent": [], "recv": [], "tx": 0, "rx": 0, "dup": 0,
          "ident_none": 0, "ident_conflict": 0, "app_withheld": {}, "rx_stamp_fallback": 0, "last_rev_in": -1, "rev": -1, "admission": None, "stop": False,
          "sessions": 0, "terminations": [], "start_refused": [], "seq": 0, "last_arrival": 0.0, "seen": {},
          "late_boundary_ns_max": 0.0}
    origin = clk.local_ns() + RG.REVOLUTION_NS

    def new_sync():
        if role == "A":
            o = origin  # A's ring never moves
        else:  # B restarts free-running, numbering continued so the next boundary is one revolution away
            o = clk.local_ns() + RG.REVOLUTION_NS - (st["rev"] + 1) * RG.REVOLUTION_NS
        return CH.ChronosSync(role, o, cfg.get("asym_ns", 2e5))

    def new_endpoint():
        if role == "A":
            ep = S.Endpoint("A", "I", sk, pk, ink, bouncer, clk, peer_kid=peer_kid, auth_ref=auth, ops=ops,
                            custody=store, link_id=link_id)
        else:
            ep = S.Endpoint("B", "R", sk, pk, ink, bouncer, clk, custody=store)
        ep.on_timing = lambda d: st["sync"].on_timing(d, st["last_arrival"])
        return ep

    def admit():
        """Transport-side O-6 check: a confirmed Admission for this node's end of the link."""
        try:
            adm = store.admission(link_id, kid, peer_kid, clk.now_ms() // 1000)
            adm.confirm(store, clk.now_ms() // 1000)
            st["admission"] = "confirmed"
            return True
        except O.TrustError as e:
            st["admission"] = "refused: %s" % e
            return False

    def reset():
        if st["ep"] is not None and st["ep"].state != "TERMINATED":
            st["ep"].terminate("reset")
        st["ep"], st["sync"] = None, new_sync()
        st["last_rev_in"] = -1
        if admit():
            st["ep"] = new_endpoint()

    reset()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", cfg["port"]))
    # kernel receive timestamps: a datagram's arrival time is when the kernel received it, not when this single-threaded
    # loop got to it (it may be busy sealing and sending its own envelope for a few milliseconds)
    SO_TSNS = getattr(socket, "SO_TIMESTAMPNS", 35)  # Linux asm-generic value (x86-64 and arm64); not exported by Python
    sock.setsockopt(socket.SOL_SOCKET, SO_TSNS, 1)
    TS_SPACE = socket.CMSG_SPACE(16)

    def recv_stamped():
        data, anc, _, _ = sock.recvmsg(4096, TS_SPACE)
        now_local, now_real = clk.local_ns(), time.time_ns()
        for level, kind, raw in anc:
            if level == socket.SOL_SOCKET and kind == SO_TSNS and len(raw) >= 16:
                sec, nsec = struct.unpack("qq", raw[:16])
                return data, now_local - max(now_real - (sec * 1_000_000_000 + nsec), 0) * (1 + clk.ppm)
        st["rx_stamp_fallback"] += 1  # no kernel stamp: take the time now (never earlier than the truth)
        return data, now_local
    ctl = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    ctl.bind(("127.0.0.1", cfg["ctl_port"]))
    relay = ("127.0.0.1", cfg["relay_port"])

    def status():
        ep, sy = st["ep"], st["sync"]
        m = dict(sy.m)
        m["events"] = m["events"][-30:]
        return {"role": role, "state": ep.state if ep else "NO_ENDPOINT", "reason": ep.reason if ep else None,
                "epoch": ep.send.epoch if ep and ep.send else None, "drain": bool(ep and ep.drain),
                "rk_fails": ep.rk_fails if ep else None, "aligned": sy.aligned, "suspended": sy.suspended,
                "gen": sy.gen, "act_rev": sy.act_rev, "rev": st["rev"], "open": sy.data_open(st["rev"]),
                "sync": m, "tx": st["tx"], "rx": st["rx"], "dup": st["dup"], "ident_none": st["ident_none"],
                "ident_conflict": st["ident_conflict"], "app_withheld": st["app_withheld"], "rx_stamp_fallback": st["rx_stamp_fallback"], "sent": len(st["sent"]), "recv": len(st["recv"]),
                "recv_seqs": st["recv"][-5:], "admission": st["admission"], "sessions": st["sessions"],
                "terminations": st["terminations"][-10:], "start_refused": st["start_refused"][-5:],
                "link_id": link_id.hex(), "o6_bind": ep.o6_bind.hex() if ep and ep.o6_bind else None,
                "late_boundary_ms_max": st["late_boundary_ns_max"] / 1e6, "lifts": len(store.lifts),
                "protocol_version": PC.VERSION}

    def control(msg, addr):
        c = msg.get("cmd")
        out = {"ok": True}
        try:
            if c == "status":
                out = status()
            elif c == "start" and role == "A":
                if st["ep"] is None or st["ep"].state == "TERMINATED":
                    st["ep"], st["sync"] = None, new_sync()
                    if admit():
                        st["ep"] = new_endpoint()
                if st["ep"] is None:
                    st["start_refused"].append(st["admission"])
                    out = {"ok": False, "why": st["admission"]}
                elif st["ep"].state == "PRE":
                    st["ep"].start(ops)
                    st["sessions"] += 1
            elif c == "reset":
                reset()
            elif c == "rekey":
                out = {"ok": bool(st["ep"] and st["ep"].start_rekey())}
            elif c == "reload":
                out = {"ok": True, "applied": apply_records()}
            elif c == "step_clock":
                clk.off += float(msg["ns"])
            elif c == "set_asym":
                cfg["asym_ns"] = float(msg["ns"])
            elif c == "data":
                st["data_on"] = bool(msg["on"])
            elif c == "clear_data":
                st["sent"], st["recv"] = [], []
            elif c == "data_log":
                out = {"sent": st["sent"], "recv": st["recv"]}
            elif c == "stop":
                st["stop"] = True
        except Exception as e:  # noqa: BLE001 - report to the orchestrator, keep the node running
            out = {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
        ctl.sendto(json.dumps(out).encode(), addr)

    def on_datagram(d, arrival):
        st["rx"] += 1
        if len(d) != 512:
            return
        h = hashlib.sha256(d).digest()[:12]
        if h in st["seen"]:
            st["dup"] += 1  # an exact copy (relay duplication): dropped before the session
            return
        st["seen"][h] = arrival
        if len(st["seen"]) > 4096:
            for k in list(st["seen"])[:2048]:
                del st["seen"][k]
        sy = st["sync"]
        r = sy.peer_rev(arrival)
        if r is None:
            st["ident_none"] += 1
        elif r <= st["last_rev_in"]:
            st["ident_conflict"] += 1  # never relabelled
        app_ok, why = sy.admit_app(r, st["last_rev_in"])  # decided before the session can change the sync state
        if app_ok:
            st["last_rev_in"] = r
        st["last_arrival"] = arrival
        ep = st["ep"]
        if ep is None:
            return
        before = len(ep.delivered)
        ep.receive(*E.unpack(d))  # handshake carousel, rekey and TIMING always reach the session (recovery path)
        for _, data in ep.delivered[before:]:
            if not app_ok:
                st["app_withheld"][why] = st["app_withheld"].get(why, 0) + 1  # no application delivery
                continue
            if len(data) >= 5:
                st["recv"].append(struct.unpack(">I", data[1:5])[0])
        if ep.state == "TERMINATED" and (not st["terminations"] or st["terminations"][-1][1] != ep.reason):
            st["terminations"].append((st["rev"], ep.reason))

    def boundary(rev):
        st["rev"] = rev
        clk.slot = rev
        sy, ep = st["sync"], st["ep"]
        builders = sy.on_boundary(rev, clk.local_ns())
        if ep is not None and ep.state == "ADMITTED":
            for b in builders:
                ep.send_timing(lambda b=b: b(clk.local_ns()))
            if st["data_on"] and sy.data_open(rev) and rev % 2 == (0 if role == "A" else 1):
                st["seq"] += 1
                ep.send_app(1 if role == "A" else 2, struct.pack(">I", st["seq"]) + hashlib.sha256(
                    struct.pack(">I", st["seq"])).digest()[:8])
                st["sent"].append(st["seq"])
        out = ep.tick() if ep is not None else None
        if ep is not None and ep.state == "TERMINATED" and (not st["terminations"]
                                                            or st["terminations"][-1][1] != ep.reason):
            st["terminations"].append((rev, ep.reason))
        if out is None:
            for _ in range(32):
                stream.idle()
            return
        env = E.pack(*out)
        stream.load(env)
        parts = {}
        for _ in range(32):
            d, mv, em = stream.move(signer.sign(stream.revolution, stream.phase, stream.env_hash))
            if not d.allowed:
                return  # denied movement: the envelope is withdrawn (fail closed)
            if em is not None:
                parts[em[1]] = em[2]
        sock.sendto(E.join(parts), relay)
        st["tx"] += 1

    last = -1
    while not st["stop"]:
        r, t = st["sync"].next_boundary(clk.local_ns())
        if r <= last:
            r, t = last + 1, st["sync"].boundary(last + 1)
        while True:
            now = clk.local_ns()
            if now >= t:
                break
            rd, _, _ = select.select([sock, ctl], [], [], clk.real_wait(t - now))
            for s_ in rd:
                if s_ is sock:
                    on_datagram(*recv_stamped())
                else:
                    data, addr = s_.recvfrom(4096)
                    control(json.loads(data), addr)
            if st["stop"]:
                break
            tb = st["sync"].boundary(r)  # the schedule may have moved (reconciliation or alignment)
            if abs(tb - t) > 1.0:
                if abs(tb - t) < RG.REVOLUTION_NS / 2:
                    t = tb  # a correction of the same revolution's boundary
                else:  # renumbered (B adopts A's numbering at alignment): plan the next boundary afresh
                    r, t = st["sync"].next_boundary(clk.local_ns())
                    if r <= last:
                        r, t = last + 1, st["sync"].boundary(last + 1)
        if st["stop"]:
            break
        st["late_boundary_ns_max"] = max(st["late_boundary_ns_max"], clk.local_ns() - t)
        boundary(r)
        last = r


if __name__ == "__main__":
    main(sys.argv[1])
