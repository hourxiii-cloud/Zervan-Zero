//! ZERVAN PQC R5 secret vault (closes Z2/Z3 for R-13). R7 adds the O-6 ops: public key of a seed handle, ZGK1
//! wrap/unwrap of the gate root seed (Argon2id on the caller thread, see zgk1.rs) and the trust-state MAC.
//!
//! Every secret (KEM seed, DSA seed, KEM shared secret, PRKs, traffic keys, IV prefixes, rekey secrets) lives only in
//! one place: a fixed arena of 72-byte slots in memory that is mmap'd, mlock'd (Z3), excluded from core dumps
//! (MADV_DONTDUMP) and wiped in fork children (MADV_WIPEONFORK). Python holds opaque 64-bit handles, never bytes.
//!
//! Every operation that touches a secret runs on one dedicated vault thread whose stack is also our own mmap'd,
//! mlock'd, non-dumpable memory. After every operation the whole used part of that stack is overwritten with volatile
//! writes (Z2 for transients); freeing a handle overwrites its slot with `zeroize` (Z2 for stored secrets). The vault
//! thread is checked to perform zero heap allocations after start-up, so no secret can reach the heap.
//!
//! Fork (R5 correction 1): the vault stack is NOT wipe-on-fork. glibc keeps the vault thread's descriptor and TLS at the
//! top of a caller-supplied stack and walks it in the fork child; a wiped descriptor crashed the child (seen on glibc
//! 2.43). Instead a pthread_atfork handler takes the call lock before fork, so a fork can only happen while the vault is
//! idle, i.e. after its stack has been scrubbed. The arena (the only place secrets rest) stays wipe-on-fork.
//!
//! Primitives come only from RustCrypto crates pinned in Cargo.lock: ml-kem (FIPS 203), ml-dsa (FIPS 204), aes-gcm,
//! hkdf/hmac/sha2. Nothing here implements a primitive. The protocol's encodings (lp, labels, nonce layout) are the
//! only logic, and they are checked byte-for-byte against the Python reference in the test build.
#![deny(unsafe_op_in_unsafe_fn)]
#![allow(clippy::missing_safety_doc)]

use core::hint::black_box;
use core::ptr;
use core::sync::atomic::{compiler_fence, AtomicI32, AtomicU64, AtomicUsize, Ordering::SeqCst};
use std::alloc::{GlobalAlloc, Layout, System};
use std::cell::Cell;
use std::sync::{Condvar, Mutex};

use aes_gcm::aead::{AeadInOut, KeyInit as _};
use aes_gcm::{Aes256Gcm, Nonce, Tag};
use hkdf::Hkdf;
use hmac::{Hmac, Mac};
use ml_dsa::{EncodedVerifyingKey, MlDsa65, Signature, SigningKey, VerifyingKey};
use ml_kem::{Decapsulate, DecapsulationKey, EncapsulationKey, KeyExport, MlKem768};
use sha2::Sha384;
use zeroize::Zeroize;

pub const OK: i32 = 0;
pub const E_INIT: i32 = -1;
pub const E_HANDLE: i32 = -2;
pub const E_KIND: i32 = -3;
pub const E_LEN: i32 = -4;
pub const E_CRYPTO: i32 = -5;
pub const E_FULL: i32 = -6;
pub const E_RNG: i32 = -7;
pub const E_ARG: i32 = -8;
pub const E_LOCK: i32 = -9;

// Secret kinds. A handle is only accepted where its kind is expected.
pub const K_SS: u8 = 1; // ML-KEM shared secret, 32
pub const K_PRK: u8 = 2; // HKDF PRK, 48
pub const K_KEY: u8 = 3; // AES-256-GCM traffic key, 32
pub const K_PFX: u8 = 4; // 4-byte nonce prefix
pub const K_REKEY: u8 = 5; // rekey secret, 48
pub const K_KEMSEED: u8 = 6; // ML-KEM-768 seed d||z, 64
pub const K_DSASEED: u8 = 7; // ML-DSA-65 seed xi, 32

fn kind_len(k: u8) -> usize {
    match k {
        K_SS => 32,
        K_PRK => 48,
        K_KEY => 32,
        K_PFX => 4,
        K_REKEY => 48,
        K_KEMSEED => 64,
        K_DSASEED => 32,
        _ => 0,
    }
}

pub const EK_LEN: usize = 1184;
pub const CT_LEN: usize = 1088;
pub const PK_LEN: usize = 1952;
pub const SIG_LEN: usize = 3309;
const LABEL: &[u8] = b"ZERVAN-PQC-R3 ";

// ------------------------------------------------------------------------------------------------------------------
// Allocation accounting: any heap allocation made on the vault thread after start-up is counted and reported.
// ------------------------------------------------------------------------------------------------------------------
struct Counting;
static VAULT_ALLOCS: AtomicU64 = AtomicU64::new(0);
thread_local! { static ON_VAULT: Cell<bool> = const { Cell::new(false) }; }

unsafe impl GlobalAlloc for Counting {
    unsafe fn alloc(&self, l: Layout) -> *mut u8 {
        if ON_VAULT.with(|c| c.get()) {
            VAULT_ALLOCS.fetch_add(1, SeqCst);
        }
        unsafe { System.alloc(l) }
    }
    unsafe fn dealloc(&self, p: *mut u8, l: Layout) {
        unsafe { System.dealloc(p, l) }
    }
    unsafe fn alloc_zeroed(&self, l: Layout) -> *mut u8 {
        if ON_VAULT.with(|c| c.get()) {
            VAULT_ALLOCS.fetch_add(1, SeqCst);
        }
        unsafe { System.alloc_zeroed(l) }
    }
    unsafe fn realloc(&self, p: *mut u8, l: Layout, n: usize) -> *mut u8 {
        if ON_VAULT.with(|c| c.get()) {
            VAULT_ALLOCS.fetch_add(1, SeqCst);
        }
        unsafe { System.realloc(p, l, n) }
    }
}
#[global_allocator]
static GLOBAL: Counting = Counting;

