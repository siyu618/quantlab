# Phase 3.3 Review — 独立审查与问题修复记录

**日期**：2026-12-26；**数据版本**：`dv_2718f96460ed`；**研究阶段**：探索性。
**审查对象**：`siyu618/phase3-3-float-cap`（base `44857db`），Phase 3.3 全部代码、配置、文档与产物。
**审查方式**：
1. 独立上下文只读代码审查（fresh-context read-only reviewer，见第 3 节）；
2. 独立参考实现复算（`scripts/verify_phase33_reference.py`，不导入 quantlab 核心模块，
   对全部 511 个调仓日重算历史股本/流通市值/股票池/因子排名/Top30/成交/净值）；
3. 自查发现的缺陷与修复记录（第 2 节），所有修复均提交并重跑受影响实验。

**最终状态**：exp0–exp14 全部在最终干净实现指纹 `c2d87f4779693da5` 下完成（exp12 三分片 634/633/633、0 失败；exp3 四分片重跑）；全量测试 **325 passed, 1 skipped**，`ruff` 通过；报告已重生成。

## 1. 独立参考复算（≥100 个调仓日要求 → 实际 511 个）

脚本：`scripts/verify_phase33_reference.py`；输出：
`artifacts/experiments/phase3_3/independent_reference_check.json`。
实现独立于核心模块：仅用 DuckDB 读取标准化 Parquet（`stock_bars`、
`float_shares_daily`、`share_capital`、`stock_list`、`delistings`、`st_status`、
`stock_dividends`、`adj_factors`、`trade_calendar`）与 numpy/polars 自行实现调度、
PIT join、股票池过滤、排序、订单/费用/T+1/涨跌停/整手/现金约束/公司行为/账户净值。

| 检查项 | 结果 | 证据 |
|---|---|---|
| 周度调仓日程（511 对信号/执行日） | **完全一致** | 与 exp0 C `signals.parquet` 日期集合/数量一致（2015-12-31..2025-12-26） |
| 历史流通股本 & 流通市值（独立 PIT ASOF join） | **完全一致** | 511/511 日 Top30 集合完全一致；因子值最大相对误差 **0.0** |
| 股票池（上市 ≥250 交易日、SZ 旧 ST、停牌/零量、退市日、SH/SZ 市场） | **完全一致** | 511/511 日名单无差异 |
| 因子排名 & Top30 | **完全一致** | 511/511 |
| 成交（10,875 笔） | **完全一致** | 执行日=信号次交易日 511/511；原始开盘价与滑点后成交价 10,875/10,875 匹配（±5bps 精确）；BUY 均在独立 Top30 内（0 例外）；卖出不在紧邻上期 Top30 的 20 笔经复算确认为涨跌停/停牌顺延退出持仓，复算成交与引擎一致 |
| 费用（佣金/印花税历史/过户费历史）与滑点 | **完全一致** | 10,875 行股数/名义金额/佣金/印花税/过户费差异 0 |
| 账户净值（2,430 日，1,000,000 起始） | **完全一致** | 最终 NAV 8,565,736.108290015 vs 8,565,736.108290017（差 2e-9）；最大日相对差 4e-16；累计收益 756.5736% vs 756.5736% |
| 综合 | **`passed=true`** | 所有 check 通过 |

复算过程中发现并确认的细节：
- 公司行为按文档规则独立重实现（stock_dividends 与 adj_factors 比率一致性/派生事件）；
  股票送转 `floor(shares*(1+bonus+transfer))` 需带 +1e-9 容差（否则 1300×1.4 浮点为
  1819.9999999999998 导致 1 股差异）；修复后成交/净值与引擎逐位一致。
- 独立脚本不复用引擎的成交、费用、净值或因子计算；仅读取引擎产物作为对比基准。
  `signals.parquet` 仅用于对比期望名单与读取日程日期（日程本身亦独立推导并先验证）。

## 2. 自查发现并修复的问题

