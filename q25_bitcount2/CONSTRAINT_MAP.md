# 约束核对表：q25_bitcount2

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

本次实现只替换 `src/lib.rs` 末尾原 `bitcount` 的 `todo!()` 桩，并新增三个私有项
`HEADER_LEN/WORD_LEN/LANE_SLOTS` 常量、`load_word`、`count_frame`；只读的
`baseline`、`read_header`、`kahan`、`fold_lanes`、`Tracker/measure`、
`tests/spec.rs`、`src/bin/bench.rs` 一律未改（`git diff --stat` 仅
`q25_bitcount2/src/lib.rs` 一个已跟踪文件被修改，另新增 cargo 自动生成的
`Cargo.lock` 与 `target/`）。

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 1/2/4/8 路交织及混排、空帧、单字、非 64 对齐尾帧与现状实现逐项一致（七项输出：帧数/标记帧数/残头数/字总数/置位总数/八路摘要 digest/加权合计） | 帧推进主体 `bitcount`：`src/lib.rs:349-407`；按路交织计数 `count_frame::<const L>`：`src/lib.rs:307-346`（路号 `w & (L-1)`，L=1/2/4/8 各单态化，8 字展开 + 尾段）；小端取字 `load_word`：`src/lib.rs:289-296`；摘要仍调只读 `fold_lanes`（`src/lib.rs:207-215`，调用点 `:404`）；头校验与 Kahan 复用只读 `read_header`（`:158-188`）、`kahan`（`:197-205`），帧序与 `baseline`（`:218-275`）完全同构 | `tests/spec.rs:86 golden_vectors`（2 数据帧+1 标记帧+5 字节残头，黄金数 frames=2/markers=1/tails=1/words=10/ones=24/total=36.0/lanes=[18,2,2,2,0,0,0,0]）；`:138 empty_and_single`；`:154 lane_matrix_and_sizes`（路数 1/2/4/8 × 字数 0,1,2,7,8,63,64,65,127,200,1000）；`:165 mixed_lanes_in_one_stream`；`:182 all_ones_lane_split`；`:204 marker_and_tail_are_skipped`；每个用例都经 `same()`（`tests/spec.rs:57-65`）对七项逐项断言并与 `baseline` 比对 | `cd q25_bitcount2 && cargo test --release --offline -- --nocapture` 原始行：`test golden_vectors ... ok`、`test empty_and_single ... ok`、`test lane_matrix_and_sizes ... ok`、`test mixed_lanes_in_one_stream ... ok`、`test all_ones_lane_split ... ok`、`test marker_and_tail_are_skipped ... ok`；汇总 `test result: ok. 13 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.04s`。仓库外差分补强（300000 条随机流，`bitcount` 与 `baseline` 的 Report 全字段含 `total` 的 f64 位模式逐位相等）：`fuzz_diff OK: ok-streams=67840 err-streams=232160 codes={"WordsTooLarge": 218330, "FlagReserved": 11238, "BadLanes": 281, "PayloadShort": 2311}`；`valid_fuzz OK: 20000 multi-frame valid/skip streams, exact Report equality` |
| C2 | 同一份载荷上比现状实现快 20 倍以上 | 热点 `count_frame` 直接对机器字 `u64::count_ones()` 并按路归并（`src/lib.rs:307-346`），消除 `baseline` 逐字 `Vec<u8>` 摊 64 位单元（`src/lib.rs:247-257`，每字一次堆分配）与逐位回读求和（`:259-267`）；单次调用零分配（见 C3） | `tests/spec.rs:332 speedup_over_baseline`（65536 字/8 路/种子 29，`ratio >= 20.0` 断言，失败会打印实测加速比） | 同一验收运行中 `test speedup_over_baseline ... ok`（断言通过即实测 ≥20x）。`cargo run --release --offline --bin bench` 原始行：`bitcount ratio=131.18x base_ms=4.931 cur_ms=0.038 ones=2097035 digest=7b7df975614bb16b`。题目字面的 4 MB 载荷对照（仓库外 verify2，同一 524288 字/8 路/种子 23）：`ratio_4mb: baseline=47.906 ms bitcount_best=0.305 ms ratio=157.1x ones=16776493 (threshold 20)`（多次运行 157x~184x） |
| C3 | 单次调用堆分配次数为 0、分配峰值 0 字节，且不随载荷增长（<4 KB） | `bitcount` 全部中间量为栈变量：`Report`、`[u64; 8] lanes`、两个 f64、若干 usize（`src/lib.rs:350-356`）；`count_frame` 内 `let mut local = [0u64; 8]` 为栈数组（`src/lib.rs:313`）；新代码路径无 `Vec/Box/String/format!`，不触碰堆。分配观测沿用任务自带全局分配器 `Tracker`（`:21-69`）与 `measure`（`:79-87`） | `tests/spec.rs:319 zero_heap_allocation`（4KB/1MB/4MB 三档对 `mem.allocs==0`、`mem.peak==0` 断言）；`:362 size_matrix`（三档同样断言并打印） | `cargo test --release --offline -- --nocapture` 原始行：`4KB bytes=4112 ones=16354 words=512 rate=7.343 GB/s allocs=0 peak=0`、`1MB bytes=1048592 ones=4194819 words=131072 rate=12.749 GB/s allocs=0 peak=0`、`4MB bytes=4194320 ones=16781451 words=524288 rate=13.279 GB/s allocs=0 peak=0`；`test zero_heap_allocation ... ok`、`test size_matrix ... ok`。bench 原始行：`4MB bytes=4194320 ones=16774537 ms=0.300 rate=13.995 GB/s allocs=0 peak=0`。仓库外 10 倍档真实入口 `measure`：`scaling_alloc OK: 4MB=0.581 ns/w (allocs=0 peak=0)  40MB=0.590 ns/w (allocs=0 peak=0)  ratio10=1.0155`；64 MiB 上限帧：`boundary OK: MAX_WORDS=8388608 accepted, ones=268435456 allocs=0 peak=0` |
| C4 | 极大偏置、次正规与近抵消下标量合计与精确参照相对误差 ≤1e-12 | 每帧只做一次与参照同构的 Kahan 折叠：`kahan(&mut total, &mut comp, frame_ones as f64 * scale)`（`src/lib.rs:399`；Kahan 实现 `:197-205` 原样复用），结束 `rep.total = total + comp`（`:405`）；帧序、每帧项 `置位数 as f64 * scale` 的运算顺序与 `baseline` 逐帧一致，故合计与只读参照位级相同 | `tests/spec.rs:276 total_precision_on_pathological_scales`：4096 个 2^52 项 + 4096 个 1.0（偏置，期望 2^64+4096）、64 全 1 字 ×8 路 scale ±1e150 近抵消后接 0xF×2（期望 8.0）、512 个 5e-324 次正规（与逐项加法参照一致）、scale=0 与 -3.5；容差函数 `close` 为 `1e-12 * max(...)`（`tests/spec.rs:50-55`）；黄金向量 `want_total=36.0`（`:113`） | `test total_precision_on_pathological_scales ... ok`、`test golden_vectors ... ok`。仓库外切分精度补强（同一逻辑字流按任意帧长重切，路数 1/2/4/8 × 缩放 1.0/0.5/2.5/-3.25/1e150/-1e150/5e-324）：`chunk_invariance OK (ones exact, total within 1e-12, lane-aligned digest exact)`；300000+20000 条差分中 `total.to_bits()` 与 baseline 全部相等 |
| C5 | 字个数超限 / 路数非法 / 标志高位非零 / 载荷不足（含标记帧携带载荷）各返回唯一错误码 40001/40002/40003/40004，不 panic；坏输入后入口仍可用 | 编号定义 `src/lib.rs:100-111`；头校验 `read_header` 保持既定优先级：`n > MAX_WORDS(8388608)`→`WordsTooLarge=40001`（`:177-179`），`flag & 0xF` 不在 {0,1,2,4,8}→`BadLanes=40002`（`:180-183`），`flag & !0xF != 0`→`FlagReserved=40003`（`:184-186`）；标记帧 `words!=0`→`PayloadShort=40004`（`bitcount :368-371`），数据帧 `剩余头后字节 < words*8`→40004（`:377-381`）。所有切片长度均先校验，错误以 `Err(Code)` 返回，无 panic 路径；函数无全局可变状态，返回后调用方即可对新数据再调用 | `tests/spec.rs:221 error_codes_are_fixed_numbers`：常量数值断言；`MAX_WORDS+1` 无头载荷→40001；坏路数 3/5/6/7→40002；标志高位置 `0x0000_2000` 且低四位路数为 8（即测试中 `0x0000_2000u32` 与 `8u32` 按位或）→40003；声明 4 字仅给 8 字节→40004；flag=0 且 n=1 带 8 字节载荷的标记帧→40004；末尾对好帧 `noisy_frame(64,8,19,1.0)` 再调断言 `frames==1` | `test error_codes_are_fixed_numbers ... ok`。边界补强：`assert 40001`（`boundary` 中 `bitcount(&over).err()==Some(Code::WordsTooLarge)`）、n=MAX_WORDS 仅 8 字节载荷→`Some(Code::PayloadShort)`；300000 条随机畸形差分中四类错误编号与 `baseline` 逐一相同（分布见 C1 行），无结果类别分歧 |
| C6 | 标记帧（40005 跳过编号）与不足 16 字节残头（40006 跳过编号）按跳过型计数，整帧忽略并继续；坏输入之后入口仍可继续 | 跳过编号常量 `SKIP_MARKER=40005`（`src/lib.rs:95`）、`SKIP_TAIL=40006`（`:98`）。残头：循环顶 `len-off < 16` 时 `rep.tails += 1; break;`（`bitcount :359-363`，与 baseline `:226-229` 同）；标记帧：`lane_count==0 && words==0` 时 `rep.markers += 1; off += 16; continue;`（`:367-374`），不读载荷、不进帧计数/字计数；残头与合法帧/标记帧可在同一流中混排 | `tests/spec.rs:86 golden_vectors`（流尾 5 字节残头：`want_tails=1`；含 1 个 marker：`want_markers=1`）；`:204 marker_and_tail_are_skipped`（64 字帧+marker+65 字帧+5 字节尾，断言 frames=2/markers=1/tails=1 并与 baseline `same`；`[9,9,9]` 断言 frames=0/tails=1/digest=`fold_zero()`）；`:221` 末尾坏输入后好帧可用 | `test golden_vectors ... ok`、`test marker_and_tail_are_skipped ... ok`、`test error_codes_are_fixed_numbers ... ok`；其中 `assert_eq!(SKIP_MARKER, 40005)` 与 `assert_eq!(SKIP_TAIL, 40006)` 随测试执行通过 |
| C7 | 8 线程并发结果与单线程一致 | `bitcount` 是输入的纯函数：每调用独立栈上 Report/八路数组/Kahan 状态（`src/lib.rs:349-407`），无 `static mut`、无线程间共享可变状态；唯一全局项是 `#[global_allocator] static GLOBAL: Tracker`（`:68-69`，仅转发 System 分配并写 thread_local 计数，`ALLOCS/LIVE/PEAK` 均为 `thread_local!`，`:15-19`），并发下互不干扰；可被 Rust 宿主以 rlib 链接（`Cargo.toml` 无第三方依赖） | `tests/spec.rs:422 concurrent_matches_single`：4 个块先单线程出 `single`，`std::thread::scope` 起 8 线程各跑 2 轮共 16 次调用，逐 Report `same` 比对，并在全部 join 后顺序复算 | `test concurrent_matches_single ... ok`。仓库外更强压测（16 个随机帧块、8 线程 × 每线程 200 次 = 1600 次调用）：`concurrency OK: 8 threads x 200 calls x 16 blocks, all reports bit-identical` |