// ------------------------------------------------------------------------------------------------------------------
// Locked memory
// ------------------------------------------------------------------------------------------------------------------
const PAGE: usize = 4096;
const NSLOTS: usize = 8192;
const STACK_LEN: usize = 1 << 20; // 1 MiB vault stack
const PAD: usize = 16384; // gap between the vault loop frame and operation frames (see scrub)

#[repr(C)]
struct Slot {
    gen: u32,
    kind: u8,
    len: u8,
    _r: [u8; 2],
    data: [u8; 64],
}
const SLOT_SIZE: usize = core::mem::size_of::<Slot>();
const ARENA_LEN: usize = (NSLOTS * SLOT_SIZE + PAGE - 1) / PAGE * PAGE;

static ARENA_ADDR: AtomicUsize = AtomicUsize::new(0);
static STACK_ADDR: AtomicUsize = AtomicUsize::new(0); // lowest usable byte (above the guard page)
static SLOTS_USED: AtomicU64 = AtomicU64::new(0);
static OPS: AtomicU64 = AtomicU64::new(0);
static INIT_RC: AtomicI32 = AtomicI32::new(1); // 1 = not yet initialised
static INIT_PID: AtomicI32 = AtomicI32::new(0); // a forked child has no vault thread and a wiped arena
static INIT_LOCK: Mutex<()> = Mutex::new(());
static mut CURSOR: usize = 0; // vault thread only

unsafe fn locked_map(len: usize, guard: bool, wipe_on_fork: bool) -> Result<usize, i32> {
    let total = len + if guard { PAGE } else { 0 };
    let p = unsafe {
        libc::mmap(ptr::null_mut(), total, libc::PROT_READ | libc::PROT_WRITE, libc::MAP_PRIVATE | libc::MAP_ANONYMOUS, -1, 0)
    };
    if p == libc::MAP_FAILED {
        return Err(E_INIT);
    }
    let base = p as usize;
    let usable = if guard {
        if unsafe { libc::mprotect(p, PAGE, libc::PROT_NONE) } != 0 {
            return Err(E_INIT);
        }
        base + PAGE
    } else {
        base
    };
    let u = usable as *mut libc::c_void;
    if unsafe { libc::mlock(u, len) } != 0 {
        unsafe { libc::munmap(p, total) };
        return Err(E_LOCK);
    }
    if unsafe { libc::madvise(u, len, libc::MADV_DONTDUMP) } != 0
        || (wipe_on_fork && unsafe { libc::madvise(u, len, libc::MADV_WIPEONFORK) } != 0)
    {
        unsafe { libc::munlock(u, len); libc::munmap(p, total) };
        return Err(E_INIT);
    }
    Ok(usable)
}

fn slot(i: usize) -> *mut Slot {
    (ARENA_ADDR.load(SeqCst) + i * SLOT_SIZE) as *mut Slot
}

// ---- arena (vault thread only) ----
fn arena_put(kind: u8, src: &[u8]) -> Result<u64, i32> {
    let n = kind_len(kind);
    if n == 0 || src.len() != n {
        return Err(E_LEN);
    }
    for k in 0..NSLOTS {
        let i = unsafe { (CURSOR + k) % NSLOTS };
        let s = unsafe { &mut *slot(i) };
        if s.kind == 0 {
            s.gen = s.gen.wrapping_add(1).max(1);
            s.kind = kind;
            s.len = n as u8;
            s.data[..n].copy_from_slice(src);
            unsafe { CURSOR = (i + 1) % NSLOTS };
            SLOTS_USED.fetch_add(1, SeqCst);
            return Ok(((s.gen as u64) << 32) | (i as u64 + 1));
        }
    }
    Err(E_FULL)
}

fn arena_get(h: u64, kind: u8) -> Result<&'static [u8], i32> {
    let i = (h & 0xffff_ffff) as usize;
    if i == 0 || i > NSLOTS {
        return Err(E_HANDLE);
    }
    let s = unsafe { &*slot(i - 1) };
    if s.kind == 0 || s.gen != (h >> 32) as u32 {
        return Err(E_HANDLE);
    }
    if s.kind != kind {
        return Err(E_KIND);
    }
    Ok(unsafe { core::slice::from_raw_parts(s.data.as_ptr(), s.len as usize) })
}

fn arena_kind(h: u64) -> Result<u8, i32> {
    let i = (h & 0xffff_ffff) as usize;
    if i == 0 || i > NSLOTS {
        return Err(E_HANDLE);
    }
    let s = unsafe { &*slot(i - 1) };
    if s.kind == 0 || s.gen != (h >> 32) as u32 {
        return Err(E_HANDLE);
    }
    Ok(s.kind)
}

fn arena_free(h: u64) -> i32 {
    let i = (h & 0xffff_ffff) as usize;
    if i == 0 || i > NSLOTS {
        return E_HANDLE;
    }
    let s = unsafe { &mut *slot(i - 1) };
    if s.kind == 0 || s.gen != (h >> 32) as u32 {
        return E_HANDLE;
    }
    s.data.zeroize();
    s.len = 0;
    s.kind = 0;
    compiler_fence(SeqCst);
    SLOTS_USED.fetch_sub(1, SeqCst);
    OK
}

