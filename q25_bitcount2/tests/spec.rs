use std::time::Instant;

use q25_bitcount2::{
    baseline, bitcount, measure, mix, Code, Report, DIGEST_SEED, MAX_WORDS, SKIP_MARKER,
    SKIP_TAIL,
};

// ---- 造帧 ----

fn frame(words: &[u64], lanes: usize, scale: f64) -> Vec<u8> {
    let mut out = Vec::with_capacity(16 + words.len() * 8);
    out.extend_from_slice(&(words.len() as u32).to_le_bytes());
    out.extend_from_slice(&(lanes as u32).to_le_bytes());
    out.extend_from_slice(&scale.to_le_bytes());
    for w in words {
        out.extend_from_slice(&w.to_le_bytes());
    }
    out
}

fn marker_frame() -> Vec<u8> {
    let mut out = Vec::new();
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&1.0f64.to_le_bytes());
    out
}

fn xorshift(state: &mut u64) -> u64 {
    let mut x = *state;
    x ^= x << 13;
    x ^= x >> 7;
    x ^= x << 17;
    *state = x;
    x
}

fn noisy_frame(words: usize, lanes: usize, seed: u64, scale: f64) -> Vec<u8> {
    let mut st = seed | 1;
    let mut out = Vec::with_capacity(16 + words * 8);
    out.extend_from_slice(&(words as u32).to_le_bytes());
    out.extend_from_slice(&(lanes as u32).to_le_bytes());
    out.extend_from_slice(&scale.to_le_bytes());
    for _ in 0..words {
        out.extend_from_slice(&xorshift(&mut st).to_le_bytes());
    }
    out
}

fn close(a: f64, b: f64) -> bool {
    if a.is_nan() || b.is_nan() {
        return a.is_nan() && b.is_nan();
    }
    (a - b).abs() <= 1e-12 * a.abs().max(b.abs()).max(1e-300)
}

fn same(a: Report, b: Report, tag: &str) {
    assert_eq!(a.frames, b.frames, "{} 帧数不一致", tag);
    assert_eq!(a.markers, b.markers, "{} 标记帧数不一致", tag);
    assert_eq!(a.tails, b.tails, "{} 尾残头数不一致", tag);
    assert_eq!(a.words, b.words, "{} 字总数不一致", tag);
    assert_eq!(a.ones, b.ones, "{} 置位总数不一致", tag);
    assert_eq!(a.digest, b.digest, "{} 摘要不一致", tag);
    assert!(close(a.total, b.total), "{} 合计 {} 与 {} 不一致", tag, a.total, b.total);
}

fn code_of(data: &[u8]) -> u32 {
    match bitcount(data) {
        Err(c) => c as u32,
        Ok(r) => panic!("期望报错，实际返回 {:?}", r),
    }
}

/// 各路线累计置位数全为 0 时的摘要（空输入与纯跳过流的期望值）。
fn fold_zero() -> u64 {
    let mut h = DIGEST_SEED;
    for l in 0..8u64 {
        h = mix(h, l);
    }
    h
}

// ---- 一、黄金向量表：只有期望数字，没有算法（第二份只读参照）----

#[test]
fn golden_vectors() {
    // 三帧 + 5 字节残头：字个数 / 置位数 / 合计全部是整数值，可手算核对。
    let mut d = Vec::new();
    d.extend_from_slice(&frame(&[0x0000_0000_0000_00FF, 0x0000_0000_0000_FF00], 1, 2.0));
    d.extend_from_slice(&frame(
        &[
            0x1,
            0x10,
            0x100,
            0x1000,
            0x10000,
            0x100000,
            0x1000000,
            0x10000000,
        ],
        4,
        0.5,
    ));
    d.extend_from_slice(&marker_frame());
    d.extend_from_slice(&[1u8, 2, 3, 4, 5]);

    // 黄金向量表（左列是项，右列是期望值）
    let want_frames: u32 = 2;
    let want_markers: u32 = 1;
    let want_tails: u32 = 1;
    let want_words: u64 = 10;
    let want_ones: u64 = 24;
    let want_total: f64 = 36.0;
    // 各路线累计置位数：第 0 路 16 + 2，其余三路各 2
    let want_lanes: [u64; 8] = [18, 2, 2, 2, 0, 0, 0, 0];

    let got = bitcount(&d).unwrap();
    assert_eq!(got.frames, want_frames, "黄金向量 帧数");
    assert_eq!(got.markers, want_markers, "黄金向量 标记帧数");
    assert_eq!(got.tails, want_tails, "黄金向量 残头数");
    assert_eq!(got.words, want_words, "黄金向量 字总数");
    assert_eq!(got.ones, want_ones, "黄金向量 置位总数");
    assert!(close(got.total, want_total), "黄金向量 合计 {}", got.total);

    let mut want_digest = DIGEST_SEED;
    for (l, n) in want_lanes.iter().enumerate() {
        want_digest = mix(want_digest, (n << 8) | l as u64);
    }
    assert_eq!(got.digest, want_digest, "黄金向量 摘要");
    same(got, baseline(&d).unwrap(), "黄金向量/现状实现");
    assert_eq!(SKIP_MARKER, 40005);
    assert_eq!(SKIP_TAIL, 40006);
}