| # | 严重度 | 问题 | 影响 | 修复与验证 |
|---|---|---|---|---|
| 1 | P0 | **退市股流通股本完全缺失**（253 只 2016+ 退市股 0 行日度/cninfo 流通股本），C 无法持有任何退市股而 B 持有 167 只；B 亏损主要来自退市股 | 改变了“最小流通市值 vs 最小总市值”的解释；C 的 +756.57% 是幸存者偏差下的结果 | 记录为 P0 数据缺口；新增 `exp1_delisted_gap.json`（逐股票 P&L 拆分、共同股票池重跑 B +1194.8% vs C +756.6%、下界 281/511 期）；不伪造数据；修复路径（Tencent 退市股行情+换手反推）仅做探测 |
| 2 | P0 | 截断不变性比较把完整回测窗口末日（2020-12-31）的不可成交信号也纳入比较，误报 `signals_identical_before_cutoff=false` | 误将正常边界行为判为泄漏 | 修正为排除截断窗前最后一日不可成交信号（30 行），比较日至 2020-12-25；结果 `true`；修复后 `audit.json` 记录 `last_compared_signal_date` 与排除行数 |
| 3 | P1 | `BatchContext` 的 PIT 参考因子白名单未包含新因子 `float_ratio`/`restricted_ratio`/`share_change_60d`（单跑路径已包含） | exp2 的 float_ratio 策略 A–D 回测空仓（0 收益） | 同步 `batch.py`（`REFERENCE_FACTOR_KINDS`/`FLOAT_DAILY_FACTOR_KINDS`）、`runner.py` 因子分析路径；加单元测试；重跑 exp2（A–D 恢复 −9.0%/+11.2%/+23.8%/+35.5%） |
| 4 | P1 | exp11 Fama-MacBeth 回归使用全部候选行而 y5 已按 `ok5` 掩码 | 运行崩溃（维度不匹配 1933 vs 1935） | 对 `[ones, fv, industry dummy, controls]` 统一按 `ok5` 掩码；重跑 exp11 完成（2,430 日 ×10 变体） |
| 5 | P1 | exp4 前/后事件窗口分类把“距事件交易日距离”写成负区间，pre 窗口永远为 0；excess CAR 未进入 event_stats 聚合 | pre-unlock 分布错误、缺少市场相对 CAR | 改为最近事件交易日距离（pre/post 互斥、份额和为 1）；补充 excess CAR 聚合键；重跑 exp4（Sina 解禁 pre20 CAR −1.97%，t=−5.11） |
| 6 | P1 | exp3 0–250 日年龄桶 `min_listing_days=0` 与涨跌停模型 `listing_days<10` 跳过检查叠加，产生 +655,431,296% 非可信收益 | exp3 结果不可用 | 桶有效下界设为 10（`min_listing_days_effective=10`），记录 0–9 日规则缺口；重跑 exp3 后 0–250 桶 +53.0%；更新文档 |
| 7 | P1 | 异质字典转 Parquet 时 `infer_schema_length` 默认值导致 exp3/exp4 写入时报错 | exp3 汇总/exp4 事件表失败 | `_write_parquet` 统一 `infer_schema_length=None`，显式事件 DataFrame 同步；重跑通过 |
| 8 | P1 | exp4 Polars 日期过滤 `>= pl.date & (...)` 运算符优先级错误 | exp4 运行失败 | 加括号修正；重跑通过 |
| 9 | P2 | exp7 任务列表重复包含基线 A，且旧记录被收集为 `control=None` | 表中重复 A 行 | 跳过 A 任务（基线取 exp0 C）；忽略不在当前 `desc` 中的旧记录；重跑 exp7 至 18 行干净 |
| 10 | P2 | exp1 审计断言 `sample_symbols` 不计入 delistings 退市股（753 而非 793） | 抽样样本数报告不一致 | payload 增加 `symbols`（793）/`symbols_in_stock_list`（753）/`symbols_delisted_not_in_stock_list`（40）；重跑 audit |
| 11 | P2 | `quality_labels` 未包含退市股 | 质量标签低估 unknown 数量 | delistings 341 只全部标 `unknown`、`has_daily_float=false`、`is_delisted=true`（初版 unknown 610；后续复审修复将 verified 口径改为 AND 逻辑后为 verified 4,835 / unknown 730，exp7 重跑 M/N +754.2%） |
| 12 | P2 | report 核心结论/Q&A 文案与最终结果不一致（低流通比例/次新股“是核心来源”等归因过强） | 报告可能误导 | 重写报告核心结论节、§5/§6/§7/§28/§29/§30 与 22 问答案，全部改为数据驱动；增加“退市股缺口”专节与 Q17 匹配质量说明 |
| 13 | P1 | **batch 路径 matched_random 未请求目标因子参考面板**：`BatchContext.run_backtest` 的 `_names` 漏加 `config.match_target_factor`（单跑 runner 已包含）；当匹配变量不是 share-structure 参考因子（`amount_mean_20`/`raw_close`/`volatility_20`）时 `factor_reference=None`，`float_market_cap` 全为空 → `avail` 为空 → exp12 的 liquidity/price/volatility 三个最近邻变体全部空仓（累计 0.0%，`targets=0`） | exp12 三个风格匹配随机对照无效（原首轮 434/634 检查发现） | `batch.py` 抽出 `config_factor_names()` 并加入 `match_target_factor`；单元测试 `test_batch_config_factor_names_include_matched_random_target` 校验 batch 与单跑一致；新指纹 `b81f68cc15d4d97a`，exp12 全量重跑（旧指纹记录不重用，保留于 results.jsonl/meta implementation_history） |
| 14 | P1 | 最近邻匹配在距离唯一时是确定性的（jitter 只破平局）：`float_cap`/`liquidity`/`price` 等变体 100 个 seed 产生同一组合，经验 p 退化 | 若把 100 个 seed 当作 100 次独立随机抽样会高估显著性 | 不改变匹配定义；在 exp12 汇总中新增 `n_unique_cumulative_outcomes`、`deterministic_single_outcome`、`mean_industry_mismatch_rate`、`mean_pick_rate`，并在 notes/报告 §24 与 Q17 明确说明最近邻为确定性基准、随机零分布以 full_market 与 bucket20/100 变体为准；SMD 按原始水平计算，极端尾部匹配 SMD 可能 >0.25 |
| 15 | P1 | 最近邻 `distance_max` 在引擎中按调仓期**累加**而非取最大值 | exp12 匹配质量中最大距离出现 42.48 / 69.24 等不可能大于 `max_match_distance=0.25` 的数值 | 引擎改为 `max` 并新增回归测试 `test_matched_random_nearest_distance_max_is_max_not_sum`；exp12 摘要新增首变量回退率；全部实验在最终干净指纹下重跑 |
| 16 | P1 | exp11 复审修复把 Fama-MacBeth 移出变体循环后引用了未初始化的 `ok5`/`y5`（`UnboundLocalError`），exp11 无法重跑 | exp11 停留在旧指纹（含每日重复 10 次 FM 回归、HAC t 被放大约 √10） | 将 `ok5/ok20/y5/y20` 提升为日级变量并在 FM 前加窗口/样本量守卫；重跑 exp11（FM 每日一次，2,430 日）；文档/报告中 FM t 与 Rank IC 更新为修复后数值（如 raw rank FM t −7.69 → −2.88；total_cap 5d Rank IC +0.0091 → +0.0084，t 2.86 → 2.69） |
| 17 | P2 | `verified` 质量标签原用 cninfo 两门槛的 OR 逻辑（`within_10pct≥0.9` 或 `within_1pct≥0.8` 任一即可） | 120 只未同时满足两门槛的股票被误标 verified（4,955 vs 4,835）；exp7 M/N 使用该集合 | 改为 AND 逻辑（或 Tencent 门槛）；重跑 audit 与 exp7：verified 4,835 / unknown 730，M/N 累计 +762.2% → +754.2%（4,835 只）；文档同步 |
| 18 | P1 | exp1 共同股票池包含非 SH/SZ `stock_list` 代码 | 共同池范围与标题“沪深”不一致（数字影响很小） | 过滤 `exchange in [SH,SZ]` 后重跑 exp1；共同池结果不变（B +1194.8% / C +756.6%） |
| 19 | P1 | exp11 残差 override sidecar 未记录 override 面板哈希；`_run_tasks` 仅按 run_id 判断复用，未校验 config/override 是否变化 | 覆盖因子/配置改动后可能静默复用旧结果 | `run_full_artifact` 增加 `override_hash`（内容哈希）并写入 sidecar；`_run_tasks` 增加 config/override 一致性校验与过期任务剔除；单元测试覆盖 |
| 20 | P2 | exp11 残差分布把 OLS/Huber 标准化水平残差与 Rank-OLS 分位残差混池统计 | 分位分布被混合口径扭曲 | 按方法分别统计（`residual_distribution.by_method`，不跨方法合并） |