// ------------------------------------------------------------------------------------------------------------------
// Request hand-off to the vault thread (no heap: the caller blocks, the vault reads the caller's Req in place)
// ------------------------------------------------------------------------------------------------------------------
#[repr(C)]
struct Req {
    op: u32,
    n: u64,
    h: [u64; 3],
    i: [(*const u8, usize); 4],
    o: [(*mut u8, usize); 2],
    oh: u64,
    rc: i32,
}
impl Req {
    fn new(op: u32) -> Self {
        Req { op, n: 0, h: [0; 3], i: [(ptr::null(), 0); 4], o: [(ptr::null_mut(), 0); 2], oh: 0, rc: E_ARG }
    }
    fn inp(&self, k: usize) -> &[u8] {
        let (p, l) = self.i[k];
        if l == 0 || p.is_null() {
            &[]
        } else {
            unsafe { core::slice::from_raw_parts(p, l) }
        }
    }
    fn out(&self, k: usize) -> &mut [u8] {
        let (p, l) = self.o[k];
        if l == 0 || p.is_null() {
            &mut []
        } else {
            unsafe { core::slice::from_raw_parts_mut(p, l) }
        }
    }
}

struct Chan {
    req: usize,
    state: u8, // 0 idle, 1 pending, 2 done
}
static CHAN: Mutex<Chan> = Mutex::new(Chan { req: 0, state: 0 });
static CV: Condvar = Condvar::new();
/// Serialises callers for the whole of an operation. A raw pthread mutex (not std) so the fork handlers can hold it
/// across fork() and release it in both parent and child.
struct CallLock(core::cell::UnsafeCell<libc::pthread_mutex_t>);
unsafe impl Sync for CallLock {}
static CALL: CallLock = CallLock(core::cell::UnsafeCell::new(libc::PTHREAD_MUTEX_INITIALIZER));
fn call_lock() {
    unsafe { libc::pthread_mutex_lock(CALL.0.get()) };
}
fn call_unlock() {
    unsafe { libc::pthread_mutex_unlock(CALL.0.get()) };
}
extern "C" fn fork_prepare() {
    call_lock(); // waits for any operation in flight: at fork the vault is idle and its stack already scrubbed
}
extern "C" fn fork_release() {
    call_unlock();
}

fn submit(r: &mut Req) -> i32 {
    let rc = init();
    if rc != OK {
        return rc;
    }
    if unsafe { libc::getpid() } != INIT_PID.load(SeqCst) {
        return E_INIT; // forked child: refuse instead of waiting for a thread that does not exist here
    }
    // (checked before taking the call lock; the lock is released by the child fork handler)
    call_lock();
    let mut g = CHAN.lock().unwrap_or_else(|e| e.into_inner());
    g.req = r as *mut Req as usize;
    g.state = 1;
    CV.notify_all();
    while g.state != 2 {
        g = CV.wait(g).unwrap_or_else(|e| e.into_inner());
    }
    g.state = 0;
    g.req = 0;
    drop(g);
    call_unlock();
    r.rc
}

extern "C" fn vault_main(_: *mut libc::c_void) -> *mut libc::c_void {
    ON_VAULT.with(|c| c.set(true));
    loop {
        let p = {
            let mut g = CHAN.lock().unwrap_or_else(|e| e.into_inner());
            while g.state != 1 {
                g = CV.wait(g).unwrap_or_else(|e| e.into_inner());
            }
            g.req
        };
        run_padded(p as *mut Req);
        #[cfg(not(feature = "control-no-scrub"))]
        scrub_stack();
        OPS.fetch_add(1, SeqCst);
        let mut g = CHAN.lock().unwrap_or_else(|e| e.into_inner());
        g.state = 2;
        CV.notify_all();
    }
}

/// Places every operation frame at least PAD bytes below the loop frame, so scrub_stack (whose own frame sits where
/// this pad sits) can overwrite everything an operation touched.
#[inline(never)]
fn run_padded(p: *mut Req) {
    let mut pad = [0u8; PAD];
    black_box(&mut pad);
    let r = unsafe { &mut *p };
    r.rc = dispatch(r);
    black_box(&mut pad);
}

/// Z2 for transients: volatile-overwrite the vault stack from its lowest byte up to just below this frame.
#[inline(never)]
#[cfg_attr(feature = "control-no-scrub", allow(dead_code))]
fn scrub_stack() {
    let marker = 0u8;
    let here = black_box(&marker) as *const u8 as usize;
    let lo = STACK_ADDR.load(SeqCst);
    let hi = (here - 1024) & !7;
    let mut a = lo;
    while a < hi {
        unsafe { ptr::write_volatile(a as *mut u64, 0) };
        a += 8;
    }
    compiler_fence(SeqCst);
}

fn init() -> i32 {
    let rc = INIT_RC.load(SeqCst);
    if rc != 1 {
        return rc;
    }
    let _g = INIT_LOCK.lock().unwrap_or_else(|e| e.into_inner());
    let rc = INIT_RC.load(SeqCst);
    if rc != 1 {
        return rc;
    }
    let rc = unsafe { init_inner() };
    INIT_RC.store(rc, SeqCst);
    rc
}

