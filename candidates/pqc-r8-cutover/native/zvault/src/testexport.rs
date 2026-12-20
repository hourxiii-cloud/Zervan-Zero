//! TEST BUILD ONLY (feature "test-export"). Never present in the production library; tools/vault_audit.py checks
//! that the production .so exports no zv_test_* or zv_kat_* symbol.
//!
//! zv_test_import / zv_test_export_masked let the memory-inspection test (T-FS-02) learn which bytes to look for
//! without ever holding them unmasked, and let conformance tests load published vectors into the vault.
//! zv_kat_* are the FIPS 203 / FIPS 204 ACVP entry points. Where the protocol has a code path, the KAT calls that
//! same function (kem_keypair_from_seed, kem_encaps_with_m, kem_decaps_with, dsa_sign_ctx, dsa_verify_ctx).
#![allow(deprecated)]
use super::*;
use ml_dsa::ExpandedSigningKey;
use ml_kem::ExpandedKeyEncoding;

unsafe fn sl<'a>(p: *const u8, n: usize) -> &'a [u8] {
    if n == 0 || p.is_null() { &[] } else { unsafe { core::slice::from_raw_parts(p, n) } }
}
unsafe fn slm<'a>(p: *mut u8, n: usize) -> &'a mut [u8] {
    if n == 0 || p.is_null() { &mut [] } else { unsafe { core::slice::from_raw_parts_mut(p, n) } }
}

#[no_mangle]
pub extern "C" fn zv_test_import(kind: u64, data: *const u8, len: usize, oh: *mut u64) -> i32 {
    call(OP_T_IMPORT, kind, &[], &[(data, len)], &[], oh)
}

#[no_mangle]
pub extern "C" fn zv_test_export_masked(h: u64, mask: *const u8, len: usize, out: *mut u8, out_len: usize) -> i32 {
    call(OP_T_EXPORT_MASKED, 0, &[h], &[(mask, len)], &[(out, out_len)], ptr::null_mut())
}

fn expanded_dk(dk: &[u8]) -> Result<DecapsulationKey<MlKem768>, i32> {
    if dk.len() != 2400 {
        return Err(E_LEN);
    }
    let mut e = ml_kem::ExpandedDecapsulationKey::<MlKem768>::default();
    e.copy_from_slice(dk);
    DecapsulationKey::<MlKem768>::from_expanded_bytes(&e).map_err(|_| E_CRYPTO)
}

fn expanded_sk(sk: &[u8]) -> Result<ExpandedSigningKey<MlDsa65>, i32> {
    if sk.len() != 4032 {
        return Err(E_LEN);
    }
    let mut e = ml_dsa::ExpandedSigningKeyBytes::<MlDsa65>::default();
    e.copy_from_slice(sk);
    Ok(ExpandedSigningKey::<MlDsa65>::from_expanded(&e))
}

fn rc(r: Result<(), i32>) -> i32 {
    match r { Ok(()) => OK, Err(e) => e }
}

/// ML-KEM.KeyGen_internal(d, z): ek and expanded dk, via the protocol's seed path.
#[no_mangle]
pub unsafe extern "C" fn zv_kat_kem_keygen(d: *const u8, z: *const u8, ek: *mut u8, dk: *mut u8) -> i32 {
    let mut seed = [0u8; 64];
    seed[..32].copy_from_slice(unsafe { sl(d, 32) });
    seed[32..].copy_from_slice(unsafe { sl(z, 32) });
    let k = kem_keypair_from_seed(&seed);
    unsafe { slm(ek, EK_LEN) }.copy_from_slice(&k.encapsulation_key().to_bytes());
    unsafe { slm(dk, 2400) }.copy_from_slice(&k.to_expanded_bytes());
    OK
}

#[no_mangle]
pub unsafe extern "C" fn zv_kat_kem_encaps(ek: *const u8, ek_len: usize, m: *const u8, ct: *mut u8, k: *mut u8) -> i32 {
    let mut mm = [0u8; 32];
    mm.copy_from_slice(unsafe { sl(m, 32) });
    let mut kk = [0u8; 32];
    let r = kem_encaps_with_m(unsafe { sl(ek, ek_len) }, &mm, unsafe { slm(ct, CT_LEN) }, &mut kk);
    unsafe { slm(k, 32) }.copy_from_slice(&kk);
    rc(r)
}

