# 约束核对表：q25_streamevt

每条约束都必须能追到代码位置、对应测试与一次运行输出；缺任一项即视为该约束未完成。
**改动检查脚本或测试即视为对应约束未完成（改检查脚本 = 约束未完成）。**

| # | 约束 | 代码位置 | 对应测试 | 运行输出（命令 + 原始行） |
|---|---|---|---|---|
| C1 | 三种宽度及混排流在四类切分下五项输出逐项一致，切换宽度后状态复位 | `core/core.py` `parse()`：`while s:` 补齐暂存半帧 + `while pos < L:` 片段内推进；每次整帧后 `stage.clear()` | `check.py` §一（w1/w2/w4/mixed/gap × whole/byte/pairs/random×3）、§二（连续 w1→w4→w2→mixed→numeric） | `python check.py` → 全用例 `ms=... sum=... gaps=... by_width=...` 行后 `OK streamevt`（§一/§二 全部 verify 通过） |
| C2 | 短流枚举全部两个切点结果一致；任意前缀只丢尾部残帧不报错 | `core/core.py` 尾部 `if end > L: stage.extend(mv[pos:]); pos = L; break`（残帧留暂存、结束丢弃） | `check.py` §三（tiny 全部 (i,j) 切点）、§六（mixed 九个前缀 cut）；附加 `prefix` 枚举 tiny/resv/numeric/empty 全前缀 | `python check.py` 通过；附加差分脚本输出 `prefix fails 0` |
| C3 | 与只读参照逐项一致：摘要与缺口精确相等，取值合计相对误差 ≤1e-12 | `core/core.py` `_fsum_add`/`_fsum_finish`（与 `math.fsum` 同一 Shewchuk 展开）；`zlib.crc32(tag) ^= digest`；`gaps += seq - prev - 1` | `check.py` §一/§四 `verify(... witness.parse(...))`、`check.exact` 双参照；附加 300 例 fuzz 逐项比对 | `python check.py` → `OK streamevt`；差分脚本 `public diff fails 0`（300 例 fuzz 仅 1e-17 级 fsum 舍入差） |
| C4 | 七类畸形逐类唯一编号：致命型终止、跳过型整帧作废并计入跳过计数 | `core/core.py` 头部 `_header_need` 抛 40001/40002/40003；帧体抛 40004/40005/40006；`chan >= 4 or tag.find(b"\x00") >= 0` 记 40007 后继续 | `check.py` §五（13 例坏帧 × 整块/逐字节两种切分）；附加 fuzz 元变异 | `python check.py` §五全通过；fuzz `{40001: 51, 40002: 19, 40003: 13, 40004: 112, 40006: 37}`，无码不一致 |
| C5 | 4 KB / 1 MB / 4 MB 三档新增内存峰值与暂存峰值 ≤4 KB | `core/core.py`：片段内全程 `memoryview` 不拷贝、标签仅短标签 `bytes` 切片；暂存区只保留当前一帧 | `check.py` §七（三档 `peak_of` + `stats()["staging"]`） | `python check.py` §七通过；附加测量 `mem 4KB peak=1055` / `1MB peak=2982` / `4MB peak=3074 staging=400`；逐字节切分 4MB `staging 1033` |
| C6 | 吞吐 ≥ 只读参照的 20 倍，规模放大 10 倍每字节耗时上升 ≤10%；8 线程并发一致 | `core/core.py` 片段内零拷贝顺序推进 + 宽度分派；无全局可变状态 | `check.py` §八（`best_pair` 比吞吐、`per_unit_pair` 比伸缩）、§九（8 线程 Barrier） | `python check.py` §八/§九通过；附加 `ratio=337.10x`、`per-byte growth=-0.39%`、`threads errors: []` |
| C7 | 错误编号精确匹配且坏输入之后仍可继续 | `core/core.py` `raise ValueError(<码>)`；每次 `parse()` 局部状态、`reset_stats` 清计数器 | `check.py` §五 末尾 `verify(run(cases.split(good, "byte")), ... "坏帧之后复算")`、§九 并发后复算 | `python check.py` → `OK streamevt` |

## 约定

- 只允许使用 Python 标准库；不允许引入第三方依赖。
- 验收命令：`cd q25_streamevt && python check.py`（桩必须失败、参考实现必须通过）。
- 指标只认 `check.py` 与 `bench.py` 打印的原始输出，不接受口头结论。
