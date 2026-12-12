//! ZGK1: the sealed form of the gate root key K3 (O-6 P2, Human Gate ruling H-1: two passphrase-sealed copies held by
//! the Human Gate). Format (161 bytes, all integers big-endian):
//!
//!   0   "ZGK1"            magic
//!   4   u8  version = 1
//!   5   u8  kdf = 1       Argon2id, version 0x13 (RFC 9106)
//!   6   u32 m_cost (KiB)  >= 262144 (256 MiB)
//!   10  u32 t_cost        >= 3
//!   14  u32 p_cost        >= 4
//!   18  32  salt          random per copy
//!   50  12  nonce         random per copy
//!   62  u8  copy index    1..=copy total
//!   63  u8  copy total    1..=9
//!   64  u8  environment   1 = prod, 2 = test
//!   65  48  fingerprint   SHA-384 of the gate public key (ML-DSA-65, 1952 bytes)
//!   113 48  sealed seed   AES-256-GCM(seed[32]) || tag[16]; AAD = bytes 0..113 (the whole header)
//!
//! Argon2id runs here, on the caller thread (it needs heap memory; the vault thread performs no heap allocation). The
//! derived 32-byte wrap key is zeroized as soon as it has been handed to the vault, which does the AES-256-GCM step on
//! the seed inside its own locked memory. Unsealing puts the seed straight into the arena, rebuilds the public key and
//! refuses (E_CRYPTO, handle freed) unless SHA-384(public key) equals the header fingerprint. Crates: argon2, aes-gcm
//! (in the vault), sha2 -- all RustCrypto, pinned in Cargo.lock.
use argon2::{Algorithm, Argon2, Params, Version};
use sha2::{Digest, Sha384};
use zeroize::Zeroize;

use crate::{call, E_ARG, E_CRYPTO, E_LEN, E_RNG, OK, OP_DSA_PK, OP_ZGK_UNWRAP, OP_ZGK_WRAP, PK_LEN};

pub const ZGK1_LEN: usize = 161;
const HDR: usize = 113;
pub const M_COST: u32 = 262_144;
pub const T_COST: u32 = 3;
pub const P_COST: u32 = 4;
const M_MAX: u32 = 4_194_304; // 4 GiB: refuse absurd costs (a planted file must not exhaust the machine)
const T_MAX: u32 = 16;
const P_MAX: u32 = 16;
const PASS_MIN: usize = 12;
const PASS_MAX: usize = 1024;

fn be32(b: &[u8]) -> u32 {
    u32::from_be_bytes([b[0], b[1], b[2], b[3]])
}

fn wrap_key(pass: &[u8], salt: &[u8], m: u32, t: u32, p: u32, out: &mut [u8; 32]) -> Result<(), i32> {
    let params = Params::new(m, t, p, Some(32)).map_err(|_| E_ARG)?;
    Argon2::new(Algorithm::Argon2id, Version::V0x13, params)
        .hash_password_into(pass, salt, out)
        .map_err(|_| E_ARG)
}

unsafe fn sl<'a>(p: *const u8, n: usize) -> &'a [u8] {
    if n == 0 || p.is_null() {
        &[]
    } else {
        unsafe { core::slice::from_raw_parts(p, n) }
    }
}