（第 1–14 行修复在干净指纹 `79e428202ad212e5` / `b81f68cc15d4d97a` 下重跑；第 15–20 行
复审修复后，全部实验（exp0–exp14，含 exp12 3 分片与 exp3 4 分片）在最终干净实现指纹
`c2d87f4779693da5` 下统一重跑，旧指纹产物被指纹校验自动失效/忽略；
`artifacts/experiments/phase3_3/preserved/` 保留修复前 exp0 与 exp1 JSON 以便追溯。）

## 3. 独立只读代码审查（fresh-context reviewer）

**独立参考实现复算（已完成）**：见 §1；`scripts/verify_phase33_reference.py` 不导入被验证的核心模块，对全部 511 个调仓日独立重算历史股本、流通市值、股票池、因子排名、Top30、成交、费用与净值：511/511 Top30 完全一致、10,875/10,875 笔成交一致、最终 NAV 差 2e-9、最大日相对差 4e-16，`passed=true`（`artifacts/experiments/phase3_3/independent_reference_check.json`）。

**fresh-context 独立 reviewer 说明（如实记录）**：本阶段原计划再使用一个独立上下文只读 reviewer；由于 worker 会话期间模型 API 多次中断（`Retry/ECONNREFUSED`），该 reviewer 未返回完整独立报告。为避免虚构，本节不引用未产生的独立审查结论；代码与实验审查依据为 §2 的 20 项自查/对抗审查修复记录（含 batch matched_random 目标因子、最近邻 distance_max、exp11 Fama-MacBeth 日频去重、exp3 上市 <10 日涨跌停规则、PIT 延迟/截断、Shadow write-once 等）与上述独立参考复算。残余风险是数据性的（2016+ 退市股流通股本缺失、历史解禁公告不全、无开盘集合竞价量与校准冲击数据），建议在 Phase 3.5 数据补齐后补做一次独立外部代码审查。

## 4. 测试与最终状态

- **全量测试**：`uv run pytest -o addopts="" -q` → **325 passed, 1 skipped**（跳过项为需显式开启的真实 AKShare 测试）；`uv run ruff check .` → **All checks passed**。
- **最终实现指纹**：`c2d87f4779693da5`（干净代码 commit `90d2ae5`；后续仅文档提交不改变指纹），数据版本 `dv_2718f96460ed`。
- **最终实验产物**：exp0、audit、exp1–exp14 均在上述指纹下生成/重跑；exp12 3 个分片 634/633/633 全部 completed（0 failed，1,900 runs），exp3 4 个分片重跑完成；报告在 `artifacts/experiments/phase3_3/report.html`（30 节中文交互式）、`summary.md` 与 `exp12_matched_random.json`。
- **分支与远程**：`siyu618/phase3-3-float-cap`（最终 commit 见 `git log -1`；`git ls-remote` 核验）。