#[no_mangle]
pub unsafe extern "C" fn zv_kat_kem_decaps(dk: *const u8, dk_len: usize, ct: *const u8, ct_len: usize, k: *mut u8) -> i32 {
    let r = expanded_dk(unsafe { sl(dk, dk_len) }).and_then(|d| {
        let mut kk = [0u8; 32];
        let r = kem_decaps_with(&d, unsafe { sl(ct, ct_len) }, &mut kk);
        unsafe { slm(k, 32) }.copy_from_slice(&kk);
        r
    });
    rc(r)
}

/// FIPS 203 7.3 decapsulation-key check (hash check performed by the crate's expanded-key decoder).
#[no_mangle]
pub unsafe extern "C" fn zv_kat_kem_dk_check(dk: *const u8, dk_len: usize) -> i32 {
    rc(expanded_dk(unsafe { sl(dk, dk_len) }).map(|_| ()))
}

/// FIPS 203 7.2 encapsulation-key check: the same constructor the protocol's encapsulation uses.
#[no_mangle]
pub unsafe extern "C" fn zv_kat_kem_ek_check(ek: *const u8, ek_len: usize) -> i32 {
    let e = unsafe { sl(ek, ek_len) };
    if e.len() != EK_LEN {
        return E_LEN;
    }
    let mut key = ml_kem::Key::<EncapsulationKey<MlKem768>>::default();
    key.copy_from_slice(e);
    rc(EncapsulationKey::<MlKem768>::new(&key).map(|_| ()).map_err(|_| E_CRYPTO))
}

/// ML-DSA.KeyGen_internal(xi): pk and expanded sk, via the protocol's seed path.
#[no_mangle]
pub unsafe extern "C" fn zv_kat_dsa_keygen(seed: *const u8, pk: *mut u8, sk: *mut u8) -> i32 {
    let mut s = ml_dsa::B32::default();
    s.copy_from_slice(unsafe { sl(seed, 32) });
    let k = SigningKey::<MlDsa65>::from_seed(&s);
    unsafe { slm(pk, PK_LEN) }.copy_from_slice(&k.expanded_key().verifying_key().encode());
    unsafe { slm(sk, 4032) }.copy_from_slice(&k.expanded_key().to_expanded());
    OK
}

/// External/pure ML-DSA.Sign with given rnd: the protocol's signing function (dsa_sign_ctx).
#[no_mangle]
pub unsafe extern "C" fn zv_kat_dsa_sign_ctx(sk: *const u8, sk_len: usize, msg: *const u8, msg_len: usize, ctx: *const u8, ctx_len: usize, rnd: *const u8, sig: *mut u8) -> i32 {
    let mut r = [0u8; 32];
    r.copy_from_slice(unsafe { sl(rnd, 32) });
    rc(expanded_sk(unsafe { sl(sk, sk_len) })
        .and_then(|k| dsa_sign_ctx(&k, unsafe { sl(msg, msg_len) }, unsafe { sl(ctx, ctx_len) }, &r))
        .map(|s| unsafe { slm(sig, SIG_LEN) }.copy_from_slice(&s.encode())))
}

/// ML-DSA.Sign_internal(sk, M', rnd) (Alg. 7) for internal-interface and pre-hash vectors (M' built by the caller).
#[no_mangle]
pub unsafe extern "C" fn zv_kat_dsa_sign_internal(sk: *const u8, sk_len: usize, mp: *const u8, mp_len: usize, rnd: *const u8, sig: *mut u8) -> i32 {
    let mut r = ml_dsa::B32::default();
    r.copy_from_slice(unsafe { sl(rnd, 32) });
    rc(expanded_sk(unsafe { sl(sk, sk_len) })
        .map(|k| unsafe { slm(sig, SIG_LEN) }.copy_from_slice(&k.sign_internal(&[unsafe { sl(mp, mp_len) }], &r).encode())))
}

