#!/usr/bin/env python3
"""Human Gate cutover, rollback and abort tool (spec R3-1 TB1-TB2, R3-2 §D3, V4), anchored in GitHub immutable releases.

Human Gate rulings (2026-12-20): the cutover and any rollback are signed with a SEPARATE ML-DSA-65 key used only for
G5 (not the master gate key), made the same way as the master gate key (Codespace session) and sealed as two
passphrase copies; the transition state is anchored in GitHub immutable releases. Run from the repository root.
Commands that make or use the key need ZPQC_VAULT_LIB set to the cutover build's PRODUCTION vault; the checks use only
layer1/envelope/envelope_policy.py (hashlib + cryptography), never the cutover build's own code.

  keygen --out DIR                     new G5 key; two sealed copies (.zgk + printable .txt) and TBR.json
  make-ar --tbr TBR.json --rollback-sha256 HEX --out AR.json      Anchor Record; prints its SHA-256 (paper, RT3)
  make-cr | make-rr | make-abort --ar AR.json --not-before UTC --not-after UTC --out FILE
                                       Cutover / Rollback / Abort Record
  make-evidence --freeze-tag TAG --out EVIDENCE.json             binds the policy module, wired tools and anchor
                                       checker (as in this checkout) to the cutover build
  sign --kind cutover|rollback|abort|evidence --key COPY --tbr TBR.json --in FILE --out FILE.sig
  stage-activation --offline-ar-sha256 HEX --ar --tbr --cr --cr-sig --evidence --evidence-sig
                                       checks RT5, V0-V2, the evidence and the window NOW; copies the six files into
                                       cutover/; prints the release commands. Policy unchanged.
  finish-activation --release cutover-anchor-N
                                       reads the published release from GitHub; writes the PQC-R8 policy with the
                                       release's publish time; runs the offline check and the anchor check; any failure
                                       restores the previous policy
  stage-rollback --rr RR.json --rr-sig RR.sig        same for a rollback (two files)
  finish-rollback --release rollback-N
  stage-abort --release cutover-anchor-N --offline-ar-sha256 HEX --abort ABORT.json --abort-sig ABORT.sig
                                       for an anchor release that was published but whose activation never finished
                                       (Seat B F-05): fills cutover/ from the published release (or checks it
                                       against it), checks RT5, V1-V3 of the Abort Record NOW; policy unchanged
  finish-abort --release abort-N       writes the aborted (P-256) policy with both releases' publish times; both
                                       checks; any failure restores the previous policy
Never paste a passphrase or a sealed copy into a chat. The passphrase is read with a hidden prompt.
"""
import argparse
import base64
import calendar
import getpass
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PKG = os.path.join(REPO, "candidates", "pqc-r8-cutover")
CUT = os.path.join(REPO, "cutover")
BEGIN, END = "-----BEGIN ZERVAN G5 SIGNING KEY SEALED-----", "-----END ZERVAN G5 SIGNING KEY SEALED-----"
CTX = {"cutover": "ZERVAN-PQC-R3 G5 cutover", "rollback": "ZERVAN-PQC-R3 G5 rollback",
       "abort": "ZERVAN-PQC-R3 G5 abort", "evidence": "ZERVAN-PQC-R3 G5 evidence"}
ABORT_STATE = os.path.join(CUT, ".abort_state.json")


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


E = load(os.path.join(REPO, "layer1", "envelope", "envelope_policy.py"), "zervan_envelope_policy")
S = load(os.path.join(REPO, "kit", "cutover", "verify_envelope_state.py"), "zervan_envelope_state")


def vault():
    """The cutover build's crypto and G5 modules, for key work only (after V0 has authenticated the package)."""
    E._package_ok(PKG)
    sys.path.insert(0, PKG)
    from zpqc import crypto, g5  # noqa: E402
    from zpqc import vault as V  # noqa: E402
    if hasattr(V.lib(), "zv_test_import"):
        sys.exit("refusing: use the cutover build's PRODUCTION vault (not the test-export build)")
    return crypto, g5, V


def sha(b):
    return hashlib.sha256(b).hexdigest()


def utc(s):
    return calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ"))


