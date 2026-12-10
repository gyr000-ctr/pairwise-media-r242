//! 字位计数与加权汇总：按帧把字按路交织统计置位数，并按帧缩放折成合计。
//! 现状实现（baseline）逐字摊成 64 个临时位单元再求和，每帧都新申请内存，
//! 只做行为与性能对照，**不要修改它**。
//!
//! 帧布局：[字个数 u32 LE][标志 u32 LE][缩放 f64 LE][载荷]。
//! 标志低 8 位是路数，取 1/2/4/8；0 表示标记帧（字个数必须为 0、载荷为空），
//! 更高位必须为零。载荷是 字个数 个 8 字节小端无符号整数；第 i 个字属于
//! 第 i 对 路数 取模 的那一路。

use std::alloc::{GlobalAlloc, Layout, System};
use std::cell::Cell;

// ---- 堆分配观测：记录本线程的新增峰值与分配次数 ----

thread_local! {
    static LIVE: Cell<isize> = const { Cell::new(0) };
    static PEAK: Cell<isize> = const { Cell::new(0) };
    static ALLOCS: Cell<u64> = const { Cell::new(0) };
}

pub struct Tracker;

unsafe impl GlobalAlloc for Tracker {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let p = System.alloc(layout);
        if !p.is_null() {
            count();
            bump(layout.size() as isize);
        }
        p
    }

    unsafe fn dealloc(&self, ptr: *mut u8, layout: Layout) {
        System.dealloc(ptr, layout);
        shrink(layout.size() as isize);
    }

    unsafe fn realloc(&self, ptr: *mut u8, layout: Layout, new_size: usize) -> *mut u8 {
        let p = System.realloc(ptr, layout, new_size);
        if !p.is_null() {
            count();
            bump(new_size as isize - layout.size() as isize);
        }
        p
    }
}

fn count() {
    let _ = ALLOCS.try_with(|c| c.set(c.get() + 1));
}

fn bump(d: isize) {
    let _ = LIVE.try_with(|live| {
        let n = live.get() + d;
        live.set(n);
        let _ = PEAK.try_with(|peak| {
            if n > peak.get() {
                peak.set(n);
            }
        });
    });
}

fn shrink(d: isize) {
    let _ = LIVE.try_with(|live| live.set(live.get() - d));
}

#[global_allocator]
static GLOBAL: Tracker = Tracker;

/// 一次调用的分配记账。
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Mem {
    pub peak: usize,
    pub allocs: u64,
}

/// 在闭包执行期间记录本线程的新增分配峰值与分配次数。
pub fn measure<R>(f: impl FnOnce() -> R) -> (R, Mem) {
    let base = LIVE.with(|c| c.get());
    PEAK.with(|p| p.set(base));
    ALLOCS.with(|c| c.set(0));
    let r = f();
    let peak = PEAK.with(|p| p.get());
    let allocs = ALLOCS.with(|c| c.get());
    (r, Mem { peak: (peak - base).max(0) as usize, allocs })
}

// ---- 错误码与报告 ----

/// 单帧字个数上限。
pub const MAX_WORDS: usize = 8_388_608;

/// 标记帧（路数为 0）的跳过编号。
pub const SKIP_MARKER: u32 = 40005;

/// 不足 16 字节残头的跳过编号。
pub const SKIP_TAIL: u32 = 40006;

#[repr(u32)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Code {
    /// 单帧字个数超过 8388608。
    WordsTooLarge = 40001,
    /// 标志低 8 位的路数不属于 0/1/2/4/8。
    BadLanes = 40002,
    /// 标志高位非零。
    FlagReserved = 40003,
    /// 载荷字节数不足，或标记帧携带载荷。
    PayloadShort = 40004,
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Report {
    pub frames: u32,
    pub markers: u32,
    pub tails: u32,
    pub words: u64,
    pub ones: u64,
    pub digest: u64,
    pub total: f64,
}

impl Report {
    pub const fn empty() -> Report {
        Report {
            frames: 0,
            markers: 0,
            tails: 0,
            words: 0,
            ones: 0,
            digest: DIGEST_SEED,
            total: 0.0,
        }
    }

    pub const fn zeroed() -> Report {
        Report {
            frames: 0,
            markers: 0,
            tails: 0,
            words: 0,
            ones: 0,
            digest: 0,
            total: 0.0,
        }
    }
}