## 验收命令原始记录

环境：Linux x86_64（AMD Ryzen 7 9700X），cargo/rustc 1.99.1，`--release`（`Cargo.toml` 已设 `opt-level=3 / lto=true / codegen-units=1`），`--offline`，crate 无任何第三方依赖。

命令一（README 指定验收命令）：

```bash
cd q25_bitcount2 && cargo test --release --offline -q
```

原始输出（退出码 0）：

```text
running 13 tests
.............
test result: ok. 13 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.05s

test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s
```

命令二（性能/资源指标）：

```bash
cd q25_bitcount2 && cargo run --release --offline --bin bench
```

原始输出：

```text
4KB bytes=4112 ones=16254 ms=0.000 rate=11.749 GB/s allocs=0 peak=0
1MB bytes=1048592 ones=4192821 ms=0.076 rate=13.887 GB/s allocs=0 peak=0
4MB bytes=4194320 ones=16774537 ms=0.300 rate=13.995 GB/s allocs=0 peak=0
bitcount ratio=131.18x base_ms=4.931 cur_ms=0.038 ones=2097035 digest=7b7df975614bb16b
```

带测试内 `println!` 的运行（`cargo test --release --offline -- --nocapture`）中，
`size_matrix` 三档原始行与全部 13 个测试名见上表 C3/C1；该次汇总同样为
`test result: ok. 13 passed; 0 failed`。