def passphrase(confirm):
    p = getpass.getpass("G5 key passphrase (about 6 random words; NOT the master gate key's): ").encode()
    if confirm and getpass.getpass("Again: ").encode() != p:
        sys.exit("passphrases differ; nothing written")
    if len(p) < 12:
        sys.exit("passphrase too short (minimum 12 characters; about 6 random words recommended)")
    return p


def armor(blob, created, kid):
    b64 = base64.b64encode(blob).decode()
    return "\n".join([BEGIN, f"Copy: {blob[62]} of {blob[63]}   Created: {created}   G5 key id: {kid[:8]}...{kid[-8:]}", ""]
                     + [b64[i:i + 64] for i in range(0, len(b64), 64)] + [END, ""])


def read_copy(path, V):
    data = open(path, "rb").read()
    if data.startswith(b"-----BEGIN"):
        text = data.decode("ascii")
        if BEGIN not in text:
            sys.exit("this is not a G5 signing-key copy (the master gate key is never used here)")
        body = text.split(BEGIN, 1)[1].split(END, 1)[0].strip().splitlines()
        data = base64.b64decode("".join(x.strip() for x in body if x.strip() and ":" not in x), validate=True)
    if len(data) != V.ZGK1_LEN or data[:4] != b"ZGK1":
        sys.exit("not a sealed copy")
    return data


def policy_path():
    return os.path.join(REPO, E.POLICY_NAME)


def fetch_release(tag):
    slug = os.environ.get("GITHUB_REPOSITORY") or "hourxiii-cloud/Zervan-Zero"
    if not os.environ.get("GITHUB_TOKEN"):
        try:
            os.environ["GITHUB_TOKEN"] = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True,
                                                        check=True).stdout.strip()
        except Exception:
            pass
    rels = S.github_releases(slug)
    return rels, next((r for r in rels if r["tag_name"] == tag), None)


def finish(kind, tag):
    """Write the new policy from the published release, then run both checks; restore on any failure."""
    rels, rel = fetch_release(tag)
    if rel is None or rel.get("draft") is not False or not rel.get("published_at"):
        sys.exit(f"release {tag} is not published; nothing written")
    when = S.epoch(rel["published_at"])
    path = policy_path()
    old = open(path, "rb").read()
    cur = json.loads(old)
    if kind == "activate":
        if old != E.BASELINE:
            sys.exit("the current policy is not the P-256 baseline; nothing written")
        c = {k: "cutover/" + n for n, k in S.ANCHOR_ASSETS.items()}
        c.update(offline_ar_sha256=open(os.path.join(CUT, ".offline_ar_sha256")).read().strip(),
                 anchor_release=tag, activated_utc=when)
        new = {"active": "PQC-R8", "disabled": E.DISABLED, "policy": "ZERVAN-ENVELOPE-POLICY-v1",
               "package": E.PACKAGE, "cutover": c}
    elif kind == "abort":
        if old != E.BASELINE or not os.path.isfile(ABORT_STATE):
            sys.exit("not a staged abort (run stage-abort first); nothing written")
        st0 = json.loads(open(ABORT_STATE).read())
        ab = {k: "cutover/" + n for n, k in S.ABORT_ASSETS.items()}
        ab.update(anchor_record="cutover/AR.json", trust_bootstrap_record="cutover/TBR.json", abort_release=tag,
                  aborted_utc=when, **st0)
        new = {"active": "P-256", "disabled": [], "policy": "ZERVAN-ENVELOPE-POLICY-v1", "package": E.PACKAGE,
               "abort": ab}
    else:
        if cur.get("active") != "PQC-R8":
            sys.exit("the current policy is not PQC-R8; nothing to roll back")
        rb = {k: "cutover/" + n for n, k in S.ROLLBACK_ASSETS.items()}
        rb.update(rollback_release=tag, rolled_back_utc=when)
        new = dict(cur, active="P-256", disabled=[], rollback=rb)
    open(path, "wb").write(E.canonical(new))
    try:
        st = E.load(REPO)
        checks = S.check(REPO, rels, S.github_download)
        for c_, ok in checks:
            print(f"{'PASS' if ok else 'FAIL'}  {c_}")
        if not all(ok for _, ok in checks):
            raise SystemExit("anchor check failed")
    except BaseException:
        open(path, "wb").write(old)
        print("restored the previous policy; nothing changed")
        raise
    for leftover in (os.path.join(CUT, ".offline_ar_sha256"), ABORT_STATE) if kind in ("activate", "abort") else ():
        if os.path.lexists(leftover):
            os.remove(leftover)
    print(f"DONE: envelope state {st['state']} ({st['active']}). Commit ENVELOPE_POLICY.json and cutover/ on a branch.")
    return 0