struct FixedRnd([u8; 32], bool);
impl rand_core::TryRng for FixedRnd {
    type Error = core::convert::Infallible;
    fn try_next_u32(&mut self) -> Result<u32, Self::Error> { unreachable!() }
    fn try_next_u64(&mut self) -> Result<u64, Self::Error> { unreachable!() }
    fn try_fill_bytes(&mut self, dst: &mut [u8]) -> Result<(), Self::Error> {
        assert!(!self.1 && dst.len() == 32, "rnd requested more than once");
        dst.copy_from_slice(&self.0);
        self.1 = true;
        Ok(())
    }
}
impl rand_core::TryCryptoRng for FixedRnd {}

/// ML-DSA.Sign with external mu (FIPS 204 6.2) and given rnd.
#[no_mangle]
pub unsafe extern "C" fn zv_kat_dsa_sign_mu(sk: *const u8, sk_len: usize, mu: *const u8, rnd: *const u8, sig: *mut u8) -> i32 {
    let mut m = ml_kem::array::Array::<u8, ml_kem::array::sizes::U64>::default();
    m.copy_from_slice(unsafe { sl(mu, 64) });
    let mut fr = FixedRnd([0; 32], false);
    fr.0.copy_from_slice(unsafe { sl(rnd, 32) });
    rc(expanded_sk(unsafe { sl(sk, sk_len) }).and_then(|k| {
        let s = k.sign_mu_randomized(&m, &mut fr).map_err(|_| E_CRYPTO)?;
        unsafe { slm(sig, SIG_LEN) }.copy_from_slice(&s.encode());
        Ok(())
    }))
}

fn vk_sig(pk: &[u8], sig: &[u8]) -> Option<(VerifyingKey<MlDsa65>, Signature<MlDsa65>)> {
    if pk.len() != PK_LEN || sig.len() != SIG_LEN {
        return None;
    }
    let mut e = EncodedVerifyingKey::<MlDsa65>::default();
    e.copy_from_slice(pk);
    let mut es = ml_dsa::EncodedSignature::<MlDsa65>::default();
    es.copy_from_slice(sig);
    Some((VerifyingKey::<MlDsa65>::decode(&e), Signature::<MlDsa65>::decode(&es)?))
}

/// External/pure verification: the protocol's verify function (dsa_verify_ctx). 0 = valid.
#[no_mangle]
pub unsafe extern "C" fn zv_kat_dsa_verify_ctx(pk: *const u8, pk_len: usize, sig: *const u8, sig_len: usize, msg: *const u8, msg_len: usize, ctx: *const u8, ctx_len: usize) -> i32 {
    if dsa_verify_ctx(unsafe { sl(pk, pk_len) }, unsafe { sl(sig, sig_len) }, unsafe { sl(msg, msg_len) }, unsafe { sl(ctx, ctx_len) }) { OK } else { E_CRYPTO }
}

#[no_mangle]
pub unsafe extern "C" fn zv_kat_dsa_verify_internal(pk: *const u8, pk_len: usize, sig: *const u8, sig_len: usize, mp: *const u8, mp_len: usize) -> i32 {
    match vk_sig(unsafe { sl(pk, pk_len) }, unsafe { sl(sig, sig_len) }) {
        Some((vk, s)) if vk.verify_internal(unsafe { sl(mp, mp_len) }, &s) => OK,
        _ => E_CRYPTO,
    }
}

#[no_mangle]
pub unsafe extern "C" fn zv_kat_dsa_verify_mu(pk: *const u8, pk_len: usize, sig: *const u8, sig_len: usize, mu: *const u8) -> i32 {
    let mut m = ml_kem::array::Array::<u8, ml_kem::array::sizes::U64>::default();
    m.copy_from_slice(unsafe { sl(mu, 64) });
    match vk_sig(unsafe { sl(pk, pk_len) }, unsafe { sl(sig, sig_len) }) {
        Some((vk, s)) if vk.verify_mu(&m, &s) => OK,
        _ => E_CRYPTO,
    }
}
