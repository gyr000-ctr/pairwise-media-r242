# 约束核对表：q25_batchmix

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

本次交付仅新增/重写 `core/core.py`（桩 `NotImplementedError` 已替换为实现）并填写本表；
`check.py`、`cases.py`、`witness.py`、`bench.py` 全程未修改（`git status` 仅
`M q25_batchmix/core/core.py` 与本文件）。

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 各类批形态在五种重放次序下六项输出逐项一致，标记批整批作废 | 两遍归约主路径 `core/core.py:192-209`；第一遍校验/计数/合计 `core/core.py:122-163`；第二遍按最终均值算 m2 `core/core.py:166-189`；标记批作废 `core/core.py:138-140` 与 `core/core.py:96-101` | `check.py:186-197`（mix/int8/int16/f32/small/many/marker × 原序/反序/乱序2/乱序23/视图）；六项比对 `check.py:152-165`；标记批 `check.py:210-216` | `cd q25_batchmix && python check.py` → 退出码 0，末行 `OK batchmix`。独立对拍（公开 13 形态×4 种子×5 次序 + 40 组随机混批×3 次序，同时比对 `witness.accumulate` 与 `check.exact`）：`ALL DEEP CHECKS PASSED; global max rel err = 2.191e-16 (pub cancel s41 rev/exact:sum)` |
| C2 | 1/2/4 字节三种宽度混排并各自复位，宽度切换后元素计数不串档 | 三个宽度分支独立累加 `count_w1/count_w2/count_w4`：`core/core.py:142-161`；返回 `by_width=[c1,c2,c4]` `core/core.py:203-208`；每次调用计数/状态均为新局部变量 `core/core.py:128-133`，跨调用不残留 | `check.py:157-158` 逐元素列表断言 `by_width`；混排语料 `cases.py:56-66`（mix）、`cases.py:89-99`（bulk）；三档资源语料 `check.py:252-254` + `cases.py:108-120` | `python bench.py` 原始行：`case=mix ... by_width=[288, 576, 288]`、`case=int8 ... by_width=[512, 0, 0]`、`case=int16 ... by_width=[0, 512, 0]`、`case=f32 ... by_width=[0, 0, 512]`、`case=marker ... by_width=[0, 0, 30] skip={40006: 5}`，与 `cases.py` 切分手工核算一致 |
| C3 | 与只读参照逐项一致，合计与偏差平方和相对误差 ≤1e-12 | Neumaier 补偿合计 `core/core.py:112-120`、合并 `core/core.py:200`；均值 `total_sum/n` `core/core.py:201,207`；偏差平方和以最终均值直接求平方并补偿累加 `core/core.py:176-189,202` | 阈值 `REL=1e-12` `check.py:18` 与判定 `check.py:164`；`both()` 同时比对 `exact`（math.fsum 高精度）与 `witness.accumulate`（精确有理数）`check.py:168-176`；病态档 cancel/subnormal/huge `check.py:219-222` | `python check.py` 退出码 0（任一超差即 `FAIL ...` 并 `sys.exit(1)`）。复测最大相对误差 2.191e-16；大档 `w4_1M ... sum dUlps-ish rel=0.00e+00 m2 rel=0.00e+00 mean rel=0.00e+00`，`w4_262k vs witness: sum rel=0.00e+00 m2 rel=0.00e+00`；病态行 `case=cancel ... sum=12.283333333333333 mean=0.43869047619047619 m2=4.0000001203797307e+60`、`case=subnormal ... sum=0 mean=0 m2=8` |
| C4 | 七类畸形逐类唯一编号：致命型终止、跳过型整批丢弃并计入跳过计数 | 错误码常量 `core/core.py:46-52`；同批按编号升序校验 `_validate_header`：40002 `core/core.py:86` → 40003 `:92` → 40004 `:94` → 40005 `:99,:105`；40001 入口 `len` 判定 `core/core.py:294-297`（一次性迭代器计数 `:226-228`）；40007 `core/core.py:158-159`；40006 标记校验 `core/core.py:96-101`、跳过并加锁计数 `core/core.py:138-140`、`core/core.py:75-79` | 公开畸形矩阵 12 条 `check.py:226-239`（40001；40002×2；40003×2；40004；40005×5；40007×3）与逐码断言 `check.py:240-248`；短批 `check.py:200-206`；标记计数 `check.py:210-216`；跳过计数比对 `check.py:174-176` | `python check.py` 退出码 0、`OK batchmix`。扩展矩阵（另含 65537 个短批与 65536 合法标记混排、flags=0x103/0x10000、cnt=262145、generator 65537 等 17+1 条）输出 `== 7. error semantics == / error matrix done` 且 `ALL DEEP CHECKS PASSED`；8 线程标记计数复测 `concurrent stats: {'calls': 48, 'skip': {40006: 1200}} (expect skip 40006=1200)` 精确 |
| C5 | 4 KB / 1 MB / 4 MB 三档新增内存峰值 ≤4 KB 且不随规模增长 | 载荷全程 `memoryview` 零拷贝切片/cast `core/core.py:107-108,144,150,156,177,181,185`；归约仅固定标量 `core/core.py:128-133,168-169`；不分配随元素数增长的数组/列表/字节副本；仅用标准库 | `peak_of`（tracemalloc start/reset_peak）`check.py:73-79`；`MEM_MAX=4096` `check.py:19`；三档与断言 `check.py:252-259`；语料规模 `cases.py:108-120` | `python check.py` 退出码 0（超限打印 `FAIL ... 单次调用新增内存峰值 ... 超过 4096` 并非零退出）。同方法复测原始行：`4KB  peak_new=   800 B  (limit 4096)  OK`、`1MB  peak_new=   836 B  (limit 4096)  OK`、`4MB  peak_new=  1140 B  (limit 4096)  OK`；三档同处 KB 级常数区间，不随 1000 倍规模增长 |
| C6 | 吞吐 ≥ 只读参照的 20 倍，规模放大 10 倍每元素耗时涨幅 ≤10%；8 线程并发一致 | 紧循环两遍扫描 `core/core.py:142-189`；仅 import `struct`/`threading`（`core/core.py:40-41`），无第三方依赖；归约状态全部调用内局部，统计计数器加锁 `core/core.py:59-79`，可并发 | 倍数门 `check.py:262-271`（交错计时 `best_pair` `check.py:29-48`，`ACCEL=20.0` `check.py:20`）；缩放门 `check.py:272-279` 与 `no_drop` `check.py:82-85`（`DROP=0.10` `check.py:21`，`per_unit_pair` `check.py:51-70`）；并发 `check.py:282-309`（`Barrier(8)`、每线程 2 轮、四类语料六项 `verify`） | `python check.py` 退出码 0、`OK batchmix`（倍数/涨幅/并发任一失败即 `FAIL` 退出 1）。镜像 `best_pair`(reps=3) 复测：`witness best=27.693 ms  core best=0.3265 ms  ratio=84.8x (need >=20)`；连跑 6 次倍数 85.2/85.4/87.9/89.7/87.1/86.6；缩放 `per-elem small=168.5 ns  big=169.6 ns  growth=0.6% (limit 10%)`；`python bench.py`：`bulk n=1536 elements_per_s=5647224` |
| C7 | 错误编号精确匹配且坏输入之后仍可继续 | 致命错误直接 `raise ValueError(code)`，归约状态为调用内局部、抛出即弃，无跨调用中间量 `core/core.py:192-209,281-313`；进程级仅 `_STATS` 计数 | 逐码精确匹配 `check.py:240-248`（`e.args[0] != code` 即失败）；坏批后复算 `check.py:249`（`verify(core.accumulate(_Replay(good)), exact(good), "坏批之后复算")`） | `python check.py` 连续 3 次均退出 0、末行 `OK batchmix`（日志 check_repeat_1/2/3.txt：`run 1 exit=0 tail=OK batchmix` 等）；从仓库外绝对路径运行 `python /home/gyr/feedback/uid80268/q25_batchmix/check.py` 亦 `exit=0 last=OK batchmix`；扩展复测 `after fatal good` 比对通过 |