## 仓库外独立补强验证（脚本与工程在 `/home/gyr/scratch_bitcount2`，不属于本仓库，未改动验收文件）

- 差分/切分/规模/并发/边界一体程序：`cargo run --release --offline --bin verify --manifest-path /home/gyr/scratch_bitcount2/Cargo.toml`
  - `fuzz_diff OK: ok-streams=67840 err-streams=232160 codes={...}`（300000 条随机流对拍 `baseline`，七项字段与 total 位模式/错误码全一致）
  - `chunk_invariance OK (ones exact, total within 1e-12, lane-aligned digest exact)`
  - `scaling_alloc OK: 4MB=0.581 ns/w (allocs=0 peak=0)  40MB=0.590 ns/w (allocs=0 peak=0)  ratio10=1.0155`（题目 10 倍放大，阈值 1.10）
  - `concurrency OK: 8 threads x 200 calls x 16 blocks, all reports bit-identical`
  - `boundary OK: MAX_WORDS=8388608 accepted, ones=268435456 allocs=0 peak=0`
  - `ALL VERIFY CHECKS PASSED in 1.01s`
- 合法流密集中的对拍与字面 4 MB 加速比：`cargo run --release --offline --bin verify2 --manifest-path /home/gyr/scratch_bitcount2/Cargo.toml`
  - `valid_fuzz OK: 20000 multi-frame valid/skip streams, exact Report equality`
  - `ratio_4mb: baseline=47.906 ms bitcount_best=0.305 ms ratio=157.1x ones=16776493 (threshold 20)`
  - `VERIFY2 PASSED`

## 约定

- 只允许使用标准库，不引入第三方 crate，离线构建。
- 验收命令：`cd q25_bitcount2 && cargo test --release --offline -q`。
- 指标只认测试与 `bench` 打印的原始输出，不接受口头结论。