/// Seal the K_DSASEED behind `sk` into `out` (161 bytes). `env` 1 = prod, 2 = test.
#[no_mangle]
pub unsafe extern "C" fn zv_zgk1_seal(sk: u64, pass: *const u8, pass_len: usize, copy_index: u8, copy_total: u8, env: u8, out: *mut u8, out_len: usize) -> i32 {
    if out.is_null() || out_len != ZGK1_LEN {
        return E_LEN;
    }
    if !(PASS_MIN..=PASS_MAX).contains(&pass_len) || copy_total == 0 || copy_total > 9 || copy_index == 0
        || copy_index > copy_total || !(env == 1 || env == 2)
    {
        return E_ARG;
    }
    let pass = unsafe { sl(pass, pass_len) };
    let mut pk = [0u8; PK_LEN];
    let rc = call(OP_DSA_PK, 0, &[sk], &[], &[(pk.as_mut_ptr(), PK_LEN)], core::ptr::null_mut());
    if rc != OK {
        return rc;
    }
    let mut h = [0u8; ZGK1_LEN];
    h[0..4].copy_from_slice(b"ZGK1");
    h[4] = 1;
    h[5] = 1;
    h[6..10].copy_from_slice(&M_COST.to_be_bytes());
    h[10..14].copy_from_slice(&T_COST.to_be_bytes());
    h[14..18].copy_from_slice(&P_COST.to_be_bytes());
    if getrandom::fill(&mut h[18..62]).is_err() {
        return E_RNG;
    }
    h[62] = copy_index;
    h[63] = copy_total;
    h[64] = env;
    h[65..113].copy_from_slice(&Sha384::digest(pk));
    let mut wk = [0u8; 32];
    if let Err(e) = wrap_key(pass, &h[18..50], M_COST, T_COST, P_COST, &mut wk) {
        return e;
    }
    let (hdr, ct) = h.split_at_mut(HDR);
    let rc = call(
        OP_ZGK_WRAP,
        0,
        &[sk],
        &[(wk.as_ptr(), 32), (hdr.as_ptr(), HDR), (hdr[50..62].as_ptr(), 12)],
        &[(ct.as_mut_ptr(), 48)],
        core::ptr::null_mut(),
    );
    wk.zeroize();
    if rc == OK {
        unsafe { core::slice::from_raw_parts_mut(out, ZGK1_LEN) }.copy_from_slice(&h);
    }
    rc
}

/// Unseal a ZGK1 blob: the seed goes into the vault (`*oh`), the public key into `pk` (1952 bytes).
#[no_mangle]
pub unsafe extern "C" fn zv_zgk1_open(blob: *const u8, blob_len: usize, pass: *const u8, pass_len: usize, oh: *mut u64, pk: *mut u8, pk_len: usize) -> i32 {
    if oh.is_null() || pk.is_null() || pk_len != PK_LEN {
        return E_LEN;
    }
    unsafe { *oh = 0 };
    if blob_len != ZGK1_LEN {
        return E_LEN;
    }
    if !(PASS_MIN..=PASS_MAX).contains(&pass_len) {
        return E_ARG;
    }
    let b = unsafe { sl(blob, blob_len) };
    let pass = unsafe { sl(pass, pass_len) };
    if &b[0..4] != b"ZGK1" || b[4] != 1 || b[5] != 1 {
        return E_ARG;
    }
    let (m, t, p) = (be32(&b[6..10]), be32(&b[10..14]), be32(&b[14..18]));
    // The header is authenticated, but only after Argon2 has run: refuse weakened or absurd costs before deriving.
    if !(M_COST..=M_MAX).contains(&m) || !(T_COST..=T_MAX).contains(&t) || !(P_COST..=P_MAX).contains(&p) {
        return E_ARG;
    }
    if b[63] == 0 || b[63] > 9 || b[62] == 0 || b[62] > b[63] || !(b[64] == 1 || b[64] == 2) {
        return E_ARG;
    }
    let mut wk = [0u8; 32];
    if let Err(e) = wrap_key(pass, &b[18..50], m, t, p, &mut wk) {
        return e;
    }
    let mut h: u64 = 0;
    let mut pkb = [0u8; PK_LEN];
    let rc = call(
        OP_ZGK_UNWRAP,
        0,
        &[],
        &[(wk.as_ptr(), 32), (b.as_ptr(), HDR), (b[50..62].as_ptr(), 12), (b[HDR..].as_ptr(), 48)],
        &[(pkb.as_mut_ptr(), PK_LEN)],
        &mut h,
    );
    wk.zeroize();
    if rc != OK {
        return rc;
    }
    if Sha384::digest(pkb).as_slice() != &b[65..113] {
        crate::zv_free(h);
        return E_CRYPTO;
    }
    unsafe {
        core::slice::from_raw_parts_mut(pk, PK_LEN).copy_from_slice(&pkb);
        *oh = h;
    }
    OK
}