pub const DIGEST_SEED: u64 = 0xcbf2_9ce4_8422_2325;

/// 摘要一步：把一个 8 字节小端字混进摘要。
pub fn mix(h: u64, word: u64) -> u64 {
    (h ^ word).rotate_left(27).wrapping_mul(0x9E37_79B9_7F4A_7C15)
}

/// 读一帧的 16 字节头，返回 (字个数, 路数, 缩放)；只校验 40001 / 40002 / 40003。
pub fn read_header(data: &[u8], off: usize) -> Result<(usize, usize, f64), Code> {
    let n = u32::from_le_bytes([data[off], data[off + 1], data[off + 2], data[off + 3]])
        as usize;
    let flag = u32::from_le_bytes([
        data[off + 4],
        data[off + 5],
        data[off + 6],
        data[off + 7],
    ]);
    let scale = f64::from_le_bytes([
        data[off + 8],
        data[off + 9],
        data[off + 10],
        data[off + 11],
        data[off + 12],
        data[off + 13],
        data[off + 14],
        data[off + 15],
    ]);
    if n > MAX_WORDS {
        return Err(Code::WordsTooLarge);
    }
    let lanes = (flag & 0xF) as usize;
    if lanes != 0 && lanes != 1 && lanes != 2 && lanes != 4 && lanes != 8 {
        return Err(Code::BadLanes);
    }
    if flag & !0xFu32 != 0 {
        return Err(Code::FlagReserved);
    }
    Ok((n, lanes, scale))
}

/// 取载荷里第 w 个小端 64 位字。
#[inline(always)]
pub fn word_at(body: &[u8], w: usize) -> u64 {
    let b = &body[w * 8..w * 8 + 8];
    u64::from_le_bytes([b[0], b[1], b[2], b[3], b[4], b[5], b[6], b[7]])
}

pub fn kahan(acc: &mut f64, comp: &mut f64, x: f64) {
    let t = *acc + x;
    if acc.abs() >= x.abs() {
        *comp += (*acc - t) + x;
    } else {
        *comp += (x - t) + *acc;
    }
    *acc = t;
}

fn fold_lanes(lanes: &[u64; 8]) -> u64 {
    let mut digest = DIGEST_SEED;
    let mut l = 0usize;
    while l < 8 {
        digest = mix(digest, (lanes[l] << 8) | l as u64);
        l += 1;
    }
    digest
}

/// 现状实现：逐字把每个字摊成 64 个临时位单元，再逐单元求和。
pub fn baseline(data: &[u8]) -> Result<Report, Code> {
    let mut rep = Report::empty();
    let mut total = 0.0f64;
    let mut comp = 0.0f64;
    let mut lanes_acc = [0u64; 8];
    let n = data.len();
    let mut off = 0usize;
    while off < n {
        if n - off < 16 {
            rep.tails += 1;
            break;
        }
        let (words, lanes, scale) = read_header(data, off)?;
        if lanes == 0 {
            if words != 0 {
                return Err(Code::PayloadShort);
            }
            rep.markers += 1;
            off += 16;
            continue;
        }
        let need = words * 8;
        if n - off - 16 < need {
            return Err(Code::PayloadShort);
        }
        let body = &data[off + 16..off + 16 + need];
        rep.frames += 1;
        rep.words += words as u64;
        // 逐字摊成一位一字节的临时表
        let mut cells: Vec<Vec<u8>> = Vec::with_capacity(words);
        for w in 0..words {
            let mut cell: Vec<u8> = Vec::with_capacity(64);
            let base = w * 8;
            for j in 0..8usize {
                for b in 0..8usize {
                    cell.push((body[base + j] >> b) & 1);
                }
            }
            cells.push(cell);
        }
        let mut fones = 0u64;
        for w in 0..words {
            let lane = w % lanes;
            let mut c = 0u64;
            for b in 0..64usize {
                c += cells[w][b] as u64;
            }
            lanes_acc[lane] += c;
            fones += c;
        }
        rep.ones += fones;
        kahan(&mut total, &mut comp, fones as f64 * scale);
        off += 16 + need;
    }
    rep.digest = fold_lanes(&lanes_acc);
    rep.total = total + comp;
    Ok(rep)
}

// ---- 待实现 ----

/// 逐帧按路统计置位数并折算合计；错误码见 Code，标记帧与残头按跳过型计数。
pub fn bitcount(data: &[u8]) -> Result<Report, Code> {
    todo!()
}