## 约定

- 只允许使用 Python 标准库；本组件仅使用 `struct` 与 `threading`。
- 验收命令：`cd q25_batchmix && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。

## 附：本次交付的原始运行记录（2026-12-11，本机 Python 3.12.16 / Linux x86_64）

### 1. 验收脚本（最终代码，退出码 0）

命令：`cd /home/gyr/feedback/uid80268/q25_batchmix && python check.py`

```text
case=mix batches=24 n=1152 by_width=[288, 576, 288] skip={} ms=0.223 sum=421.41971883081033 mean=0.36581572815174507 m2=1032.3734314508849
case=int8 batches=8 n=512 by_width=[512, 0, 0] skip={} ms=0.095 sum=263.52156862745096 mean=0.51469056372549016 m2=42.453932982506728
case=int16 batches=8 n=512 by_width=[0, 512, 0] skip={} ms=0.101 sum=263.46666666666664 mean=0.51458333333333328 m2=42.132412109265005
case=f32 batches=8 n=512 by_width=[0, 0, 512] skip={} ms=0.093 sum=57.826582480454817 mean=0.11294254390713832 m2=2775.0611334093919
case=marker batches=15 n=30 by_width=[0, 0, 30] skip={40006: 5} ms=0.017 sum=3.7000037077814341 mean=0.1233334569260478 m2=4.3071672967635131
case=cancel batches=3 n=28 by_width=[16, 0, 12] skip={} ms=0.023 sum=12.283333333333333 mean=0.43869047619047619 m2=4.0000001203797307e+60
case=subnormal batches=2 n=10 by_width=[0, 0, 10] skip={} ms=0.008 sum=0 mean=0 m2=8
bulk n=1536 elements_per_s=5754489
done
OK batchmix
```

`check.py` 的功能/精度/资源/边界/性能/并发各节在成功时不打印中间行，全部断言通过后由
`main()` 末尾 `print("OK batchmix"); sys.exit(0)` 结束；任一断言失败会打印
`FAIL <原因>` 并 `sys.exit(1)`。本次运行 shell 记录 `check exit=0`。

### 2. 指标脚本

命令：`cd q25_batchmix && python bench.py`（原始输出见上表 C2/C6 引用，末两行）

```text
bulk n=1536 elements_per_s=5647224
done
```

### 3. 超出公开脚本的独立对拍/资源/性能/并发复测

复测脚本放在仓库外 `/tmp/bm_verify/`（不改动任务仓库任何文件），以
`sys.path` 指向 `q25_batchmix` 后导入真实 `core`/`witness`/`cases`/`check`。
命令：`python /tmp/bm_verify/deep.py`（退出码 0），关键原始行：

```text
  max rel err across parity: 2.191e-16 at pub cancel s41 rev/exact:sum
  fuzz done; global max rel 2.191e-16 at pub cancel s41 rev/exact:sum
  adversarial max rel 2.191e-16 at pub cancel s41 rev/exact:sum
  w4_262k   n=262144 ... sum dUlps-ish rel=0.00e+00 m2 rel=0.00e+00 mean rel=0.00e+00
  u8_262k   n=262144 ... sum dUlps-ish rel=0.00e+00 m2 rel=0.00e+00 mean rel=0.00e+00
  w4_1M     n=1048576 ... sum dUlps-ish rel=0.00e+00 m2 rel=0.00e+00 mean rel=0.00e+00
  w4_262k vs witness: sum rel=0.00e+00 m2 rel=0.00e+00