unsafe fn init_inner() -> i32 {
    let arena = match unsafe { locked_map(ARENA_LEN, false, true) } {
        Ok(a) => a,
        Err(e) => return e,
    };
    ARENA_ADDR.store(arena, SeqCst);
    let stack = match unsafe { locked_map(STACK_LEN, true, false) } {
        Ok(a) => a,
        Err(e) => return e,
    };
    STACK_ADDR.store(stack, SeqCst);
    if unsafe { libc::pthread_atfork(Some(fork_prepare), Some(fork_release), Some(fork_release)) } != 0 {
        return E_INIT;
    }
    let mut attr: libc::pthread_attr_t = unsafe { core::mem::zeroed() };
    let mut tid: libc::pthread_t = 0;
    unsafe {
        if libc::pthread_attr_init(&mut attr) != 0
            || libc::pthread_attr_setstack(&mut attr, stack as *mut libc::c_void, STACK_LEN) != 0
            || libc::pthread_create(&mut tid, &attr, vault_main, ptr::null_mut()) != 0
        {
            return E_INIT;
        }
        libc::pthread_attr_destroy(&mut attr);
        libc::pthread_detach(tid);
        INIT_PID.store(libc::getpid(), SeqCst);
    }
    OK
}

// ------------------------------------------------------------------------------------------------------------------
// Operations (run on the vault thread)
// ------------------------------------------------------------------------------------------------------------------
const OP_FREE: u32 = 1;
const OP_KEM_GEN: u32 = 2;
const OP_KEM_ENCAPS: u32 = 3;
const OP_KEM_DECAPS: u32 = 4;
const OP_DSA_GEN: u32 = 5;
const OP_DSA_SIGN: u32 = 6;
const OP_DSA_VERIFY: u32 = 7;
const OP_EXTRACT: u32 = 8;
const OP_EXPAND: u32 = 9;
const OP_FINMAC: u32 = 10;
const OP_SID: u32 = 11;
const OP_SEAL: u32 = 12;
const OP_OPEN: u32 = 13;
const OP_ALIVE: u32 = 14;
// R7 (O-6 key custody)
pub(crate) const OP_DSA_PK: u32 = 15; // public key of a K_DSASEED handle (public output)
pub(crate) const OP_ZGK_WRAP: u32 = 16; // AES-256-GCM-encrypt a K_DSASEED under a caller-derived ZGK1 wrap key
pub(crate) const OP_ZGK_UNWRAP: u32 = 17; // reverse of OP_ZGK_WRAP; the seed goes straight into the arena
const OP_STATE_MAC: u32 = 18; // HMAC-SHA-384 over trust state, keyed from a node K1 seed (only the MAC leaves)
#[cfg(feature = "test-export")]
const OP_T_IMPORT: u32 = 100;
#[cfg(feature = "test-export")]
const OP_T_EXPORT_MASKED: u32 = 101;

fn rng(buf: &mut [u8]) -> Result<(), i32> {
    getrandom::fill(buf).map_err(|_| E_RNG)
}

/// lp(x) = u32_be(len) || x, written into `out` at `at`. Returns new offset.
fn put_lp(out: &mut [u8], at: usize, x: &[u8]) -> usize {
    out[at..at + 4].copy_from_slice(&(x.len() as u32).to_be_bytes());
    out[at + 4..at + 4 + x.len()].copy_from_slice(x);
    at + 4 + x.len()
}

/// True if `info` starts with label(s) = lp(LABEL || s) for one of `allowed`.
fn info_has_label(info: &[u8], allowed: &[&[u8]]) -> bool {
    allowed.iter().any(|s| {
        let n = LABEL.len() + s.len();
        info.len() >= 4 + n
            && info[..4] == (n as u32).to_be_bytes()
            && &info[4..4 + LABEL.len()] == LABEL
            && &info[4 + LABEL.len()..4 + n] == *s
    })
}

pub(crate) fn kem_keypair_from_seed(seed: &[u8]) -> DecapsulationKey<MlKem768> {
    let mut s = ml_kem::Seed::default();
    s.copy_from_slice(seed);
    let dk = DecapsulationKey::<MlKem768>::from_seed(s);
    s.zeroize();
    dk
}

/// Encapsulation with caller-chosen m: the one code path used by both the protocol (m from the OS RNG, inside the
/// vault) and the FIPS 203 encapsulation KATs (m from the vector).
pub(crate) fn kem_encaps_with_m(ek: &[u8], m: &[u8; 32], ct_out: &mut [u8], k_out: &mut [u8; 32]) -> Result<(), i32> {
    if ek.len() != EK_LEN || ct_out.len() != CT_LEN {
        return Err(E_LEN);
    }
    let mut key = ml_kem::Key::<EncapsulationKey<MlKem768>>::default();
    key.copy_from_slice(ek);
    let ekk = EncapsulationKey::<MlKem768>::new(&key).map_err(|_| E_CRYPTO)?; // FIPS 203 7.2 input check
    let mut mm = ml_kem::B32::default();
    mm.copy_from_slice(m);
    let (ct, mut k) = ekk.encapsulate_deterministic(&mm);
    mm.zeroize();
    ct_out.copy_from_slice(&ct);
    k_out.copy_from_slice(&k);
    k.zeroize();
    Ok(())
}

pub(crate) fn kem_decaps_with(dk: &DecapsulationKey<MlKem768>, ct: &[u8], k_out: &mut [u8; 32]) -> Result<(), i32> {
    if ct.len() != CT_LEN {
        return Err(E_LEN);
    }
    let mut c = ml_kem::Ciphertext::<MlKem768>::default();
    c.copy_from_slice(ct);
    let mut k = dk.decapsulate(&c); // invalid ct -> implicit-rejection secret (FIPS 203)
    k_out.copy_from_slice(&k);
    k.zeroize();
    Ok(())
}

