# 约束核对表：q25_skewstat

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

本次交付只实现 `core/core.py`（`rollup` / `reset_stats` / `stats`）并填写本表；
`check.py`、`cases.py`、`bench.py`、`witness.py` 均未修改。验收命令：

```bash
cd q25_skewstat && python check.py    # 连续 5 次退出码 0，末行 OK skewstat
cd q25_skewstat && python bench.py    # 打印各 case 六项原料与 long 吞吐
```

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 六类样本流（tiny/boundary/jitter/gaps/markers/padded）在 whole/byte/record/random2/random23 五类切分下六项输出逐项一致，八档计数之和恒等于计入样本数 | `core/core.py:78-208`（流式主循环）；`bins` 固定 8 格 `core/core.py:87`，计入自增 `core/core.py:136`；返回 `bins` `core/core.py:204` | `check.py:194-203`（六流×五切分 `verify(run(parts), exp)` + 两次 `both` 对两条参照）；不变量断言 `check.py:157-158` | `python check.py` → 末行 `OK skewstat`（5 连跑 exit=0）；`bench.py` 原始行如 `case=jitter ... samples=400 ... bins=[50, 50, 50, 50, 50, 50, 50, 50]`、`case=markers ... samples=300 ... bins=[38, 38, 38, 38, 37, 37, 37, 37]`，八档和分别=400/300 |
| C2 | 边界只按分片号与档码判定；短流枚举全部两个切点结果一致 | 跨片段只留 ≤11 字节残片 `carry`：`core/core.py:99`、拼当前一条 `core/core.py:164-175`、大片段零拷贝定长推进 `core/core.py:177-185`；边界判定仅取字节 2/3 与 `[0:2]` 分片号 `core/core.py:105-119`；流尾残字节丢弃 `core/core.py:182-185` | `check.py:205-211`（`tiny` seed19，48 字节，枚举 i≤j 全部 1225 个三片段切点，逐组 `verify`）；另见 `check.py:259-262` 八种前缀截断 | 同一次 `python check.py` 完整通过第二、六节（无 `FAIL 切点` / `FAIL 截断` 输出），末行 `OK skewstat`；补充差异测试对 60 条随机流 ×（whole/1/2/3/7/11/12/13/17/64/256 定长 + 4 种随机切分）共 1044 单元与 `witness`/`exact` 全部一致（见文末 E3） |
| C3 | 与只读参照逐项一致；取值合计、单分片最大合计相对误差 ≤1e-12（含 1e150、近抵消、次正规） | 全局与每分片 Neumaier 补偿求和 `core/core.py:139-156`；终值 `total+total_corr` `core/core.py:205`、分片和 `shard_sum+shard_corr` `core/core.py:197` 与带符号最大值 `core/core.py:198-199,206`；digest = 各触达分片 `crc32(<HI>(shard,count))` 异或 `core/core.py:188-196,207` | `check.py:182-190` `both()` 同时比对 `exact`（第二条 fsum 参照，`check.py:94-146`）与 `witness.rollup`（只读字节码参照）；容差 `check.py:164-165`（`REL=1e-12`，`check.py:18`）；精度档 `check.py:213-217`（numeric/horizon/markers seed9 × whole/byte/record） | `python bench.py` 原始行：`case=numeric bytes=96 samples=8 shards=8 ... total=4.9999999999999999e+149 max=9.9999999999999998e+149 bins=[1, 1, 1, 1, 1, 1, 1, 1]`；20000 样本长流我方与 `check.exact` 的 total/max 相对差 `0.000e+00`（E2）；随机病态值（±1e308、±1e150、5e-324、近抵消）1044 差异单元无超差（E3） |
| C4 | 七类畸形逐类唯一编号：40001 档码>7、40002 标志>2、40003 NaN/无穷、40004 分片号回退（致命终止）；40005 标记、40006 补位、40007 分片号≥64（跳过整条继续并计数） | 编号常量 `core/core.py:45-51`；判定顺序与参照逐行对齐：档码 `105-107` → 标志 `109-111` → NaN/±Inf `113-115` → 回退（对 `last_shard`，仅计入样本推进 `117-119,134`）→ flag=1 `123-125` → flag=2 `126-128` → shard≥64 `129-131`；跳过计数经带锁 `_count_skip` `core/core.py:72-75` 写入模块 `_STATS["skip"]` | `check.py:219-242`（9 个畸形块，每块分别 `[chunk]` 与逐字节切分，断言 `ValueError.args[0]` 精确码）；跳过计数 `check.py:244-257`（断言 `samples==2, shards==1, bins==[1,0,0,0,1,0,0,0]` 且 `stats()["skip"]=={40005:1,40006:1,40007:1}`）；`both()` 内 skip 字典比对 `check.py:188-190` | `python check.py` 第四节/第五节全部通过（否则打印 `FAIL 畸形样本错误码 ...` 并 exit 1），5 连跑均 `OK skewstat`；`python bench.py` 原始行含 `case=markers ... skip={40005: 60}`、`case=padded ... skip={40006: 75}`、`case=horizon ... skip={40007: 2, 40005: 1}`；专项输出 `skip stats exact: {'calls': 1, 'skip': {40005: 1, 40006: 1, 40007: 1}}`（E4） |
| C5 | 4 KB / 1 MB / 4 MB 三档新增内存峰值 ≤4 KB 且不随规模增长 | 全部状态为 64 槽定长：`bins` 8 格 `core/core.py:87`；`array('I')` 分片计数 256 B `core/core.py:89`；两个 `array('d')` 补偿数组各 512 B `core/core.py:90-91`；无样本缓存、无随记录增长的容器；大输入单片段零拷贝解析 `core/core.py:178-180` | `check.py:264-272`（4096 B / 1 MiB 截断 / 4 MiB 截断三档，`tracemalloc` 经 `peak_of` `check.py:73-79` 测 `run([blob])` 峰值，`MEM_MAX=4096` `check.py:19`，超限 `fail`） | 用验收同款 `check.peak_of(check.run(...))` 实测原始行（E2）：`MEM 4KB-pub ... peak=3065`、`MEM 1MB-pub ... peak=3296`、`MEM 4MB-pub ... peak=3232`；另用真实 `wide` 语料：`MEM 1MB-real bytes=1048572 peak=3232`、`MEM 4MB-real bytes=4194300 peak=3296`，4 KB 切块喂入峰值 `3366/3334`，均 ≤4096 且不随规模增长；官方 `python check.py` 第七节 5 连跑通过 |
| C6 | 吞吐 ≥ 只读参照 20 倍；规模放大 10 倍每样本耗时涨幅 ≤10%；8 线程并发结果一致 | 单遍 O(n) 定长状态热路径 `core/core.py:158-185`（每样本一次预编译 `Struct.unpack_from` `core/core.py:43,113`，无元组/列表沉淀）；无每样本堆分配；每次调用状态全在栈/定长数组，模块级计数器带锁 `core/core.py:54,78-84` | 加速比 `check.py:275-282`（`best_pair` 交错计时各取最小 `check.py:29-48`，`ACCEL=20.0` `check.py:20`）；10× 每样本 `check.py:283-290`（`wide(4096,31)` vs `wide(40960,31)`，`per_unit_pair` reps=15 `check.py:51-70`，`no_drop` 阈值 10% `check.py:82-85,21`）；8 线程屏障并发 `check.py:292-320` | 官方 `python check.py` 第八/九节通过（ratio<20 或涨幅>10% 会 `FAIL ...` exit 1），5 连跑 `OK skewstat`；验收同款计时 5 轮原始行（E2）：`ratio min/median: 24.57 / 26.34`（如 `round0 witness=4.899ms ours=0.199ms ratio=24.57x`）；`per-sample small=314.8ns big=329.2ns growth=4.56%`；`python bench.py`：`long samples=20000 samples_per_s=3188838`；32 线程×5 轮压力输出 `concurrency errors: []`（E3） |
| C7 | 错误编号精确匹配且坏输入之后入口仍可继续 | 致命错误均为 `raise ValueError(常量码)` `core/core.py:107,111,115,119`；`rollup` 无跨调用可变业务状态，异常后下一次调用全新局部状态 `core/core.py:87-99`；`reset_stats`/`stats` 带锁快照 `core/core.py:57-69` | 错误码断言 `check.py:232-241`（只接受 `ValueError.args[0]==code`）；坏样本后复算 `check.py:242`：`verify(run(cases.split(good,"byte")), exact([good]), "坏样本之后复算")`；并发后复算 `check.py:319-320` | `python check.py` 全节通过、末行 `OK skewstat`（5 连跑）；专项原始输出：先抛 `ValueError(40001)` 后逐字节复算 jitter 成功，`after fatal stats: {'calls': 2, 'skip': {}}`；32 线程压力与两种导入方式（任务目录 `import core`、仓库根 `import q25_skewstat.core`）均正确（E4/E5） |