// ---- 二、路数矩阵与任意帧长 ----

#[test]
fn empty_and_single() {
    let r = bitcount(&[]).unwrap();
    assert_eq!(r.frames, 0);
    assert_eq!(r.markers, 0);
    assert_eq!(r.digest, fold_zero(), "空输入的摘要应为各路线全 0");
    assert_eq!(r.total, 0.0);

    let one = frame(&[0xFF], 1, 1.0);
    let r = bitcount(&one).unwrap();
    assert_eq!(r.frames, 1);
    assert_eq!(r.words, 1);
    assert_eq!(r.ones, 8);
    same(r, baseline(&one).unwrap(), "单字");
}

#[test]
fn lane_matrix_and_sizes() {
    for lanes in [1usize, 2, 4, 8] {
        for words in [0usize, 1, 2, 7, 8, 63, 64, 65, 127, 200, 1000] {
            let d = noisy_frame(words, lanes, (lanes * 100 + words) as u64, 1.0);
            same(bitcount(&d).unwrap(), baseline(&d).unwrap(),
                 &format!("路数 {} 字数 {}", lanes, words));
        }
    }
}

#[test]
fn mixed_lanes_in_one_stream() {
    let mut d = Vec::new();
    d.extend_from_slice(&noisy_frame(65, 1, 3, 1.0));
    d.extend_from_slice(&noisy_frame(7, 8, 5, 2.0));
    d.extend_from_slice(&marker_frame());
    d.extend_from_slice(&noisy_frame(200, 2, 7, 0.5));
    d.extend_from_slice(&noisy_frame(64, 4, 11, 4.0));
    d.extend_from_slice(&marker_frame());
    let r = bitcount(&d).unwrap();
    same(r, baseline(&d).unwrap(), "混排流");
    assert_eq!(r.frames, 4);
    assert_eq!(r.markers, 2);
    assert_eq!(r.tails, 0);
    assert_eq!(r.words, 65 + 7 + 200 + 64);
}

#[test]
fn all_ones_lane_split() {
    for lanes in [1usize, 2, 4, 8] {
        for words in [1usize, 63, 64, 65, 129] {
            let d = frame(&vec![u64::MAX; words], lanes, 1.0);
            let r = bitcount(&d).unwrap();
            assert_eq!(r.ones, (words * 64) as u64, "全 1 的置位数不对");
            same(r, baseline(&d).unwrap(), "全 1");
        }
    }
    // 8 路 64 字：每一路正好 8 个字
    let d = frame(&vec![u64::MAX; 64], 8, 1.0);
    let r = bitcount(&d).unwrap();
    let mut want = DIGEST_SEED;
    for l in 0..8u64 {
        want = mix(want, (512u64 << 8) | l);
    }
    assert_eq!(r.digest, want, "8 路均分的摘要不对");
}

// ---- 三、跳过型与错误码 ----

#[test]
fn marker_and_tail_are_skipped() {
    let mut d = noisy_frame(64, 8, 13, 1.0);
    d.extend_from_slice(&marker_frame());
    d.extend_from_slice(&noisy_frame(65, 1, 17, 1.0));
    d.extend_from_slice(&[1u8, 2, 3, 4, 5]);
    let r = bitcount(&d).unwrap();
    assert_eq!(r.frames, 2);
    assert_eq!(r.markers, 1);
    assert_eq!(r.tails, 1);
    same(r, baseline(&d).unwrap(), "标记与残头");
    let r2 = bitcount(&[9u8, 9, 9]).unwrap();
    assert_eq!(r2.frames, 0);
    assert_eq!(r2.tails, 1);
    assert_eq!(r2.digest, fold_zero());
}