/// ML-DSA.Sign (FIPS 204 Alg. 2, external/pure) with a supplied rnd: M' = 0 || len(ctx) || ctx || M.
/// The one code path used by both the protocol (rnd from the OS RNG: hedged) and the external/pure sigGen KATs.
pub(crate) fn dsa_sign_ctx(esk: &ml_dsa::ExpandedSigningKey<MlDsa65>, msg: &[u8], ctx: &[u8], rnd: &[u8; 32]) -> Result<Signature<MlDsa65>, i32> {
    if ctx.len() > 255 {
        return Err(E_ARG);
    }
    let mut r = ml_dsa::B32::default();
    r.copy_from_slice(rnd);
    let hdr = [0u8, ctx.len() as u8];
    let sig = esk.sign_internal(&[&hdr, ctx, msg], &r);
    r.zeroize();
    Ok(sig)
}

pub(crate) fn dsa_verify_ctx(pk: &[u8], sig: &[u8], msg: &[u8], ctx: &[u8]) -> bool {
    if pk.len() != PK_LEN || sig.len() != SIG_LEN || ctx.len() > 255 {
        return false;
    }
    let mut e = EncodedVerifyingKey::<MlDsa65>::default();
    e.copy_from_slice(pk);
    let vk = VerifyingKey::<MlDsa65>::decode(&e);
    let mut es = ml_dsa::EncodedSignature::<MlDsa65>::default();
    es.copy_from_slice(sig);
    match Signature::<MlDsa65>::decode(&es) {
        Some(s) => vk.verify_with_context(msg, ctx, &s),
        None => false,
    }
}

fn hkdf_expand_into(prk: &[u8], info: &[u8], okm: &mut [u8]) -> Result<(), i32> {
    let hk = Hkdf::<Sha384>::from_prk(prk).map_err(|_| E_LEN)?;
    hk.expand(info, okm).map_err(|_| E_LEN)
}

fn nonce_of(pfx: &[u8], seq: u64) -> Nonce<aes_gcm::aead::consts::U12> {
    let mut n = Nonce::<aes_gcm::aead::consts::U12>::default();
    n[..4].copy_from_slice(pfx);
    n[4..].copy_from_slice(&seq.to_be_bytes());
    n
}

fn dispatch(r: &mut Req) -> i32 {
    match dispatch_inner(r) {
        Ok(()) => OK,
        Err(e) => e,
    }
}

