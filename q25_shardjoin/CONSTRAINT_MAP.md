# 约束核对表：q25_shardjoin

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

本次交付只改动 `core/core.py`（实现）与本核对表；`check.py`、`cases.py`、
`witness.py`、`bench.py` 均未修改（`git status` 可核）。验收解释器为工作区默认
`python` → CPython 3.12.16（`witness.py` 内字节码为 3.12 marshal，3.10 无法
加载，属参照本身的版本约束）。

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 各类两侧形态在四类切块与换序重放下五项输出逐项相同 | 流式重组 `core/core.py:113-159`（`carry` 跨片段拼记录，任意切点等价 `b"".join` 后扫描）；定长状态 `core/core.py:66-72`；五项汇总 `core/core.py:186-234`；轮次无关次序覆盖 `core/core.py:105-110` | `check.py:198-209`：8 个 case × whole/byte/record/random 四模式 `verify(core.join(...), exact(...))`；7 个 case 再做 `reorder` 换序（`check.py:191-195,207-208`）；每个 case 与 `witness.join` 比对（`check.py:209`）；空输入等值断言 `check.py:212-214` | `cd q25_shardjoin && python check.py` → 退出码 0，末行 `OK shardjoin`（全部 `verify`/等值断言通过，任一不一致即 `FAIL ...` 并 `sys.exit(1)`）。`python bench.py` 原始行覆盖 6 类形态，五项与参照同值，如 `case=uniform ... shards=52 dropped=696 deepest=7 ... total=15.300835108244078 digest=00000000`、`case=single ... total=6 digest=0156730f`、`case=tomb ... total=214 digest=4225077d` |
| C2 | 同一分片只认轮次最大的那一条，覆盖条数与最大覆盖次数逐项可查 | 严格更大才覆盖（首轮 `c==0` 必存，同轮次先到者胜）`core/core.py:105-110`；每分片计数 `core/core.py:110`；`dropped += a-1/b-1`、`deepest=max(...,a-1)` `core/core.py:193-205`；摘要用两侧最大轮次 `core/core.py:209-210` | 覆盖语义专用断言 `check.py:221-228`（左 shard5 三轮 1/7/3、右两轮 0/2）：`got["total"] != 120.0 or got["dropped"] != 3 or got["deepest"] != 2` 即 fail；并与 `exact` 全量 `verify` | `python check.py` 退出码 0 / `OK shardjoin`（该段断言通过）。另用独立 fuzz（400 组随机重放 + 同轮次重复 + u32 最大轮次）对 `check.exact` 与 `witness.join` 逐项比对，结果 `FUZZ OK`（脚本在 `/tmp/sj_work/fuzz.py`，非仓库文件）；同轮次用例实测 `total=8.0 dropped=3 deepest=2`，u32max 摘要与两参照一致 |
| C3 | 与只读参照逐项一致，乘积合计相对误差 ≤1e-12（含 1e150 与近抵消） | 乘积 `math.fsum` 同序精确归约 `core/core.py:214-220`（与 `check.exact` 的 `math.fsum(prods)` 同序同乘积，实测逐位相同）；病态溢出抵消时退回与 witness 相同的 `Fraction` 精确有理求和 `core/core.py:162-168,221-226` | 精度段 `check.py:230-245`：numeric(1e150/-1e150/5e149/1e16…) × whole/byte/random 对 `exact` 与 `witness` 双比对；近抵消 `1e16 + -1e16 + 1` 必须严格 `== 1.0`（`check.py:237-241`）；次正规 ±5e-324 `check.py:242-245`；容差 `REL=1e-12` `check.py:19,171-172` | `python check.py` 退出码 0 / `OK shardjoin`。资源档实测 total 与 `exact` 同一 repr（逐位）：4KB `1.2127066570517004`、1MB `-7.5966244348605905`、4MB `0.39294224728104571`；性能档对 witness `total=-0.24462097041967923` vs 参照 `-0.24462097041967917`（差 1 ulp，≪1e-12）；近抵消用例严格得 `1.0`（check 断言通过） |
| C4 | 七类畸形逐类唯一编号：致命型终止、跳过型整条丢弃并计入跳过计数 | 40001 槽数上限（每槽解码前判定，与 witness 同序）`core/core.py:131-133,146-148`；40002 NaN/±inf `core/core.py:84-85`；40003 flag>1 `core/core.py:88-89`；40004 shard≥64 `core/core.py:92-93`；40005 保留段 52..63 `core/core.py:96-98`；40006 墓碑 flag=1 `core/core.py:101-103`；40007 尾部残字节每侧一次 `core/core.py:158-159`；编号优先级 40002→40003→40004→40005→40006 见 `core/core.py:75-103` | 致命六构造 × 三种切分（整记录/拼块/逐字节）错误码精确匹配 `check.py:249-268`（`e.args[0] == code`，且必须是 `ValueError`）；跳过计数 `check.py:271-281` 断言 `stats()["skip"] == {40005:1,40006:1,40007:1}`；40001 边界由独立 fuzz 对 `witness._parse` 验证 262144 不抛 / 262145 与 262147 抛 40001 | `python check.py` 退出码 0 / `OK shardjoin`（畸形段与跳过计数段全部通过）。`python bench.py` 的 tomb 行原始输出含 `skip={40006: 1}`。fuzz 300 组随机畸形流与 witness 的 `ValueError` 编号 0 不一致，结果 `FUZZ OK` |
| C5 | 4 KB / 1 MB / 4 MB 三档新增内存峰值 ≤4 KB 且不随记录数增长 | 每侧仅 3 个 52 槽 `array`（u32 计数/u32 轮次/f64 取值，共 832 字节/侧）`core/core.py:66-72`；流式扫描只留 ≤15 字节 carry 与单条 16 字节临时记录，无整块拼接、无随 n 增长的容器 `core/core.py:113-159`；结果字典在状态存活时仅 5 键 | 资源段 `check.py:283-290`：n=128/32768/131072（两侧合计输入 4KB/1MB/4MB），用 `tracemalloc` 的 `peak_of`（`check.py:74-80`）测单次 `core.join` 新增峰值，`peak > MEM_MAX(4096)` 即 fail（`check.py:20,288-289`），并对每档 `exact` 复核五项 | `python check.py` 退出码 0 / `OK shardjoin`（三档峰值断言通过）。用 `check.peak_of` 同款 harness 复测原始行：`C5 4KB n=256 peak_bytes=2784 limit=4096 pass=True`、`C5 1MB n=65536 peak_bytes=2936 ... pass=True`、`C5 4MB n=262144 peak_bytes=2936 ... pass=True`（1MB 与 4MB 峰值相同，不随记录数增长）；另对 131072 条逐记录块与 65536 个单字节块切分测峰仍 ≤4096（fuzz 第 7 段 `FUZZ OK`） |
| C6 | 吞吐 ≥ 只读参照 20 倍，规模放大 10 倍每条耗时涨幅 ≤10%；8 线程并发一致 | 线性单遍扫描 + 预编译 `Struct.unpack_from` 热路径 `core/core.py:40-42,81,145-149`；O(52) 汇总 `core/core.py:193-226`，无 witness 式 O(L·R) 配对与逐分片重扫 | 性能段 `check.py:292-301`：`best_pair` 交错各 3 次取最小（`check.py:30-49`），`ratio = tb/tn < 20` 即 fail；规模段 `check.py:302-309`：80/侧 vs 800/侧，`per_unit_pair(reps=21)`（`check.py:52-71`）后 `no_drop` 要求 `t_big ≤ 1.10*t_small`（`check.py:83-86`）；并发段 `check.py:311-339`：Barrier(8) 各 2 轮、random 切块、与 `exact` 比对，任何异常/不一致即 fail | `python check.py` 退出码 0 / `OK shardjoin`（20× 与 10% 断言通过）。`python bench.py` 原始行：`bulk records=2400 records_per_s=6685012`（多次运行 6.3e6~6.7e6）。用 `check.best_pair`/`check.per_unit_pair` 同款计时复测：`C6 accel witness_best=21.252203ms core_best=0.472053ms ratio=45.02 threshold=20.0 pass=True`；`C6 scale per-record small=215.7ns big=151.8ns ratio_big/small=0.704 limit=1.10 pass=True`。并发段在 check 内 8 线程通过；独立压力 fuzz 为 8 线程 × 30 轮 × 6 语料，`FUZZ OK` |
| C7 | 错误编号精确匹配且坏输入之后入口仍可继续 | 无跨调用可变聚合：状态全为调用内局部对象 `core/core.py:179-184`；模块级 `_STATS` 仅在成功后加锁合并 `core/core.py:46-63,236-240`，致命路径不污染入口状态；`reset_stats/stats` 线程安全副本 | 错误码精确匹配（含逐字节切分）`check.py:257-268`；坏记录之后立即 `verify(core.join(good...), exact(...))` `check.py:269`；空/单侧为空复算 `check.py:212-219`；并发后复算 `check.py:338-339` | `python check.py` 退出码 0 / `OK shardjoin`。独立恢复测试：连续 50 次 40002 后紧接 `cases.pair("uniform",5)` 复算，shards/digest 与 `exact` 一致；致命调用后 `stats()` 不残留其局部跳过计数、`reset_stats()` 后跳过计数精确为 `{40005:1,40006:1}`（fuzz 第 5 段 `FUZZ OK`） |