== 5. tracemalloc peaks ==
  4KB  peak_new=   800 B  (limit 4096)  OK
  1MB  peak_new=   836 B  (limit 4096)  OK
  4MB  peak_new=  1140 B  (limit 4096)  OK
== 6. performance ==
  witness best=27.693 ms  core best=0.3265 ms  ratio=84.8x (need >=20)
  per-elem small=168.5 ns  big=169.6 ns  growth=0.6% (limit 10%)
== 7. error semantics ==
  error matrix done
== 8. concurrency ==
  concurrent stats: {'calls': 48, 'skip': {40006: 1200}} (expect skip 40006=1200)
================ SUMMARY ================
ALL DEEP CHECKS PASSED; global max rel err = 2.191e-16 (pub cancel s41 rev/exact:sum)
```

对拍覆盖的额外病态构造（公开 `cancel/subnormal/huge` 之外）：1e30/±1e30 与 1、
3.75、1e-30 等小项随机交错且多次乱序；f32 在 1e30 / 3e38 / 1e-40 / 1 附近的
“大公共偏移 + 25 个 f32 网格内小离散”（单遍 Welford 在此类构造上曾出现
1e-10 量级偏差，故主路径改为与参照同构的两遍“最终均值 + 偏差平方”，复测降至
机器精度）；1000 个完全相同值（m2=0）；±3 交替（m2=9000）；f32 最大/最小
次正规/±0；u8/u16 极端值混排；40 个随机种子、随机批粒度（1–64 元素/批）、
随机宽度混排并洗牌。一次性迭代器退路（list 迭代器/生成器）在全部公开形态上的
最大相对误差为 `1.857e-15 at bulk s21 m2`（`python /tmp/bm_verify/fallback.py`
输出 `FALLBACK OK`）。

### 4. 倍数稳定性

命令：`python /tmp/bm_verify/ratio_stress.py`（按 `check.best_pair` 同法交错、
各 3 次取最小，连跑 6 轮）原始行：

```text
trial0: witness=27.858ms core=0.3271ms ratio=  85.2
trial1: witness=27.800ms core=0.3254ms ratio=  85.4
trial2: witness=28.289ms core=0.3218ms ratio=  87.9
trial3: witness=27.488ms core=0.3066ms ratio=  89.7
trial4: witness=27.424ms core=0.3150ms ratio=  87.1
trial5: witness=27.306ms core=0.3151ms ratio=  86.6
```

### 5. 改动范围

```text
$ git -C /home/gyr/feedback/uid80268 status --short
 M q25_batchmix/core/core.py
 M q25_batchmix/CONSTRAINT_MAP.md
?? artifacts/
```

`artifacts/` 为会话开始前已存在的工作区元数据，与本任务无关；`check.py`、
`cases.py`、`witness.py`、`bench.py` 均未改动。