fn dispatch_inner(r: &mut Req) -> Result<(), i32> {
    match r.op {
        OP_FREE => match arena_free(r.h[0]) {
            OK => Ok(()),
            e => Err(e),
        },
        OP_ALIVE => arena_kind(r.h[0]).map(|k| r.n = k as u64),
        OP_KEM_GEN => {
            let ek_out = r.out(0);
            if ek_out.len() != EK_LEN {
                return Err(E_LEN);
            }
            let mut seed = [0u8; 64];
            rng(&mut seed)?;
            let dk = kem_keypair_from_seed(&seed);
            ek_out.copy_from_slice(&dk.encapsulation_key().to_bytes());
            let h = arena_put(K_KEMSEED, &seed);
            seed.zeroize();
            r.oh = h?;
            Ok(())
        }
        OP_KEM_ENCAPS => {
            let mut m = [0u8; 32];
            rng(&mut m)?;
            let mut k = [0u8; 32];
            let res = kem_encaps_with_m(r.inp(0), &m, r.out(0), &mut k);
            m.zeroize();
            let h = res.and_then(|_| arena_put(K_SS, &k));
            k.zeroize();
            r.oh = h?;
            Ok(())
        }
        OP_KEM_DECAPS => {
            let seed = arena_get(r.h[0], K_KEMSEED)?;
            let dk = kem_keypair_from_seed(seed);
            let mut k = [0u8; 32];
            let res = kem_decaps_with(&dk, r.inp(0), &mut k);
            drop(dk);
            let h = res.and_then(|_| arena_put(K_SS, &k));
            k.zeroize();
            r.oh = h?;
            Ok(())
        }
        OP_DSA_GEN => {
            let pk_out = r.out(0);
            if pk_out.len() != PK_LEN {
                return Err(E_LEN);
            }
            let mut seed = ml_dsa::B32::default();
            rng(&mut seed)?;
            let sk = SigningKey::<MlDsa65>::from_seed(&seed);
            pk_out.copy_from_slice(&sk.expanded_key().verifying_key().encode());
            drop(sk);
            let h = arena_put(K_DSASEED, &seed);
            seed.zeroize();
            r.oh = h?;
            Ok(())
        }
        OP_DSA_SIGN => {
            let sig_out = r.out(0);
            if sig_out.len() != SIG_LEN {
                return Err(E_LEN);
            }
            let s = arena_get(r.h[0], K_DSASEED)?;
            let mut seed = ml_dsa::B32::default();
            seed.copy_from_slice(s);
            let sk = SigningKey::<MlDsa65>::from_seed(&seed);
            seed.zeroize();
            let mut rnd = [0u8; 32];
            rng(&mut rnd)?;
            let res = dsa_sign_ctx(sk.expanded_key(), r.inp(0), r.inp(1), &rnd);
            rnd.zeroize();
            drop(sk);
            sig_out.copy_from_slice(&res?.encode());
            Ok(())
        }
        OP_DSA_VERIFY => {
            if dsa_verify_ctx(r.inp(0), r.inp(1), r.inp(2), r.inp(3)) {
                Ok(())
            } else {
                Err(E_CRYPTO)
            }
        }
        OP_EXTRACT => {
            // n = 0: ikm = secret(h0) where h0 is K_SS or K_PRK
            // n = 1: ikm = lp(secret(h0: K_SS)) || lp(secret(h1: K_REKEY))
            let salt = r.inp(0);
            let mut ikm = [0u8; 4 + 32 + 4 + 48];
            let len = match r.n {
                0 => {
                    let k = arena_kind(r.h[0])?;
                    if k != K_SS && k != K_PRK {
                        return Err(E_KIND);
                    }
                    let s = arena_get(r.h[0], k)?;
                    ikm[..s.len()].copy_from_slice(s);
                    s.len()
                }
                1 => {
                    let a = arena_get(r.h[0], K_SS)?;
                    let b = arena_get(r.h[1], K_REKEY)?;
                    let at = put_lp(&mut ikm, 0, a);
                    put_lp(&mut ikm, at, b)
                }
                _ => return Err(E_ARG),
            };
            let (mut prk, _) = Hkdf::<Sha384>::extract(if salt.is_empty() { None } else { Some(salt) }, &ikm[..len]);
            ikm.zeroize();
            let h = arena_put(K_PRK, &prk);
            prk.zeroize();
            r.oh = h?;
            Ok(())
        }
        OP_EXPAND => {
            // Secret-to-secret derivation; the label in `info` must match the requested kind.
            let kind = r.n as u8;
            let allowed: &[&[u8]] = match kind {
                K_KEY => &[b"key i2r", b"key r2i"],
                K_PFX => &[b"iv i2r", b"iv r2i"],
                K_REKEY => &[b"rekey"],
                _ => return Err(E_KIND),
            };
            let info = r.inp(0);
            if !info_has_label(info, allowed) {
                return Err(E_ARG);
            }
            let prk = arena_get(r.h[0], K_PRK)?;
            let mut okm = [0u8; 48];
            let n = kind_len(kind);
            hkdf_expand_into(prk, info, &mut okm[..n])?;
            let h = arena_put(kind, &okm[..n]);
            okm.zeroize();
            r.oh = h?;
            Ok(())
        }
        OP_FINMAC => {
            // mac = HMAC-SHA-384(HKDF-Expand(prk, info, 48), data); only the MAC leaves the vault.
            let info = r.inp(0);
            if !info_has_label(info, &[b"finished R", b"finished I", b"rk finished B", b"rk finished A"]) {
                return Err(E_ARG);
            }
            let out = r.out(0);
            if out.len() != 48 {
                return Err(E_LEN);
            }
            let prk = arena_get(r.h[0], K_PRK)?;
            let mut k = [0u8; 48];
            hkdf_expand_into(prk, info, &mut k)?;
            let mut mac = <Hmac<Sha384> as hmac::KeyInit>::new_from_slice(&k).map_err(|_| E_LEN)?;
            k.zeroize();
            mac.update(r.inp(1));
            out.copy_from_slice(&mac.finalize().into_bytes());
            Ok(())
        }
        OP_SID => {
            // The session id is public by design; only the "session id" label may produce public output.
            let info = r.inp(0);
            if !info_has_label(info, &[b"session id"]) {
                return Err(E_ARG);
            }
            let out = r.out(0);
            if out.len() != 16 {
                return Err(E_LEN);
            }
            let prk = arena_get(r.h[0], K_PRK)?;
            hkdf_expand_into(prk, info, out)
        }
        OP_SEAL => {
            let pt = r.inp(0);
            let out = r.out(0);
            if out.len() != pt.len() + 16 {
                return Err(E_LEN);
            }
            let key = arena_get(r.h[0], K_KEY)?;
            let pfx = arena_get(r.h[1], K_PFX)?;
            let cipher = Aes256Gcm::new_from_slice(key).map_err(|_| E_LEN)?;
            let (body, tag_out) = out.split_at_mut(pt.len());
            body.copy_from_slice(pt);
            let tag = cipher.encrypt_inout_detached(&nonce_of(pfx, r.n), r.inp(1), body.into()).map_err(|_| E_CRYPTO)?;
            tag_out.copy_from_slice(&tag);
            Ok(())
        }
        OP_OPEN => {
            let ct = r.inp(0);
            let out = r.out(0);
            if ct.len() < 16 || out.len() != ct.len() - 16 {
                return Err(E_LEN);
            }
            let key = arena_get(r.h[0], K_KEY)?;
            let pfx = arena_get(r.h[1], K_PFX)?;
            let cipher = Aes256Gcm::new_from_slice(key).map_err(|_| E_LEN)?;
            let (body, tag) = ct.split_at(ct.len() - 16);
            out.copy_from_slice(body);
            let t = Tag::<aes_gcm::aead::consts::U16>::try_from(tag).map_err(|_| E_LEN)?;
            if cipher.decrypt_inout_detached(&nonce_of(pfx, r.n), r.inp(1), (&mut *out).into(), &t).is_err() {
                out.zeroize();
                return Err(E_CRYPTO);
            }
            Ok(())
        }
        #[cfg(feature = "test-export")]
        OP_T_IMPORT => {
            r.oh = arena_put(r.n as u8, r.inp(0))?;
            Ok(())
        }
        #[cfg(feature = "test-export")]
        OP_T_EXPORT_MASKED => {
            let k = arena_kind(r.h[0])?;
            let s = arena_get(r.h[0], k)?;
            let mask = r.inp(0);
            let out = r.out(0);
            if mask.len() != s.len() || out.len() != s.len() {
                return Err(E_LEN);
            }
            for j in 0..s.len() {
                out[j] = s[j] ^ mask[j];
            }
            Ok(())
        }
        OP_DSA_PK => {
            let pk_out = r.out(0);
            if pk_out.len() != PK_LEN {
                return Err(E_LEN);
            }
            let s = arena_get(r.h[0], K_DSASEED)?;
            let mut seed = ml_dsa::B32::default();
            seed.copy_from_slice(s);
            let sk = SigningKey::<MlDsa65>::from_seed(&seed);
            seed.zeroize();
            pk_out.copy_from_slice(&sk.expanded_key().verifying_key().encode());
            drop(sk);
            Ok(())
        }
        OP_ZGK_WRAP => {
            // i0 = wrap key (32, from Argon2id on the caller thread), i1 = ZGK1 header (AAD), i2 = nonce (12)
            let (wk, aad, nonce) = (r.inp(0), r.inp(1), r.inp(2));
            let out = r.out(0);
            if wk.len() != 32 || nonce.len() != 12 || out.len() != 48 {
                return Err(E_LEN);
            }
            let s = arena_get(r.h[0], K_DSASEED)?;
            let cipher = Aes256Gcm::new_from_slice(wk).map_err(|_| E_LEN)?;
            let (body, tag_out) = out.split_at_mut(32);
            body.copy_from_slice(s);
            let n = Nonce::<aes_gcm::aead::consts::U12>::try_from(nonce).map_err(|_| E_LEN)?;
            let tag = cipher.encrypt_inout_detached(&n, aad, body.into()).map_err(|_| E_CRYPTO)?;
            tag_out.copy_from_slice(&tag);
            Ok(())
        }
        OP_ZGK_UNWRAP => {
            // i0 = wrap key, i1 = header (AAD), i2 = nonce, i3 = ciphertext || tag (48); o0 = public key; oh = seed
            let (wk, aad, nonce, ct) = (r.inp(0), r.inp(1), r.inp(2), r.inp(3));
            let pk_out = r.out(0);
            if wk.len() != 32 || nonce.len() != 12 || ct.len() != 48 || pk_out.len() != PK_LEN {
                return Err(E_LEN);
            }
            let cipher = Aes256Gcm::new_from_slice(wk).map_err(|_| E_LEN)?;
            let n = Nonce::<aes_gcm::aead::consts::U12>::try_from(nonce).map_err(|_| E_LEN)?;
            let t = Tag::<aes_gcm::aead::consts::U16>::try_from(&ct[32..]).map_err(|_| E_LEN)?;
            let mut seed = ml_dsa::B32::default();
            seed.copy_from_slice(&ct[..32]);
            if cipher.decrypt_inout_detached(&n, aad, (&mut seed[..]).into(), &t).is_err() {
                seed.zeroize();
                return Err(E_CRYPTO);
            }
            let sk = SigningKey::<MlDsa65>::from_seed(&seed);
            pk_out.copy_from_slice(&sk.expanded_key().verifying_key().encode());
            drop(sk);
            let h = arena_put(K_DSASEED, &seed);
            seed.zeroize();
            r.oh = h?;
            Ok(())
        }
        OP_STATE_MAC => {
            let out = r.out(0);
            if out.len() != 48 {
                return Err(E_LEN);
            }
            let s = arena_get(r.h[0], K_DSASEED)?;
            let mut k = [0u8; 48];
            Hkdf::<Sha384>::new(Some(b"ZERVAN-O6 trust-state"), s)
                .expand(b"zervan trust-state mac v1", &mut k)
                .map_err(|_| E_LEN)?;
            let mut mac = <Hmac<Sha384> as hmac::KeyInit>::new_from_slice(&k).map_err(|_| E_LEN)?;
            k.zeroize();
            mac.update(r.inp(0));
            out.copy_from_slice(&mac.finalize().into_bytes());
            Ok(())
        }
        _ => Err(E_ARG),
    }
}