## 证据命令与原始输出（补充测量，复用 check.py 的计时/峰值助手，未改任何验收文件）

### E1 官方验收（权威闸门）

命令：`cd /home/gyr/feedback/uid80269/q25_skewstat && python check.py`

连续 5 次运行退出码均为 0，末行均为 `OK skewstat`。一次完整 stdout（bench 段，check 成功时只打印 bench 输出）：

```text
case=tiny bytes=48 samples=4 shards=2 skip={} ms=0.007 total=3.5 max=4.5 bins=[1, 1, 0, 1, 0, 0, 0, 1]
case=boundary bytes=3072 samples=256 shards=2 skip={} ms=0.084 total=-6 max=-1 bins=[170, 0, 0, 0, 0, 0, 0, 86]
case=jitter bytes=4800 samples=400 shards=8 skip={} ms=0.127 total=20.73700565256647 max=23.50189867033307 bins=[50, 50, 50, 50, 50, 50, 50, 50]
case=gaps bytes=1200 samples=100 shards=5 skip={} ms=0.068 total=-5.5145200346571901 max=1.7325246418400484 bins=[15, 15, 15, 15, 10, 10, 10, 10]
case=markers bytes=4320 samples=300 shards=9 skip={40005: 60} ms=0.118 total=4.0955511305427708 max=7.0166687169150608 bins=[38, 38, 38, 38, 37, 37, 37, 37]
case=padded bytes=3600 samples=225 shards=8 skip={40006: 75} ms=0.097 total=1.8419860433654751 max=6.7493956304091212 bins=[0, 38, 38, 38, 0, 37, 37, 37]
case=horizon bytes=2436 samples=200 shards=10 skip={40007: 2, 40005: 1} ms=0.069 total=1.0593046215703643 max=6.7829720607813728 bins=[25, 25, 25, 25, 25, 25, 25, 25]
case=numeric bytes=96 samples=8 shards=8 skip={} ms=0.006 total=4.9999999999999999e+149 max=9.9999999999999998e+149 bins=[1, 1, 1, 1, 1, 1, 1, 1]
long samples=20000 samples_per_s=3196411
done
OK skewstat
```