#[test]
fn error_codes_are_fixed_numbers() {
    assert_eq!(Code::WordsTooLarge as u32, 40001);
    assert_eq!(Code::BadLanes as u32, 40002);
    assert_eq!(Code::FlagReserved as u32, 40003);
    assert_eq!(Code::PayloadShort as u32, 40004);

    // 字个数超限
    let mut over = Vec::new();
    over.extend_from_slice(&((MAX_WORDS as u32) + 1).to_le_bytes());
    over.extend_from_slice(&1u32.to_le_bytes());
    over.extend_from_slice(&1.0f64.to_le_bytes());
    assert_eq!(code_of(&over), 40001);

    // 路数非法
    for bad in [3u32, 5, 6, 7] {
        let mut d = Vec::new();
        d.extend_from_slice(&1u32.to_le_bytes());
        d.extend_from_slice(&bad.to_le_bytes());
        d.extend_from_slice(&1.0f64.to_le_bytes());
        d.extend_from_slice(&[0u8; 8]);
        assert_eq!(code_of(&d), 40002, "路数 {} 未报 40002", bad);
    }

    // 标志高位非零
    let mut resv = Vec::new();
    resv.extend_from_slice(&1u32.to_le_bytes());
    resv.extend_from_slice(&(0x0000_2000u32 | 8u32).to_le_bytes());
    resv.extend_from_slice(&1.0f64.to_le_bytes());
    resv.extend_from_slice(&[0u8; 8]);
    assert_eq!(code_of(&resv), 40003);

    // 载荷不足
    let mut short = Vec::new();
    short.extend_from_slice(&4u32.to_le_bytes());
    short.extend_from_slice(&8u32.to_le_bytes());
    short.extend_from_slice(&1.0f64.to_le_bytes());
    short.extend_from_slice(&[0u8; 8]);
    assert_eq!(code_of(&short), 40004);

    // 标记帧携带载荷
    let mut bad_marker = Vec::new();
    bad_marker.extend_from_slice(&1u32.to_le_bytes());
    bad_marker.extend_from_slice(&0u32.to_le_bytes());
    bad_marker.extend_from_slice(&1.0f64.to_le_bytes());
    bad_marker.extend_from_slice(&[0u8; 8]);
    assert_eq!(code_of(&bad_marker), 40004);

    // 坏输入之后同一入口仍可用
    let good = noisy_frame(64, 8, 19, 1.0);
    assert_eq!(bitcount(&good).unwrap().frames, 1);
}

// ---- 四、精度 ----

#[test]
fn total_precision_on_pathological_scales() {
    // 偏置：先累 4096 个 2^52 量级的项，再累 4096 个 1.0，逐项累加会把后段全吃掉
    let mut d = Vec::new();
    for k in 0..4096u64 {
        d.extend_from_slice(&frame(&[0x1], 1, 4503599627370496.0 + k as f64 * 0.0));
    }
    for _ in 0..4096 {
        d.extend_from_slice(&frame(&[0x1], 1, 1.0));
    }
    let got = bitcount(&d).unwrap();
    let want = 4096.0f64 * 4503599627370496.0 + 4096.0;
    assert!(close(got.total, want), "偏置合计 {} 与精确参照 {} 不一致", got.total, want);

    // 近抵消：一个大项与它的相反数把余项显出来
    let mut d = Vec::new();
    d.extend_from_slice(&frame(&vec![u64::MAX; 64], 8, 1e150));
    d.extend_from_slice(&frame(&vec![u64::MAX; 64], 8, -1e150));
    d.extend_from_slice(&frame(&[0xF], 1, 2.0));
    let got = bitcount(&d).unwrap();
    assert!(close(got.total, 8.0), "近抵消合计 {} 应为 8", got.total);

    // 次正规缩放：512 个 5e-324 逐项相加
    let mut d = Vec::new();
    for _ in 0..512 {
        d.extend_from_slice(&frame(&[0x1], 1, 5e-324));
    }
    let got = bitcount(&d).unwrap();
    let mut want = 0.0f64;
    for _ in 0..512 {
        want += 5e-324;
    }
    assert!(close(got.total, want), "次正规合计 {} 与 {} 不一致", got.total, want);

    // 缩放为 0 与负数
    let d = frame(&[u64::MAX, u64::MAX], 2, 0.0);
    assert_eq!(bitcount(&d).unwrap().total, 0.0);
    let d = frame(&[0x1, 0x1, 0x1], 1, -3.5);
    assert!(close(bitcount(&d).unwrap().total, -10.5));
}

// ---- 五、资源：单次调用零堆分配 ----

#[test]
fn zero_heap_allocation() {
    for (name, words) in [("4KB", 512usize), ("1MB", 131_072), ("4MB", 524_288)] {
        let d = noisy_frame(words, 8, 23, 1.5);
        let (r, mem) = measure(|| bitcount(&d).unwrap());
        assert!(r.frames == 1 && r.ones > 0);
        assert_eq!(mem.allocs, 0, "{} 档堆分配次数 {} 不是 0", name, mem.allocs);
        assert_eq!(mem.peak, 0, "{} 档分配峰值 {} 不是 0", name, mem.peak);
    }
}