## 复现命令与本次原始运行记录

```bash
cd /home/gyr/feedback/uid80270/q25_shardjoin
python --version            # Python 3.12.16（/home/gyr/.local/bin/python -> uv cpython-3.12）
python check.py             # 验收：功能+精度+资源+边界+性能+稳定性，退出码 0
python bench.py             # 指标：六形态五项 + bulk 吞吐，退出码 0
```

`python check.py` 成功运行的完整原始输出（2026-12-11 本次填写时）：

```
case=uniform blocks=84/77 shards=52 dropped=696 deepest=7 skip={} ms=0.162 total=15.300835108244078 digest=00000000
case=rounds blocks=3/1 shards=8 dropped=16 deepest=2 skip={} ms=0.014 total=64 digest=00000000
case=skew blocks=69/50 shards=52 dropped=1296 deepest=603 skip={} ms=0.245 total=3.5386874896039555 digest=199a129d
case=disjoint blocks=39/39 shards=0 dropped=360 deepest=9 skip={} ms=0.067 total=0 digest=00000000
case=single blocks=1/1 shards=1 dropped=0 deepest=0 skip={} ms=0.005 total=6 digest=0156730f
case=tomb blocks=22/14 shards=52 dropped=95 deepest=2 skip={40006: 1} ms=0.043 total=214 digest=4225077d
bulk records=2400 records_per_s=6651665
done
OK shardjoin
```