### E2 性能 / 内存量化（脚本调用 `check.best_pair`、`check.per_unit_pair`、`check.peak_of`，与验收同一套测量代码）

命令：`python /tmp/skew_inspect/metrics.py`（脚本仅 `sys.path.insert` 任务目录后 import cases/core/witness/check）

```text
round0 witness=4.899ms ours=0.199ms ratio=24.57x
round1 witness=4.756ms ours=0.179ms ratio=26.59x
round2 witness=4.763ms ours=0.181ms ratio=26.34x
round3 witness=4.674ms ours=0.177ms ratio=26.40x
round4 witness=4.605ms ours=0.178ms ratio=25.84x
ratio min/median: 24.57 / 26.34
per-sample small=314.8ns big=329.2ns growth=4.56%
MEM 4KB-pub                      bytes=4096     peak=3065  samples=341
MEM 1MB-pub(gen only 240KB)      bytes=240000   peak=3296  samples=20000
MEM 4MB-pub(gen only 240KB)      bytes=240000   peak=3232  samples=20000
MEM 1MB-real     bytes=1048572  peak=3232 samples=87381 verify=True
MEM 1MB-real     4KB-chunked peak=3366 samples=87381 digest_ok=True
MEM 4MB-real     bytes=4194300  peak=3296 samples=349525 verify=True
MEM 4MB-real     4KB-chunked peak=3334 samples=349525 digest_ok=True
```

### E3 随机差异模糊测试（对 `witness.rollup` 只读参照 + `check.exact` 双 oracle）

命令：`python /tmp/skew_inspect/fuzz.py`

覆盖：60 个种子、0–400 条随机流（含 ±1e308/±1e150/5e-324/近抵消等病态值与标记/补位/越界分片）× whole 与 1/2/3/7/11/12/13/17/64/256 定长切分及 4 种随机切分；28 个畸形/多缺陷叠加块 × whole/逐字节/7 字节/随机切分，逐类比对错误码；32 线程 ×5 轮并发。

```text
after fatal stats: {'calls': 2, 'skip': {}}
skip stats exact: {'calls': 1, 'skip': {40005: 1, 40006: 1, 40007: 1}}
concurrency errors: []
fuzz checks passed units: 1044
FUZZ ALL PASS
```

### E4 导入与片段形态

- 任务目录内 `python -c "import core; core.rollup(...)"`：tiny 四样本返回
  `{'samples': 4, 'shards': 2, 'bins': [1, 1, 0, 1, 0, 0, 0, 1], 'total': 3.5, 'max_shard': 4.5, 'digest': 655315400}`；
  同流以 `bytearray`/`memoryview` 混合片段与生成器+空片喂入，六项结果完全相同。
- 仓库根目录 `python -c "import q25_skewstat.core as c; c.rollup([b''])"`：
  `{'samples': 0, 'shards': 0, 'bins': [0]*8, 'total': 0.0, 'max_shard': 0.0, 'digest': 0}`，
  `c.reset_stats` / `c.stats` 可调用。

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖。实现仅用 `math`、`struct`、`threading`、`zlib`、`array`（均标准库）。
- 验收命令：`cd q25_skewstat && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论；E2/E3 为复用验收助手的补充量化证据，验收闸门以 E1 为准。