// ---- 六、吞吐：同一份载荷上比现状实现快 20 倍以上 ----

#[test]
fn speedup_over_baseline() {
    let d = noisy_frame(1 << 16, 8, 29, 1.0);
    let t0 = Instant::now();
    let base = baseline(&d).unwrap();
    let tb = t0.elapsed().as_secs_f64();
    let mut tn = f64::INFINITY;
    let mut got = Report::zeroed();
    for _ in 0..5 {
        let t0 = Instant::now();
        got = bitcount(&d).unwrap();
        let dt = t0.elapsed().as_secs_f64();
        if dt < tn {
            tn = dt;
        }
    }
    same(got, base, "性能档");
    assert!(got.ones > 1000, "性能档置位数太少");
    let ratio = tb / tn.max(1e-9);
    assert!(
        ratio >= 20.0,
        "加速比 {:.2}x 未到 20x（现状 {:.3} ms，当前 {:.3} ms）",
        ratio,
        tb * 1e3,
        tn * 1e3
    );
}

// ---- 七、规模矩阵与每单位耗时稳定性 ----

#[test]
fn size_matrix() {
    for (name, words) in [("4KB", 512usize), ("1MB", 131_072), ("4MB", 524_288)] {
        let d = noisy_frame(words, 8, 31, 1.0);
        let t0 = Instant::now();
        let (rep, mem) = measure(|| bitcount(&d).unwrap());
        let dt = t0.elapsed().as_secs_f64();
        assert!(rep.ones > 0, "{} 档没有置位", name);
        assert_eq!(rep.words, words as u64);
        assert_eq!(mem.allocs, 0, "{} 档堆分配次数 {} 不是 0", name, mem.allocs);
        assert_eq!(mem.peak, 0, "{} 档分配峰值 {} 不是 0", name, mem.peak);
        assert!(dt < 1.0, "{} 档单次调用耗时 {:.3} ms 过长", name, dt * 1e3);
        println!(
            "{} bytes={} ones={} words={} rate={:.3} GB/s allocs={} peak={}",
            name,
            d.len(),
            rep.ones,
            rep.words,
            (d.len() as f64 / dt) / 1e9,
            mem.allocs,
            mem.peak
        );
    }
}

#[test]
fn per_word_cost_is_stable_with_scale() {
    // 两档都远大于末级缓存，按字计的耗时不应随规模上升
    let small = noisy_frame(1 << 19, 8, 37, 1.0);
    let big = noisy_frame(1 << 22, 8, 38, 1.0);
    bitcount(&small).unwrap();
    bitcount(&big).unwrap();
    let mut t_small = f64::INFINITY;
    let mut t_big = f64::INFINITY;
    for _ in 0..7 {
        let t0 = Instant::now();
        std::hint::black_box(bitcount(&small).unwrap());
        let dt = t0.elapsed().as_secs_f64();
        if dt < t_small {
            t_small = dt;
        }
        let t0 = Instant::now();
        std::hint::black_box(bitcount(&big).unwrap());
        let dt = t0.elapsed().as_secs_f64();
        if dt < t_big {
            t_big = dt;
        }
    }
    let a = t_small / (1u64 << 19) as f64;
    let b = t_big / (1u64 << 22) as f64;
    assert!(
        b <= 1.10 * a,
        "规模放大 8 倍后每字耗时从 {:.2} ns 涨到 {:.2} ns（超过 10%）",
        a * 1e9,
        b * 1e9
    );
}

// ---- 八、并发 ----

#[test]
fn concurrent_matches_single() {
    let blocks: Vec<Vec<u8>> = (0..4u64).map(|k| noisy_frame(4096, 8, 17 + k, 1.0)).collect();
    let single: Vec<Report> = blocks.iter().map(|d| bitcount(d).unwrap()).collect();
    let results: Vec<Vec<Report>> = std::thread::scope(|s| {
        let mut handles = Vec::new();
        for k in 0..8usize {
            let blocks = &blocks;
            handles.push(s.spawn(move || {
                let mut got = Vec::new();
                for r in 0..2 {
                    got.push(bitcount(&blocks[(k + r) % blocks.len()]).unwrap());
                }
                got
            }));
        }
        handles
            .into_iter()
            .map(|h| h.join().expect("线程 panic"))
            .collect()
    });
    for (k, got) in results.into_iter().enumerate() {
        for (r, rep) in got.iter().enumerate() {
            same(*rep, single[(k + r) % single.len()], &format!("线程 {}", k));
        }
    }
    for (d, exp) in blocks.iter().zip(single.iter()) {
        same(bitcount(d).unwrap(), *exp, "并发后复算");
    }
}