// ------------------------------------------------------------------------------------------------------------------
// C ABI (caller thread). Inputs/outputs are public bytes; secrets are referred to by handle only.
// ------------------------------------------------------------------------------------------------------------------
pub(crate) fn call(op: u32, n: u64, h: &[u64], inputs: &[(*const u8, usize)], outputs: &[(*mut u8, usize)], oh: *mut u64) -> i32 {
    let mut r = Req::new(op);
    r.n = n;
    r.h[..h.len()].copy_from_slice(h);
    r.i[..inputs.len()].copy_from_slice(inputs);
    r.o[..outputs.len()].copy_from_slice(outputs);
    let rc = submit(&mut r);
    if !oh.is_null() {
        unsafe { *oh = if rc == OK { r.oh } else { 0 } };
    }
    rc
}

#[no_mangle]
pub extern "C" fn zv_init() -> i32 {
    init()
}

/// out[0..9] = arena addr, arena len, stack addr (lowest usable), stack len, slots in use, heap allocations on the
/// vault thread since start, operations completed, slot capacity, init rc (as i64)
#[no_mangle]
pub unsafe extern "C" fn zv_stats(out: *mut u64, n: usize) -> i32 {
    let v = [
        ARENA_ADDR.load(SeqCst) as u64,
        ARENA_LEN as u64,
        STACK_ADDR.load(SeqCst) as u64,
        STACK_LEN as u64,
        SLOTS_USED.load(SeqCst),
        VAULT_ALLOCS.load(SeqCst),
        OPS.load(SeqCst),
        NSLOTS as u64,
        INIT_RC.load(SeqCst) as i64 as u64,
    ];
    if out.is_null() || n < v.len() {
        return E_LEN;
    }
    unsafe { ptr::copy_nonoverlapping(v.as_ptr(), out, v.len()) };
    OK
}