def main(argv):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("keygen").add_argument("--out", required=True)
    m = sub.add_parser("make-ar")
    for x in ("--tbr", "--rollback-sha256", "--out"):
        m.add_argument(x, required=True)
    for name in ("make-cr", "make-rr", "make-abort"):
        c = sub.add_parser(name)
        for x in ("--ar", "--not-before", "--not-after", "--out"):
            c.add_argument(x, required=True)
    ev = sub.add_parser("make-evidence")
    for x in ("--freeze-tag", "--out"):
        ev.add_argument(x, required=True)
    s = sub.add_parser("sign")
    s.add_argument("--kind", choices=sorted(CTX), required=True)
    for x in ("--key", "--tbr", "--in", "--out"):
        s.add_argument(x, required=True)
    sa = sub.add_parser("stage-activation")
    for x in ("--offline-ar-sha256", "--ar", "--tbr", "--cr", "--cr-sig", "--evidence", "--evidence-sig"):
        sa.add_argument(x, required=True)
    sr = sub.add_parser("stage-rollback")
    for x in ("--rr", "--rr-sig"):
        sr.add_argument(x, required=True)
    sab = sub.add_parser("stage-abort")
    for x in ("--release", "--offline-ar-sha256", "--abort", "--abort-sig"):
        sab.add_argument(x, required=True)
    for name in ("finish-activation", "finish-rollback", "finish-abort"):
        sub.add_parser(name).add_argument("--release", required=True)
    a = ap.parse_args(argv)

    if a.cmd == "keygen":
        crypto, g5, V = vault()
        if os.path.lexists(a.out):
            sys.exit("output folder already exists; give a new one")
        os.mkdir(a.out, 0o700)
        p = passphrase(True)
        sk, pk = crypto.dsa_generate()
        created = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        kid = crypto.kid_of(pk).hex()
        try:
            for i in (1, 2):
                blob = crypto.zgk1_seal(sk, p, i, 2, "prod")
                chk, pk2 = crypto.zgk1_open(blob, p)  # every copy is proven to unseal before it is written
                chk.zeroize()
                if pk2 != pk:
                    sys.exit(f"copy {i} failed its unseal check; nothing trusted")
                base = os.path.join(a.out, f"zervan_g5_copy{i}")
                open(base + ".zgk", "wb").write(blob)
                open(base + ".txt", "w").write(armor(blob, created, kid))
        finally:
            sk.zeroize()
        tbr = g5.make_tbr(pk, created)
        open(os.path.join(a.out, "TBR.json"), "wb").write(tbr)
        print(f"G5 key id: {kid}\nTBR.json SHA-256: {sha(tbr)}")
        print(f"Wrote copy 1 of 2 and 2 of 2 and TBR.json to {a.out}. Store the copies in two different places.")
        return 0

    if a.cmd == "make-ar":
        crypto, g5, V = vault()
        tbr = open(a.tbr, "rb").read()
        if len(a.rollback_sha256) != 64:
            sys.exit("--rollback-sha256 must be 64 hex characters")
        pkg = open(os.path.join(PKG, "SHA256SUMS.txt"), "rb").read()
        ver = open(os.path.join(PKG, "zpqc", "g5.py"), "rb").read()
        ar = g5.make_ar(tbr, bytes.fromhex(json.loads(tbr)["kid"]), pkg, ver, a.rollback_sha256.lower(),
                        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        open(a.out, "wb").write(ar)
        print(f"AR.json SHA-256 (write this on paper, RT3): {sha(ar)}")
        return 0

    if a.cmd in ("make-cr", "make-rr", "make-abort"):
        crypto, g5, V = vault()
        ar = open(a.ar, "rb").read()
        r = json.loads(ar)
        nb, na = utc(a.not_before), utc(a.not_after)
        if not nb < na:
            sys.exit("not-before must be earlier than not-after")
        action = {"make-cr": "activate", "make-rr": "rollback", "make-abort": "abort"}[a.cmd]
        rec = g5.make_record(action, ar, r["pqc_package_sha256"], r["rollback_package_sha256"], nb, na)
        open(a.out, "wb").write(rec)
        print(f"{os.path.basename(a.out)} SHA-256: {sha(rec)}  window {a.not_before} .. {a.not_after}")
        return 0

    if a.cmd == "make-evidence":
        files = {rel: sha(open(os.path.join(REPO, rel), "rb").read()) for rel in E.BOUND_FILES}
        ev = E.jcs({"purpose": "ZERVAN-PQC cutover evidence", "freeze_tag": a.freeze_tag,
                    "pqc_package_sha256": sha(open(os.path.join(PKG, "SHA256SUMS.txt"), "rb").read()),
                    "files": files, "created_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        open(a.out, "wb").write(ev)
        print(f"EVIDENCE.json SHA-256: {sha(ev)}")
        return 0

    if a.cmd == "sign":
        crypto, g5, V = vault()
        data = open(getattr(a, "in"), "rb").read()
        want = {"cutover": "activate", "rollback": "rollback", "abort": "abort"}.get(a.kind)
        if want and json.loads(data).get("action") != want:
            sys.exit(f"this record's action is not {want!r}; nothing signed")
        if a.kind == "evidence" and json.loads(data).get("purpose") != "ZERVAN-PQC cutover evidence":
            sys.exit("this is not an evidence record; nothing signed")
        t = json.loads(open(a.tbr, "rb").read())
        sk, pk = crypto.zgk1_open(read_copy(a.key, V), passphrase(False))
        try:
            if crypto.kid_of(pk).hex() != t["kid"]:
                sys.exit("this sealed copy is not the key named in the TBR; nothing signed")
            sig = crypto.dsa_sign(sk, data, CTX[a.kind])
        finally:
            sk.zeroize()
        open(a.out, "wb").write(sig)
        print(f"{os.path.basename(a.out)} written ({len(sig)} bytes), SHA-256 {sha(sig)}")
        return 0

    if a.cmd == "stage-activation":
        if open(policy_path(), "rb").read() != E.BASELINE or os.path.lexists(CUT):
            sys.exit("not in the baseline state, or cutover/ already exists; nothing written")
        src = {"anchor_record": a.ar, "trust_bootstrap_record": a.tbr, "cutover_record": a.cr,
               "cutover_signature": a.cr_sig, "evidence": a.evidence, "evidence_signature": a.evidence_sig}
        os.mkdir(CUT)
        names = {k: n for n, k in S.ANCHOR_ASSETS.items()}
        try:
            for k, p in src.items():
                open(os.path.join(CUT, names[k]), "wb").write(open(p, "rb").read())
            c = {k: "cutover/" + names[k] for k in src}
            c["offline_ar_sha256"] = a.offline_ar_sha256.lower()
            pk, ar = E._verify(REPO, c, "cutover_record", "cutover_signature", int(time.time()), "activate")
            E._evidence(REPO, c, pk, ar)
            open(os.path.join(CUT, ".offline_ar_sha256"), "w").write(c["offline_ar_sha256"] + "\n")
        except BaseException:
            for n in os.listdir(CUT):
                os.remove(os.path.join(CUT, n))
            os.rmdir(CUT)
            raise
        print("STAGED: RT5, V0-V2, evidence and the window pass now. Publish the anchor release next:")
        print("  gh release create cutover-anchor-1 --draft --title 'Zervan cutover anchor 1' --notes 'G5 cutover anchor' "
              + " ".join("cutover/" + n for n in S.ANCHOR_ASSETS) + "\n  gh release edit cutover-anchor-1 --draft=false")
        return 0

    if a.cmd == "stage-rollback":
        cur = json.loads(open(policy_path(), "rb").read())
        if cur.get("active") != "PQC-R8":
            sys.exit("the current policy is not PQC-R8; nothing to roll back")
        E.load(REPO)
        for n in S.ROLLBACK_ASSETS:
            if os.path.lexists(os.path.join(CUT, n)):
                sys.exit(f"cutover/{n} already exists; nothing written")
        written = []
        try:
            for n, p in (("RR.json", a.rr), ("RR.sig", a.rr_sig)):
                open(os.path.join(CUT, n), "wb").write(open(p, "rb").read())
                written.append(n)
            rb = {"rollback_record": "cutover/RR.json", "rollback_signature": "cutover/RR.sig"}
            E._verify(REPO, dict(cur["cutover"], **rb), "rollback_record", "rollback_signature", int(time.time()),
                      "rollback")
        except BaseException:
            for n in written:
                os.remove(os.path.join(CUT, n))
            raise
        print("STAGED: the rollback record verifies now. Publish the rollback release next:")
        print("  gh release create rollback-1 --draft --title 'Zervan rollback 1' --notes 'G5 rollback' cutover/RR.json "
              "cutover/RR.sig\n  gh release edit rollback-1 --draft=false")
        return 0

    if a.cmd == "stage-abort":
        if open(policy_path(), "rb").read() != E.BASELINE:
            sys.exit("the policy is not the P-256 baseline (a finished activation is undone by a rollback); "
                     "nothing written")
        if not a.release.startswith("cutover-anchor-"):
            sys.exit("--release must name the published cutover-anchor-* release")
        done = E._activation_committed(REPO)
        if done:
            sys.exit(f"an activation was committed ({done[:12]}); undo it with a signed rollback, not an abort; "
                     f"nothing written")
        rels, rel = fetch_release(a.release)
        if rel is None or rel.get("draft") is not False or not rel.get("published_at"):
            sys.exit(f"release {a.release} is not published; nothing to abort (delete cutover/ instead)")
        assets = {x["name"]: x for x in rel.get("assets", [])}
        if set(assets) != set(S.ANCHOR_ASSETS):
            sys.exit(f"release {a.release} does not have exactly the six anchor assets; nothing written")
        for n in S.ABORT_ASSETS:
            if os.path.lexists(os.path.join(CUT, n)):
                sys.exit(f"cutover/{n} already exists; nothing written")
        made_dir = not os.path.isdir(CUT)
        if made_dir:
            os.mkdir(CUT)
        written = []
        try:
            for n in S.ANCHOR_ASSETS:
                b = S.github_download(assets[n])
                if assets[n].get("digest") != "sha256:" + sha(b):
                    sys.exit(f"downloaded {n} does not match its GitHub digest; nothing trusted")
                dst = os.path.join(CUT, n)
                if os.path.lexists(dst):
                    if open(dst, "rb").read() != b:
                        sys.exit(f"cutover/{n} differs from the published release; nothing written")
                else:
                    open(dst, "wb").write(b)
                    written.append(n)
            for n, p in (("ABORT.json", a.abort), ("ABORT.sig", a.abort_sig)):
                open(os.path.join(CUT, n), "wb").write(open(p, "rb").read())
                written.append(n)
            ab = {"anchor_record": "cutover/AR.json", "trust_bootstrap_record": "cutover/TBR.json",
                  "abort_record": "cutover/ABORT.json", "abort_signature": "cutover/ABORT.sig",
                  "offline_ar_sha256": a.offline_ar_sha256.lower()}
            E._verify(REPO, ab, "abort_record", "abort_signature", int(time.time()), "abort", v0=False)
            open(ABORT_STATE, "w").write(json.dumps({"offline_ar_sha256": ab["offline_ar_sha256"],
                                                     "anchor_release": a.release,
                                                     "anchor_published_utc": S.epoch(rel["published_at"])}))
        except BaseException:
            for n in written:
                os.remove(os.path.join(CUT, n))
            if made_dir and not os.listdir(CUT):
                os.rmdir(CUT)
            raise
        print("STAGED: RT5 and the Abort Record (V1-V3) pass now. Publish the abort release next:")
        print("  gh release create abort-1 --draft --title 'Zervan abort 1' --notes 'G5 abort' cutover/ABORT.json "
              "cutover/ABORT.sig\n  gh release edit abort-1 --draft=false")
        return 0

    return finish({"finish-activation": "activate", "finish-rollback": "rollback", "finish-abort": "abort"}[a.cmd],
                  a.release)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