稳定性：同一 `python check.py` / `python3 check.py` 连续运行 4 次均退出码 0、末行
`OK shardjoin`（性能倍数为交错 best-of-3，复测倍数 45×，余量充足）。

辅助阈值测量（调用 `check.py` 自身的 `peak_of/best_pair/per_unit_pair`，脚本在
`/tmp/sj_work/metrics.py`，仅用于把断言背后的数值打印出来；验收结论以
`python check.py` 退出码为准）：

```
C5 4KB n=256 peak_bytes=2784 limit=4096 pass=True
C5 1MB n=65536 peak_bytes=2936 limit=4096 pass=True
C5 4MB n=262144 peak_bytes=2936 limit=4096 pass=True
C6 accel witness_best=21.252203ms core_best=0.472053ms ratio=45.02 threshold=20.0 pass=True
C6 scale per-record small=215.7ns big=151.8ns ratio_big/small=0.704 limit=1.10 pass=True
```

## 约定

- 只允许使用 Python 标准库；本实现仅用 `array / math / struct / threading / zlib /
  fractions`（均标准库），无第三方依赖。
- 验收命令：`cd q25_shardjoin && python check.py`（桩必须失败、参考实现必须通过）。
  交付前原始桩 `core/core.py` 直接 `raise NotImplementedError`，首跑即在第一节
  失败；实现后上述命令通过。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。
- 额外的对抗性 fuzz（全形态×6 种子×6 切块×换序、400 组随机重放/极端数值、
  300 组畸形编号对照 witness、262144 边界、8 线程压力、碎片化内存峰）位于
  `/tmp/sj_work/fuzz.py`，结果 `FUZZ OK`；该脚本在仓库外，不影响验收。