#[no_mangle]
pub extern "C" fn zv_free(h: u64) -> i32 {
    call(OP_FREE, 0, &[h], &[], &[], ptr::null_mut())
}

/// Returns the kind (>0) of a live handle, or a negative error.
#[no_mangle]
pub extern "C" fn zv_kind(h: u64) -> i32 {
    let mut r = Req::new(OP_ALIVE);
    r.h[0] = h;
    match submit(&mut r) {
        OK => r.n as i32,
        e => e,
    }
}

#[no_mangle]
pub extern "C" fn zv_kem_generate(oh: *mut u64, ek: *mut u8, ek_len: usize) -> i32 {
    call(OP_KEM_GEN, 0, &[], &[], &[(ek, ek_len)], oh)
}

#[no_mangle]
pub extern "C" fn zv_kem_encaps(ek: *const u8, ek_len: usize, oh: *mut u64, ct: *mut u8, ct_len: usize) -> i32 {
    call(OP_KEM_ENCAPS, 0, &[], &[(ek, ek_len)], &[(ct, ct_len)], oh)
}

#[no_mangle]
pub extern "C" fn zv_kem_decaps(dk: u64, ct: *const u8, ct_len: usize, oh: *mut u64) -> i32 {
    call(OP_KEM_DECAPS, 0, &[dk], &[(ct, ct_len)], &[], oh)
}

#[no_mangle]
pub extern "C" fn zv_dsa_generate(oh: *mut u64, pk: *mut u8, pk_len: usize) -> i32 {
    call(OP_DSA_GEN, 0, &[], &[], &[(pk, pk_len)], oh)
}

#[no_mangle]
pub extern "C" fn zv_dsa_sign(sk: u64, msg: *const u8, msg_len: usize, ctx: *const u8, ctx_len: usize, sig: *mut u8, sig_len: usize) -> i32 {
    call(OP_DSA_SIGN, 0, &[sk], &[(msg, msg_len), (ctx, ctx_len)], &[(sig, sig_len)], ptr::null_mut())
}

#[no_mangle]
pub extern "C" fn zv_dsa_verify(pk: *const u8, pk_len: usize, sig: *const u8, sig_len: usize, msg: *const u8, msg_len: usize, ctx: *const u8, ctx_len: usize) -> i32 {
    call(OP_DSA_VERIFY, 0, &[], &[(pk, pk_len), (sig, sig_len), (msg, msg_len), (ctx, ctx_len)], &[], ptr::null_mut())
}

#[no_mangle]
pub extern "C" fn zv_extract(salt: *const u8, salt_len: usize, mode: u64, h0: u64, h1: u64, oh: *mut u64) -> i32 {
    call(OP_EXTRACT, mode, &[h0, h1], &[(salt, salt_len)], &[], oh)
}

#[no_mangle]
pub extern "C" fn zv_expand(prk: u64, info: *const u8, info_len: usize, kind: u64, oh: *mut u64) -> i32 {
    call(OP_EXPAND, kind, &[prk], &[(info, info_len)], &[], oh)
}

#[no_mangle]
pub extern "C" fn zv_finmac(prk: u64, info: *const u8, info_len: usize, data: *const u8, data_len: usize, mac: *mut u8, mac_len: usize) -> i32 {
    call(OP_FINMAC, 0, &[prk], &[(info, info_len), (data, data_len)], &[(mac, mac_len)], ptr::null_mut())
}

#[no_mangle]
pub extern "C" fn zv_sid(prk: u64, info: *const u8, info_len: usize, out: *mut u8, out_len: usize) -> i32 {
    call(OP_SID, 0, &[prk], &[(info, info_len)], &[(out, out_len)], ptr::null_mut())
}

#[no_mangle]
pub extern "C" fn zv_seal(key: u64, pfx: u64, seq: u64, pt: *const u8, pt_len: usize, aad: *const u8, aad_len: usize, out: *mut u8, out_len: usize) -> i32 {
    call(OP_SEAL, seq, &[key, pfx], &[(pt, pt_len), (aad, aad_len)], &[(out, out_len)], ptr::null_mut())
}

#[no_mangle]
pub extern "C" fn zv_open(key: u64, pfx: u64, seq: u64, ct: *const u8, ct_len: usize, aad: *const u8, aad_len: usize, out: *mut u8, out_len: usize) -> i32 {
    call(OP_OPEN, seq, &[key, pfx], &[(ct, ct_len), (aad, aad_len)], &[(out, out_len)], ptr::null_mut())
}

#[no_mangle]
pub extern "C" fn zv_dsa_public(sk: u64, pk: *mut u8, pk_len: usize) -> i32 {
    call(OP_DSA_PK, 0, &[sk], &[], &[(pk, pk_len)], ptr::null_mut())
}

#[no_mangle]
pub extern "C" fn zv_state_mac(sk: u64, data: *const u8, data_len: usize, mac: *mut u8, mac_len: usize) -> i32 {
    call(OP_STATE_MAC, 0, &[sk], &[(data, data_len)], &[(mac, mac_len)], ptr::null_mut())
}

mod zgk1;
pub use zgk1::{zv_zgk1_open, zv_zgk1_seal};

#[cfg(feature = "test-export")]
mod testexport;
