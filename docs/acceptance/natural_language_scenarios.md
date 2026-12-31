# Natural-Language Acceptance Scenarios 1–15 (Real Claude Code Runtime + QuantLab Local Tools)

Date: 2026-12-31 (Asia/Shanghai). Runtime: real `claude_code` CLI 2.1.358 (observed model `deepseek-reasoner`), structured tool-request mode; data mode FORWARD_PAPER (production read-only, data_version `dv_5d0a2d11d41b`, as_of 2026-12-30) unless noted. Every tool call below is a real local QuantLab tool invocation recorded in `assistant.sqlite` (`tool_invocations`); answers are verbatim model output sanitized (ticker codes → `[symbol]`, local paths removed, long answers truncated for this doc). Unsupported capabilities are stated as gaps, never faked.

| # | Scenario | Status | Tools | Elapsed | Outcome |
|---|---|---|---|---:|---|
| 1 | 当前系统是否正常？有哪些阻塞或待处理事项？请用工具检查后简要说明。… | READY | 4: get_data_quality, get_pipeline_status, get_system_health, get_system_health | 30.7 s | ## 系统状态概览（FORWARD_PAPER，as_of 2026-12-30）  **结论：系统整体处于 `WAITING` 状态，并未中断；核心账务和前瞻观察正常，目前正在等待数据和调度环节完成补齐。**  | 模 |
| 2 | 目前哪个纸面账户亏得最多？为什么？请用工具分析。… | READY | 9: get_account_daily_pnl, search_memory, get_account_summary, get_account_performan | 85.6 s | ## 结论  **目前亏损最多的纸面账户为 P002（策略 `min_float_market_cap_top30`，最小流通市值 Top30）。**  - 单日盈亏 **-16,159.46 元**，日收益 **-1. |
| 3 | 低成交额策略历史收益约 318% 与最近回撤/亏损怎么理解？请用本地研究、记忆或实验数据… | READY | 19: search_research, get_research_details!, list_hypotheses, find_related_research,  | 90.3 s | # 低成交额策略（low_amount_top30）：318% 历史收益与近期回撤/亏损怎么理解  ## 1. 先给结论  **你提到的"历史收益约 318%"在本地仓库里没有任何可核对的证据**——我检索了研究、记忆、 |
| 4 | MAX 与 ivol 是同一类风险吗？请用本地因子/研究数据分析；如果某个因子未注册或数… | READY | 10: get_factor_research, get_factor_correlation, compare_factors, get_factor_correla | 64.1 s | ## 结论：MAX 与 ivol 不是同一类风险，但本地因子库中两者都**不存在**（名称被注册成了含义不同的因子）  ### 1. 本地注册表核查（核心缺口）  | 查询 | 工具 | 结果 | |---|---|-- |
| 5 | 20日反转策略历史表现如何？为什么它是负向对照（历史上约 -98%）？请用工具数据说明。… | READY | 17: search_papers, search_research, list_hypotheses, search_memory, get_forward_obse | 90.4 s | # 20 日反转（`reversal_20`）历史表现与"负向对照"解析  > 数据口径：`data_mode=FORWARD_PAPER`，`data_version=dv_5d0a2d11d41b`，`as_of=2 |
| 6 | 请比较低成交额、MAX、低波动三个策略当前账户表现与已知历史研究结论。… | READY | 7: get_factor_research!, find_related_research, get_account_summary, get_forward_ob | 46.0 s | ## 结论摘要  工作区中的**历史研究结论为空**（记忆库、研究库和假设库都不存在相关条目），因此本次只能给出三个策略的**当前账户实测表现**，无法与历史结论做对照。此外，这三个 PAPER 账户都于 **2026- |
| 7 | 当前待评估的前向预测有多少？是否存在有效已实现收益？请用工具读取前向台账与每日因子观测状… | READY | 2: get_forward_quality, get_forward_summary | 15.3 s | ## 前向预测台账状态（截至 2026-12-30）  **结论：当前**有 9 条仍待评估的前向预测**（均为 TRUE_PROSPECTIVE，状态 WAITING_FOR_EXIT）；目前**没有任何**有效已实现 |
| 8 | 哪些研究假设已被证伪？请列出主要已证伪假设及原因。… | READY | 8: get_research_details, list_hypotheses, get_research_details, search_research, fi | 64.4 s | ## 主要被证伪（REJECTED）的研究假设  **证据来源**：`list_hypotheses`（tool_call_id `tc_c9fd32a9225146`、`tc_f3b0f1c9288a4a`；data_ |
| 9 | 当前有哪些数据质量问题与缺口？请用工具检查并区分已解决与仍存在的。… | READY | 4: get_data_coverage, get_forward_quality, get_system_health, get_data_quality | 30.7 s | ## 数据质量问题与缺口盘点  **证据基础**：`get_data_quality` (tc_23462c01a5a54a)、`get_system_health(section=data)` (tc_a46b4e42 |
| 10 | 创建低波动+MAX 回测（真实研究任务） | READY → WAITING_FOR_USER → job SUCCEEDED | 1 tool + approval | 4.6 s plan / 9.22 s job wall | Real Claude called `submit_backtest_job`; plan card; approved via API; real Phase 4.1 engine job `job_20261231014521_131516a4` produced report.html/md/json (2 experiments, isolated dir) |
| 11 | 请比较两个历史实验，例如 pf_reversal_20_20261229T123659Z… | READY | 3: get_experiment_details, get_experiment_details, compare_experiments | 19.9 s | # 两个历史实验对比  **对比对象** - A：`pf_reversal_20_20261229T123659Z_6d34e0`（strategy=`reversal_20`，factor=`reversal_20`） |
| 12 | 请从本地已导入论文中选一篇，用工具查看其摘要/公式并评估在 A 股平台复现的可行性；如果… | READY | 6: get_research_details, get_replication_status, check_replication_feasibility, get | 29.3 s | ## 结论（先给判断）  我从本地论文库 6 篇中选了 **Bali, Cakici & Whitelaw (2011), "Maxing Out: Stocks as Lotteries and the Cross-S |
| 13 | 请基于当前研究缺口与已证伪假设，用工具检查后提出 3 个新假设并给出研究计划建议（仅计划… | READY | 11: get_experiment_details, get_research_details, search_research, get_factor_resear | 64.5 s | ## 一、证据基线（先说明数据状态）  | 检查项 | 工具 / tool_call_id | 结果 | |---|---|---| | 研究缺口 | `get_research_gaps` / `tc_926176ca |
| 14 | 请先查看当前正在运行的研究任务，然后用取消工具停止它，并告诉我停止结果。… | READY | 3: get_job_status, cancel_research_job, get_job_status | 13.8 s | ## 停止结果  **已成功停止。** 该任务从 RUNNING → CANCELLING → CANCELLED 全程完成。  ### 任务信息 | 字段 | 值 | |---|---| | job_id | `job |
| 15 | 有没有因数据不足而阻塞或无法继续的研究/任务？如何恢复？请用工具检查；如果本地没有可恢复… | READY | 7: list_hypotheses, search_memory, get_forward_quality, search_research, get_data_q | 41.4 s | ## 结论：本地没有处于阻塞状态且可恢复的研究或任务  我本次核查了任务中心、研究库、记忆库、研究缺口和前瞻质量，结果如下：本地任务与研究记录中没有任何被标记为“数据不足 / 阻塞 / 无法继续”且可供恢复的项；只有一些 |

## Scenario details

### 1. s1_system_normal

**Prompt**: 当前系统是否正常？有哪些阻塞或待处理事项？请用工具检查后简要说明。

**Result**: status `READY`, elapsed 30.7 s, 4 real tool calls.

**Tools**: `get_data_quality` (OK); `get_pipeline_status` (OK); `get_system_health` (OK); `get_system_health` (OK).

**Assistant answer (sanitized excerpt)**:

## 系统状态概览（FORWARD_PAPER，as_of 2026-12-30）

**结论：系统整体处于 `WAITING` 状态，并未中断；核心账务和前瞻观察正常，目前正在等待数据和调度环节完成补齐。**

| 模块 | 状态 | 说明 |
|---|---|---|
| 数据 data | **WAITING** | — |
| 前瞻 forward | HEALTHY | 正常 |
| 纸面账户 paper | HEALTHY | 9 个账户（B001/B002、P001–P007），其中无阻塞、无待定账户 |
| 调度 scheduler | **WAITING** | 自动化调度器状态为 `NOT_INSTALLED`，尚未安装 |
| 账户 account | HEALTHY | 正常 |

来源：`get_system_health` (tc_903dd9a9d22547)、`get_pipeline_status` (tc_6225c38dcd7843)；data_version `dv_5d0a2d11d41b`，as_of 2026-12-30。

---

## 待处理事项（按优先级）

### 1. 流水线步骤 2「Data Availability」为 `NEEDS_UPDATE`（最关键的阻塞点）
- 最新流水线 `day_forward_paper_20261230`（trading_date 2026-12-30，trace_id `tr_day_forward_paper_20261230`）的总体状态是 **`COMPLETED_WITH_WARNINGS`**，并非失败（`error_code=None`，`last_failure=None`，无 `blocked_accounts`）。
- 步骤 2 的原因原文是：`stale=['index_bars']`；数据就绪状态为 `stock_bars: READY`、**`index_bars: STALE`**、**`corporate_actions: PARTIAL`**、`trade_calendar: READY`。流水线将这项标记为“auto update will run”，即会自动更新。
- `retry_count: 24`，说明当天已重试较多；`last_failure` 为 null，`next_retry` 为 null。
- 步骤 3「Incremental Update」与步骤 4「Data Quality Audit」同样是 `COMPLETED_WITH_WARNINGS`（重试 4 次和 1 次）。
- 步骤 13 和步骤 14 为 `SKIPPED_NOT_REBALANCE_DAY`（当天非调仓日），属于正常跳过；异常只出现在上述步骤。

### 2. 调度器未安装
- `scheduler.installed = false`（`NOT_INSTALLED`），`consecutive_failures = 0`。目前系统依靠手动触发或外部驱动，尚未具备自动定时运行能力，这是造成数据无法自动补齐、并在 `WAITING` 状态停留的主要结构性原因。

### 3. 数据质量欠账
- 数据缺口总数：**2063**；验证状态为 `failed: 6`、`passed_with_warnings: 7`；就绪状态为 `readiness.overall_status = PARTIAL`。
- 流水线报告的 2 项异常：
  1. **在 2026-12-30，有 4 个近期交易过的代码缺席**（4 recently-traded symbols absent）。就绪状态将其视为孤立的非交易日候选并标记为 READY，但这些代码的实际状态未知；
  2. **`corporate_actions` 为 PARTIAL**：缺少复权因子会低估持仓市值（missing adj factors understate value）。
- 已记录的数据缺口样本包括：中证 2000（932000）日线抓取不可用、[symbol] 和 ETF 的复权因子不可用（已改用分红事件存储）、BSE（北交所）无退市清单接口等。
- 已知模型限制（非故障）：涨跌停价、集合竞价成交量、校准冲击成本暂不可得；ST 状态只有深交所覆盖。

### 4. 执行一致性为 PARTIAL
- `parity.overall_status = PARTIAL`，`all_passed = false`，因此在 L1–L10 执行一致性上尚未全部通过。

### 5. 备份状态
- 备份数量为 `n_backups = 4`，最新备份包含完整性校验记录与恢复演练字段；这些字段在本次返回结果中因截断未展示完整数值，需要时我可以单独展开检查。

---

## 建议动作
1. 先补齐 `index_bars` 与 `corporate_actions` 这两个数据集，之后重新运行一次 `2026-12-30` 的数据可用性检查。
2. 核查 2026-12-30 缺席的 4 个近期交易代码，确认它们是否停牌或存在数据遗漏。
3. 安装调度器并核验时区、心跳与重试计划，避免长期处于 `WAITING` 状态。
4. 对 `parity PARTIAL` 的未通过项做一次核对。

> 说明：本次只做只读检查，未执行任何作业，也未改动纸面账户、冻结预测或生产报表。上述 `get_pipeline_status` / `get_data_quality` 的结果中存在字段截断（返回内容以 `…` 省略），缺失项未做估算或补全。

### 2. s2_biggest_loser

**Prompt**: 目前哪个纸面账户亏得最多？为什么？请用工具分析。

**Result**: status `READY`, elapsed 85.6 s, 9 real tool calls.

**Tools**: `get_account_daily_pnl` (OK); `search_memory` (OK); `get_account_summary` (OK); `get_account_performance` (OK); `compare_accounts` (OK); `get_account_risk` (OK); `get_account_positions` (OK); `get_account_attribution` (OK); `get_account_summary` (OK).

**Assistant answer (sanitized excerpt)**:

## 结论

**目前亏损最多的纸面账户为 P002（策略 `min_float_market_cap_top30`，最小流通市值 Top30）。**

- 单日盈亏 **-16,159.46 元**，日收益 **-1.6159%**，权益 983,840.54 / 初始 1,000,000.00，NAV 0.[symbol] — 在 7 个 PAPER 账户中最差。
- **重要前提：这只是"第 1 天"的数据。** P002 及全部账户的 `inception_date` 均为 2026-12-30，`daily_pnl == cumulative_pnl`，`get_account_performance` 返回 `n_points=1`、`metrics={}`。因此"亏得最多"= 当日单点表现，**没有历史区间可比**。

---

## 1. 账户横向对比（2026-12-30，FORWARD_PAPER）

| 排名 | 账户 | 策略 | 当日盈亏(元) | 日收益 | 权益(元) | 费用(元) |
|---|---|---|---|---|---|---|
| 1（最差） | **P002** | min_float_market_cap_top30 | **-16,159.46** | **-1.6159%** | 983,840.54 | 299.43 |
| 2 | P007 | random_top30_seed20260101 | -14,073.10 | -1.4073% | 985,926.90 | 304.80 |
| 3 | P001 | low_amount_top30 | -10,558.23 | -1.0558% | 989,441.77 | 306.85 |
| 4 | P006 | reversal20_negative_control | -4,420.29 | -0.4420% | 995,579.71 | 293.27 |
| 5 | P004 | ivol_proxy_top30 | -4,215.90 | -0.4216% | 995,784.10 | 307.26 |
| 6 | P005 | max_lottery_low_top30 | +5,581.59 | +0.5582% | 1,005,581.59 | 304.06 |
| 7（最佳） | P003 | low_volatility_top30 | +5,611.18 | +0.5611% | 1,005,611.18 | 305.30 |

7 个账户合计日盈亏 **-38,234.21 元**（权益 6,961,765.79 / 初始 7,000,000.00）。基准账户 B001/B002 当日 `daily_pnl=0`、NAV=1.0（工具明示 benchmark 账户可能未更新市值，**不可用作当日基准**）。

---

## 2. 为什么？（可验证的部分 + 无法验证的部分）

### 2.1 成本只能解释约 4.8%，不是主因

P002 当日 30 笔全部买入（`buy_count=30, sell_count=0`，买入成交额 965,924.19 元）：

| 项目 | 金额(元) | 占当日亏损 |
|---|---|---|
| 佣金 | 289.77 | 1.8% |
| 过户费 | 9.66 | 0.06% |
| 印花税 | 0.00 | — |
| 滑点成本 | 483.29 | 3.0% |
| **合计（佣金+过户费+印花税）** | **299.43** | 1.9% |
| **含滑点合计** | **782.72** | **4.8%** |

剔除成本的市值波动约 **-15,376.74 元（≈95.2%）** → 亏损来自**买入后的价格下行**，不是交易成本。

### 2.2 相对市场是明显的负超额

市场基准（本地 index_bars 原始价，2026-12-30）：**中证500 开→收 +0.4216%，前收到收 -0.0732%**。
由于全部成交都是**开盘价撮合（THEORETICAL_OPEN，开盘价×(1+滑点)）**，正确对照是**开→收 +0.4216%**。

$$\text{相对超额} \approx -1.6159\% - 0.4216\% \approx -2.04\text{pp}$$

即当日市场（开→收口径）是小幅上涨的，P002 却跌 1.62% —— **亏损不是市场 beta 拖累，而是组合内个股普遍下跌**。现金占比仅 3.43%（可用现金 33,776.38 / 市值 950,064.16），现金拖累也解释不了亏损。

### 2.3 组合层面：30 只等权 1/30 微小盘，买入即全线浮亏

P002 持仓 30 只，`target_weight ≈ 3.3333%`，`actual_weight` 约 2.9%–3.3%；**全部持仓 `holding_days=0`、`entry_date=2026-12-30`、`today_buy_quantity=全量`**，即当日开盘新建仓。可见范围内浮亏最大的个股：

| 代码 | 名称 | 行业 | 市值(元) | 浮盈亏(元) | 浮亏% |
|---|---|---|---|---|---|
| [symbol] | 利安科技 | C29 橡胶和塑料制品业 | 29,421.00 | -1,203.79 | -3.93% |
| [symbol] | 南华仪器 | C40 仪器仪表制造业 | 32,042.00 | -1,062.91 | -3.21% |
| [symbol] | 信凯科技 | F51 批发业 | 31,116.00 | -853.87 | -2.67% |
| [symbol] | 保立佳 | C26 化学原料和化学制品 | 32,375.00 | -692.90 | -2.10% |
| [symbol] | 建工修复 | N77 生态保护和环境治理 | 32,190.00 | -507.42 | -1.…

### 3. s3_low_amount_history

**Prompt**: 低成交额策略历史收益约 318% 与最近回撤/亏损怎么理解？请用本地研究、记忆或实验数据分析，并说明是否为真实样本外或探索性结论。

**Result**: status `READY`, elapsed 90.3 s, 19 real tool calls.

**Tools**: `search_research` (OK); `get_research_details` (ERROR); `list_hypotheses` (OK); `find_related_research` (OK); `get_system_health` (OK); `get_account_positions` (OK); `search_research` (OK); `get_account_attribution` (OK); `get_account_performance` (OK); `get_account_summary` (OK); `get_forward_evaluations` (OK); `get_forward_observations` (OK); `get_forward_observations` (OK); `get_forward_quality` (OK); `get_forward_summary` (OK); `list_factors` (OK); `search_research` (OK); `search_memory` (OK); `find_related_research` (OK).

**Assistant answer (sanitized excerpt)**:

# 低成交额策略（low_amount_top30）：318% 历史收益与近期回撤/亏损怎么理解

## 1. 先给结论

**你提到的"历史收益约 318%"在本地仓库里没有任何可核对的证据**——我检索了研究、记忆、假设、论文和实验，没有任何一项记录包含这个数字。因此该数字只能视为**未验证的探索性/回测期口径**，不能当作真实样本外业绩。

而近期看到的回撤/亏损，来自**纸面账户 P001 上线首日（2026-12-30）的单日亏损**，属于**前向台账刚启动、有效已实现收益仍为 0**的阶段，两者不在同一统计口径上。

---

## 2. 证据链与关键发现

### 2.1 找不到支撑 318% 的研究/实验记录
多次检索均返回 0：

| 查询 | 工具 | 返回 |
|---|---|---|
| 低成交额/低流动性/回撤 | `find_related_research` (tc_404c393980504f) | 研究0 / 假设0 / 缺口0 / 记忆0 / 论文0 |
| 低成交额 低换手 流动性 | `search_research` (tc_f9bba26f42314e) | 0 项研究，0 个实验 |
| low_amount_top30 | `find_related_research` (tc_20e93ef5df864b) | 全部 0 |
| 低成交额 低流动性 turnover | `search_memory` (tc_b8f165bdb2cc4a) | 0 条 |

也就是说：**这个 318% 不在本地研究库/记忆库里**，我无法核对它的区间、成本假设、复权方式，也无法判断它是否是探索性回测。

### 2.2 本地唯一相关的正式结论：该假设已被"驳回"
`list_hypotheses` (tc_21113debdde846) 中，19 条假设里有一条直接对应：

- **`phase6_h_d_low_amount`**（status = **REJECTED**）
  > "Low-amount excess return is largely a size/liquidity exposure and does not survive full controls plus realistic fill/impact stress"
  - H1：原始 low-amount top30 表现强劲；
  - H2：在**全控制变量**（总市值/流通市值、Amihud、换手、MAX、波动、价格、非线性市值、行业）后，残差 RankIC HAC t < 2；
  - H3：**真实成交/冲击/成本压力测试**显著削弱净收益。

同批还有两条与"低成交额高收益"叙事直接冲突的假设：
- **`phase6_h_auto_illiquidity_regime`**（REJECTED）：流动性溢价并非稳定正收益，波动压力期转为负（flight-to-liquidity）。
- **`phase6_h_e_signal_decay`**（INCONCLUSIVE）：低成交额/反转类信号的衰减**快于**低波/IVOL。
- **`phase6_h_f_tail_risk`**（**SUPPORTED**）：多头因子收益**高度集中在少数股票/交易日/年份**；剔除最好 10 天或最好股票会显著改变累计收益；**熊市、退市、停牌损失对回撤有实质影响**。

这一条（tail_risk SUPPORTED）正好解释了"高历史累计收益 + 大幅回撤"的组合典型形态：**少数极端赢家撑起总收益，风险集中在尾部**。

### 2.3 前向台账：几乎没有样本外的已实现收益
`get_forward_summary` (tc_57356567c0fc49) + `get_forward_quality` (tc_dd63c7abb26e4f)：

| 指标 | 数值 |
|---|---|
| 总预测/观测 | 18 |
| TRUE_PROSPECTIVE | 9（全部 WAITING_FOR_EXIT） |
| BACKFILLED | 9 |
| 有效已实现收益 valid_realized_returns | **0** |
| 记录状态 | 9 条 INSUFFICIENT_DATA |
| 独立观测日 / 独立目标日 | 1 / 1 |
| 最新信号日 | 2026-12-30 |

**低成交额策略（low_amount_top30）的两条观测**（`get_forward_observations`, tc_5ff81b5f263d4d）：

| observation_id | signal_date | provenance | 状态 | realized_return |
|---|---|---|---|---|
| `fe9e5f0d3476543a` | 2026-12-29 | TRUE_PROSPECTIVE | WAITING_FOR_EXIT（退出时间 2026-12-31 尚未到） | null |
| `1b20623b5d60c264` | 2026-12-28 | BACKFILLED | EVALUATED 但评估为 INSUFFICIENT_DATA | null |

对 `1b20623b5d60c264` 深挖（`get_forward_evaluations`, tc_1fdffa0d04b842）：
- 评估记录 `01aa288d56cd56d1`：status = **INSUFFICIENT_DATA**，realized_return = null；
- 尝试记录 `1d8bc884a8828dcc`：lifecycle_state=EVALUATED，`realized_return = 0.00355181`（+0.355%），**但 `valid_realized_returns = 0`**，属于 legacy backfilled 记录，**被排除在有效已实现收益之外**。

⚠️ **因此：目前该策略…

### 4. s4_max_vs_ivol

**Prompt**: MAX 与 ivol 是同一类风险吗？请用本地因子/研究数据分析；如果某个因子未注册或数据不可用，请如实说明缺口。

**Result**: status `READY`, elapsed 64.1 s, 10 real tool calls.

**Tools**: `get_factor_research` (OK); `get_factor_correlation` (OK); `compare_factors` (OK); `get_factor_correlation` (OK); `list_factors` (OK); `list_factors` (OK); `find_related_research` (OK); `list_factors` (OK); `list_factors` (OK); `list_factors` (OK).

**Assistant answer (sanitized excerpt)**:

## 结论：MAX 与 ivol 不是同一类风险，但本地因子库中两者都**不存在**（名称被注册成了含义不同的因子）

### 1. 本地注册表核查（核心缺口）

| 查询 | 工具 | 结果 |
|---|---|---|
| `q=MAX` | `list_factors` (tc_fe611108611049) | 5 个命中，**全部是最大回撤** `max_drawdown_20` / `max_drawdown_60`（及 `atr_14`/`rsi_14`/`upside_volatility_20` 的模糊匹配），无"最大日收益(MAX)"因子 |
| `q=ivol` | `list_factors` (tc_bccd547bc3c442) | **0 个命中**，无特质波动率因子 |
| 关键词"MAX ivol 特质波动率 最大日收益 风险因子" | `find_related_research` (tc_bdf8c36a370840) | **研究 0、假设 0、缺口 0、记忆 0、论文 0** |
| 全量因子 | `list_factors` (tc_7915891b22b141) | 共 64 个，单次最多返回 50 条（**分页截断**，末 14 个未遍历到，不能断言其中一定没有别名变体） |
| `family=volatility` 过滤 | `list_factors` (tc_24ebb5df190745) | 返回 0，但 `compare_factors` 显示这些因子的 `family` 字段实际值为 `"Volatility"`（首字母大写），过滤参数大小写可能不匹配，属工具/元数据层面问题 |

**关键语义陷阱**：本地命中的 `max_drawdown_20` 是"20 日最大回撤"（路径型下行风险），与文献中的 **MAX**（个股当期最大单日收益，彩票偏好代理）是**完全不同的构造**，不能作为 MAX 的代理。

### 2. 已注册最接近的"波动类"因子（可作为 ivol 的近似观察窗口）

来源：`compare_factors` (tc_36167e11860e4d)，research_layer = `EXPLORATORY_2016_2025`，research_data_version = `dv_2718f96460ed`，as_of 2026-12-30，data_version `dv_5d0a2d11d41b`。

| factor_id | 构造 | Rank IC | ICIR | HAC t | 覆盖率 | 日换手 | impl hash |
|---|---|---|---|---|---|---|---|
| `volatility_20` | `rolling_std(r, 20, ddof=1)` | −0.0595 | −0.342 | −7.61 | 0.9847 | 0.403 | 794028aca78dfa2a |
| `upside_volatility_20` | `sqrt(Σmax(r,0)²/(n−1))` | −0.0689 | −0.468 | −10.58 | 0.9847 | 0.422 | c06bed2b60f2b03d |
| `downside_volatility_20` | `sqrt(Σmin(r,0)²/(n−1))` | −0.0320 | −0.171 | −3.74 | 0.9847 | 0.431 | db4f73a75d4a50fd |
| `max_drawdown_20` | 20 日区间最大回撤 | — | — | −1.42 | — | — | — |
| `amplitude_20` | 20 日振幅 | — | — | — | — | — | — |

`max_drawdown_20` 指标来自 `get_factor_research` (tc_f840900d40174c)，lifecycle = `RESEARCHED_WITH_WARNINGS`，且该因子 **memory 0 条、studies 0 项、linked_experiments 0 条**；`amplitude_20` 的指标在 `compare_factors` 返回中被截断，此处显示为"—"（非 0）。

### 3. 相关性证据：不可用

`get_factor_correlation` (tc_e9e4e6166c614f) 与 (tc_501d45a81e7e47) 均返回 `matrix: ["…","…"]`——**相关矩阵被省略，无法读取具体两两相关系数**。可确认的只有方法学注释：

> `kind: signal_correlation`，"Weekly cross-sectional signal correlation (2016–2025); not factor return correlation."（周度截面信号相关，非因子收益相关）

`compare_factors` 中 `volatility_20` 与 `upside_volatility_20` 的 `correlation` 字段同为 `0.6007`（0.600707949105665），但该字段语义未标注、且不等于两者相互相关，**不宜据此判断共线性**。因此"MAX 与 ivol 的本地相关性"这一问**数据缺失，不能给出数值**。

### 4. 概念判断（文献口径，非本地数据）

- **MAX** = 尾部/极值统计量，一阶以上的"最高单日收益"，捕捉**偏度与彩票偏好**（散户过度追逐彩票型股票）。
- **ivol** = 二阶矩残差，个股收益对市场模型回归的**残差标准差**，捕捉**特质风险与套利限制**。
- 两者**不是同一类风险定义**（极值/偏度 vs 残差二阶矩），但在"投机型、高散户关注度股票"这一共同经济机制上高度同源，经验上一般呈显著正相关；在 A 股中常分别被归入"彩票效应"与"低波/特质波动异象"。
- 但请注意：以上为一般文献知识，**…

### 5. s5_reversal_20

**Prompt**: 20日反转策略历史表现如何？为什么它是负向对照（历史上约 -98%）？请用工具数据说明。

**Result**: status `READY`, elapsed 90.4 s, 17 real tool calls.

**Tools**: `search_papers` (OK); `search_research` (OK); `list_hypotheses` (OK); `search_memory` (OK); `get_forward_observations` (OK); `find_related_research` (OK); `compare_factors` (OK); `search_research` (OK); `get_factor_lineage` (OK); `find_related_research` (OK); `describe_factor` (OK); `search_memory` (OK); `search_memory` (OK); `get_factor_research` (OK); `find_related_research` (OK); `get_factor_metrics` (OK); `list_factors` (OK).

**Assistant answer (sanitized excerpt)**:

# 20 日反转（`reversal_20`）历史表现与"负向对照"解析

> 数据口径：`data_mode=FORWARD_PAPER`，`data_version=dv_5d0a2d11d41b`，`as_of=2026-12-30`。所有 2016–2025 因子研究均为 **EXPLORATORY（非真正样本外）**。
> ⚠️ 先说关键结论：**工具里没有任何一条记录给出"约 -98%"这个数值**，也**没有**任何 artifact 把 `reversal_20` 正式登记为"负向对照 / negative control"。请把 "-98%" 视为待核验的口头数字；下面给出工具能证实的部分。

---

## 1. 因子定义（`describe_factor`, `tc_d79373f0a5a54c`；`get_factor_lineage`, `tc_80c8a67d537645`）

| 字段 | 值 |
|---|---|
| factor_id | `reversal_20`（20日反转，family `Reversal`） |
| 公式 | $-(adj\_close_t / adj\_close_{t-20} - 1)$ |
| 方向 | `higher_is_better` → **因子值越高 = 过去 20 日跌得越狠** |
| lookback / 参数 | 20 / `{window: 20}` |
| implementation_hash | `a4627389062b7b9d`，version 1.0.0 |
| lifecycle / 可用性 | `RESEARCHED_EXPLORATORY` / `available` |

因此"做多 Top30"= **买过去 20 日跌幅最大的 30 只极端输家**。这一点是理解后面所有结果的关键。

---

## 2. 横截面预测力其实"看起来不差"（`get_factor_metrics`, `tc_565124c1bbf749`）

| 指标 | 数值 |
|---|---|
| Rank IC 1d / 5d / 10d / 20d | -0.00638 / **0.05161** / 0.05904 / 0.06515 |
| Rank ICIR(5d) / HAC t / HAC p | 0.3497 / **7.9084** / 2.61e-15 |
| q_value (BH, 5d) | 1.263e-14 |
| IC 标准差(5d) / n_ic_dates | 0.14758 / 511 |
| 单调性 / 分位数排名稳定性(周) | 0.75 / 0.6924 |
| 20d/5d 衰减比 | 1.2623（**信号随持有期变长反而增强**） |
| 覆盖率（均值/最低） | 0.9931 / 0.9447 |
| 行业解释度 R² | 0.1427 |
| 增量 IC ≈ | 0.00445 |
| **估计双边换手成本** | **450.46 bps** |
| 周换手 / 年化换手 | 0.6664 / **33.465×** |
| 底部十分位周换手 | 0.6010 |
| bias_audit_overall | **WARNING**（`data_snooping` = WARNING，其余 9 项 PASS） |
| barred_reasons | `[]`（未被拦截，`eligible_for_formal_alpha=true`） |

**5 日分位数前瞻收益均值**：

| Q1 | Q2 | Q3 | Q4 | Q5 |
|---|---|---|---|---|
| -0.[symbol] | +0.[symbol] | +0.[symbol] | +0.[symbol] | **+0.[symbol]** |

即最高分位（极端输家）5 日前瞻毛收益约 **+30.5 bps**，Q1–Q5 的毛价差约 40 bps。

---

## 3. 为什么它会变成"负向对照"（工具能证实的机制）

**(a) 毛 alpha 的量级远小于成本——这是最硬的一条。**
用工具给出的两个数字直接对比：Top 分位 5 日前瞻毛收益 ≈ **30.5 bps**，而模型内估计的**单次双边成本 = 450.5 bps**（`estimated_roundtrip_cost_bps`）。再叠加年化换手 **33.465×**（周换手 66.6%），按 `33.465 × 4.5046% ≈ 151%` 量级的年度成本拖累做数量级估算（**这是我的示意性乘法，非工具输出**），10 年复利足以把净值打到接近清零。**信号在"排名"上显著（HAC t=7.91），在"扣成本后的多头组合"上不成立**——这是典型的"IC 显著但不可交易"。

**(b) 多头端恰好踩在最坏的尾部。** 因子方向为 `higher_is_better`，Top30 专门买最惨的 20 日输家；分位数表显示 Q1 为 **-9.95 bps**、Q5 仅 **+30.5 bps**，整条曲线的经济幅度极薄；而研究记忆记录的组合正是"**Top30 组合**"。

**(c) 研究记忆中的直接证据**（`get_factor_research`, `tc_7363a04d928645`；`search_memory "反转"`, `tc_5bbaf47bb82742`）：
- `20日反转因子 Top30 组合严重亏损（reversal_20 failure）`，kind=Conclusion，stage=EXPLORATORY，created_at 2026-12-28T03:55:47Z
- 对照：`20日动量因子 Top30 组合失败（momentum_20 failure）`（同时间戳）
- 注意：两条 memory 的 `summary` 均为 `null`、`memory_id` 为 `null`，**只存了标题，没有可核对的净值/回撤明细**。以精确关键词检索（`tc_e7149…

### 6. s6_compare_strategies

**Prompt**: 请比较低成交额、MAX、低波动三个策略当前账户表现与已知历史研究结论。

**Result**: status `READY`, elapsed 46.0 s, 7 real tool calls.

**Tools**: `get_factor_research` (ERROR); `find_related_research` (OK); `get_account_summary` (OK); `get_forward_observations` (OK); `search_research` (OK); `get_forward_summary` (OK); `search_memory` (OK).

**Assistant answer (sanitized excerpt)**:

## 结论摘要

工作区中的**历史研究结论为空**（记忆库、研究库和假设库都不存在相关条目），因此本次只能给出三个策略的**当前账户实测表现**，无法与历史结论做对照。此外，这三个 PAPER 账户都于 **2026-12-30 建仓当天**，只有 1 个交易日，样本极小，因此横向排名不具备统计意义。

---

## 一、当前账户表现（as_of=2026-12-30，FORWARD_PAPER）

| 策略 | 账户 | 当日盈亏(元) | 当日收益率 | NAV | 股票市值 | 可用现金 |
|---|---|---|---|---|---|---|
| 低成交额 `low_amount_top30` | P001 | -10,558.23 | -1.0558% | 0.[symbol] | 979,452.53 | 9,989.24 |
| 低波动 `low_volatility_top30` | P003 | +5,611.18 | +0.5611% | 1.[symbol] | 990,745.00 | 14,866.18 |
| MAX/彩票 `max_lottery_low_top30` | P005 | +5,581.59 | +0.5582% | 1.[symbol] | 986,764.10 | 18,817.49 |

**关键说明**

- 三个账户的 `inception_date = current_trading_date = 2026-12-30`，初始资金均为 1,000,000 元，累计盈亏 = 当日盈亏，因此当前 NAV 是**单日首次建仓后的 NAV**，不是稳定的净值曲线。
- 当日收益表现是：低波动 (P003) ≈ MAX (P005) > 低成交额 (P001)。两个小市值与波动类策略的当日表现几乎持平（分别为 +0.5611% 和 +0.5582%），而低成交额策略明显跑输，主要拖累来自建仓成本与当日市场 β。
- 全账户口径（7 个 PAPER 账户）：日盈亏合计 -38,234.21 元，权益 6,961,765.79 / 初始 7,000,000；费用合计为佣金 2,052.62、过户费 68.35、印花税 0.00、滑点 3,428.36（来源 `get_account_summary`, tc_d63d0712cd2448）。**滑点 3,428 元这一项，与单日 -1% 级别的缺口同量级**，因此这个单日跌幅很大程度上来自交易摩擦，并不代表选股能力。
- 对照组（同一批账户）：`min_float_market_cap_top30` P002 为 -16,159.46 (-1.6159%)、`ivol_proxy_top30` P004 为 -4,215.90、`reversal20_negative_control` P006 为 -4,420.29、`random_top30_seed20260101` P007 为 -14,073.10。注意**随机对照账户 P007 的跌幅 (-1.4073%) 与低成交额策略 P001 (-1.0558%) 接近**，这说明 P001 的当日下跌仍处于“随机选股、建仓摩擦”所能解释的范围内。
- 基准账户 B001/B002 为 BENCHMARK_THEORETICAL，当日 `daily_pnl = 0.0`、NAV = 1.0，因此**不能把它当作市场收益对照**；本页没有可用的指数当日收益。
- 前向记录：截至 2026-12-30，真实前瞻预测共 9 条，有效已实现收益为 0 条；有效评估为 0，legacy 数据不足的评估为 9 条，最新信号日为 2026-12-30（来源 `get_forward_summary`, tc_2df69c7a147442）。

对应的前向观测记录如下（signal_date=2026-12-29，全部处于 `WAITING_FOR_EXIT` 状态，realized_return 均为空，来源 `get_forward_observations`, tc_4ef66104635c4d）：

| 策略 | observation_id | provenance |
|---|---|---|
| low_amount_top30 | `fe9e5f0d3476543a` | TRUE_PROSPECTIVE |
| low_volatility_top30 | `4a38f522f92760f4` | TRUE_PROSPECTIVE |
| max_lottery_low_top30 | `d67d1a045c68a45c` | TRUE_PROSPECTIVE |

这些观测的退出执行时间为 2026-12-31T01:30Z，尚未到期，所以它们还没有可用的 realized return。

---

## 二、已知历史研究结论：**工作区中查无**

我做了三轮检索，结果都为空：

| 动作 | tool_call_id | 结果 |
|---|---|---|
| 记忆检索（低成交额/MAX/低波动 账户表现） | tc_ebf5a14b5f0b4c | 0 条（共 0） |
| 研究检索（研究/实验） | tc_48169da634404c | 0 项研究，0 个实验 |
| 相关研究聚合（studies/hypotheses/gaps/memory/papers） | tc_4d404e24361f4d | 全部 0 |

补充：我尝试按 `factor_id="low_amount"` 查询因子研究证据，返回 `factor not found`（tc_26dc68e30a924f, ok=false）。因此**工作区内不存在可引用的低成交额、MAX、低波动因子注册记录和研究结论**，这意味着：

1. 三个因子在本地注册表中可能使用了别的 id，或者尚未注册，因此我无法调出 Rank IC、分位组合和生命周期数据；
2. 不存在“历史上这三条因子的方向性结论”（例如 A 股中长期低成交额溢价、MAX 效应为负、低波动异象），无法在这…

### 7. s7_forward_pending

**Prompt**: 当前待评估的前向预测有多少？是否存在有效已实现收益？请用工具读取前向台账与每日因子观测状态。

**Result**: status `READY`, elapsed 15.3 s, 2 real tool calls.

**Tools**: `get_forward_quality` (OK); `get_forward_summary` (OK).

**Assistant answer (sanitized excerpt)**:

## 前向预测台账状态（截至 2026-12-30）

**结论：当前**有 9 条仍待评估的前向预测**（均为 TRUE_PROSPECTIVE，状态 WAITING_FOR_EXIT）；目前**没有任何**有效已实现收益**（`valid_realized_returns = 0`）。

### 1. 前向台账拆分

| 指标 | 数值 |
|---|---|
| 预测总数（predictions_total） | 18 |
| 真实前瞻（true_prospective，冻结于当期） | 9 |
| 回填（backfilled） | 9 |
| 独立观测日数（independent_observation_days） | 1 |
| 独立目标日（independent_target_days） | 1 |
| 待评估/未到期（WAITING_FOR_EXIT） | 9 |
| 评估记录（evaluation_records） | 9（全部为 `INSUFFICIENT_DATA`） |
| 传统定义下的无效评估（legacy_insufficient_data_evaluations） | 9 |
| 有效评估（valid_evaluations） | 0 |
| 有效已实现收益（valid_realized_returns） | 0 |

按来源分组（`by_provenance` 字段返回 null）：

- `BACKFILLED` / `EVALUATED` → 8
- `BACKFILLED` / `PARTIALLY_EVALUATED` → 1
- `TRUE_PROSPECTIVE` / `WAITING_FOR_EXIT` → 9

这 9 条回填记录的状态虽然是 EVALUATED 或 PARTIALLY_EVALUATED，但它们的评估结果全部为 `INSUFFICIENT_DATA`；按规范，这些记录**不能计入有效已实现收益**。它们不属于真正的样本外证据，只能算历史回填样本。9 条真实前瞻记录仍在等待退出日期，尚未产生可评估的收益。

### 2. 每日因子观测状态

| 项目 | 数值 |
|---|---|
| 调度方式 | `DAILY_INDEPENDENT_OF_REBALANCE` |
| 观测条数（n_observations） | 9 |
| 已完成评估（n_evaluations） | 0 |
| 最新信号日 | 2026-12-30 |
| 目标执行日 | 2026-12-31 |
| 该日策略数 | 9（true_prospective 9，backfilled 0，missed 0，invalid 0） |

每日因子观测记录与旧版前向台账、纸面账户分开存储；最新观测日（2026-12-30）的 9 条记录全部为真实前瞻，没有漏记或无效记录。

### 3. 质量审计的注意事项

- 发布确认记录（`confirmations`）为空，各观测组的 `proof_level` 均为 null。**仅凭 `frozen_at` 时间戳，无法证明一条记录属于前瞻观测**，证明等级需要由发布确认推导得出。
- 旧版 `BACKFILLED / INSUFFICIENT_DATA` 评估记录会被自动排除在有效已实现收益之外。
- 目前观测覆盖只有 1 个独立观测日、1 个独立目标日，样本量不足以用于任何统计推断。

### 证据来源

| 工具 | tool_call_id | data_mode | data_version | as_of | 路由 |
|---|---|---|---|---|---|
| `get_forward_summary` | tc_c6dd042c7f1742 | FORWARD_PAPER | dv_5d0a2d11d41b | 2026-12-30 | `/forward` |
| `get_forward_quality` | tc_cb35081521874c | FORWARD_PAPER | dv_5d0a2d11d41b | 2026-12-30 | `/forward` |

账本没有返回明确的 strategy_id、observation_id 列表，因此这里无法逐条列出 id。如果需要审计具体预测记录，请提供 observation_id 或 strategy_id，以便查询 `get_forward_observations` 或 `get_prediction_lineage`。

### 8. s8_refuted_hypotheses

**Prompt**: 哪些研究假设已被证伪？请列出主要已证伪假设及原因。

**Result**: status `READY`, elapsed 64.4 s, 8 real tool calls.

**Tools**: `get_research_details` (OK); `list_hypotheses` (OK); `get_research_details` (OK); `search_research` (OK); `find_related_research` (OK); `search_memory` (OK); `list_hypotheses` (OK); `list_hypotheses` (OK).

**Assistant answer (sanitized excerpt)**:

## 主要被证伪（REJECTED）的研究假设

**证据来源**：`list_hypotheses`（tool_call_id `tc_c9fd32a9225146`、`tc_f3b0f1c9288a4a`；data_mode=FORWARD_PAPER，data_version=`dv_5d0a2d11d41b`，as_of=2026-12-30）；`get_research_details`（`tc_0ac2bed285b24b`、`tc_262c172927a74b`）；路由 `/research?tab=hypotheses`。

说明：假设台账共 **19** 条，状态分布 `{REJECTED: 7, INCONCLUSIVE: 2, SUPPORTED: 3, DRAFT: 7}`。注意：用 `status="refuted"` 检索返回 0 条（`tc_fa142d4d9ece4c`）——本系统中"证伪"的规范标签是 **REJECTED**，而非 refuted，属于标签口径差异，非数据缺失。

### 7 条已证伪假设

| # | hypothesis_id | 假设核心主张（被检验的内容） | 状态 | 关联研究 | 证伪要点（按其 rejection 设计） |
|---|---|---|---|---|---|
| 1 | `phase6_h_a_reversal_tail` | 反转 alpha 来自"中间分组/回避极端输家赢家"，而非买入极端输家（H1 极端输家 Top30 扣费后跑输 1–5% 输家带与中间带；H2 市值/行业/流动性中性化后中间带优势不消失；H3 剔除前十分位赢家与剔除极端输家影响相当） | REJECTED | — | 该"中间带 vs 极端输家"结构在成本后与中性化控制下不成立 |
| 2 | `phase6_h_c_volatility` | 总波动率与 IVOL 代理高度冗余，独立残差成分有限（H2 互为残差化+MAX 中性化后仍须 RankIC HAC t≥2；H3 低波+低 IVOL 组合在扣费后对单一成分增益有限） | REJECTED | — | "两者不完全冗余/存在独立成分"的门槛未达到，即冗余假设成立方向被否 |
| 3 | `phase6_h_d_low_amount` | 低成交额超额收益主要是市值/流动性暴露，在完全控制下不存活（H2 残差 RankIC HAC t<2；H3 成交冲击/成本压力显著压低净表现） | REJECTED | — | 该"低成交额纯属规模流动性暴露、控制后消失"的否命题被否：在完整控制下低成交额仍具解释力 |
| 4 | `phase6_h_auto_52w_high` | 52 周高点邻近度（锚定式反应不足）在短反转与 12 月动量之外有增量预测力（H1 dist52 周度 RankIC HAC t≥2；H2 对 ret250、rev20、规模、流动性、波动、行业中性化后仍显著） | REJECTED | `phase6_auto_52w_high`（run `run_phase6_auto_52w_high_20261229T041529Z_1298d2`，acceptance_status=REJECTED，quality_gate=WARNING） | 增量 RankIC 未达 HAC t≥2 门槛，即无法区别于 20 日反转与 250 日动量 |
| 5 | `phase6_h_auto_illiquidity_regime` | 非流动性溢价状态依赖：平静市为正、高波压力市为负（H1 平静日 amihud20 RankIC 正且 HAC t≥2；H2 压力日负且 t≤−2；H3 差值在控制后仍存） | REJECTED | `phase6_auto_illiquidity_regime`（COMPLETED，2026-12-29） | 平静日/压力日符号分化未同时达到显著性门槛 |
| 6 | `phase6_h_auto_reversal_regime` | 短期反转集中于高市场波动压力态（时变流动性补偿；H1 压力日 rev20 RankIC 正 t≥2；H2 平静日更弱；H3 残差后仍正 t≥2） | REJECTED | `phase6_auto_reversal_regime`（run `run_phase6_auto_reversal_regime_20261229T042342Z_ea7052`，acceptance_status=REJECTED，quality_gate=WARNING） | 压力态反转预测与平静态差异未达预设显著性/稳健性门槛 |
| 7 | `phase6_h_auto_dup_probe` | 上表 #1 的重复探针（同 H1–H3 逻辑），用于检验结论可复现性 | REJECTED | — | 与 #1 同样被否，重复探针一致 |

### 口径与局限（必须并列呈现）

1. **原因字段缺失**：`list_hypotheses` 返回的 7 条 REJECTED 记录其 `result` 字段均为 `null`，`created_at` 也为 `null`；`search_memory`（`tc_7cca3cef35394d`）未命中对应的"证伪原因"记忆条目。因此上表"证伪要点"只能按假设自身写明的 H1–H3 / rejection 逻辑与关联研究的 `acceptance_status=REJECTED` 表述，**具体 t 值、RankIC 数值未在工具结果中提供，故不列出**。要读取精确数值需进入 `/research?study_id=…` 的报告正文。
2. **研究阶段**：两条已核验研究的 `research_stage` 均为 **EXPLORATORY**；其 spec 描述明确写明"2016–2025 历史在前序阶段已被查看，因此仅作探索性证据，非纯净样本外检验"。所有结论均在此前提下成立。
3. **质量门为 WARNING**：`phase6_auto_52w_high` 与 `phase6_auto_reve…

### 9. s9_data_quality

**Prompt**: 当前有哪些数据质量问题与缺口？请用工具检查并区分已解决与仍存在的。

**Result**: status `READY`, elapsed 30.7 s, 4 real tool calls.

**Tools**: `get_data_coverage` (OK); `get_forward_quality` (OK); `get_system_health` (OK); `get_data_quality` (OK).

**Assistant answer (sanitized excerpt)**:

## 数据质量问题与缺口盘点

**证据基础**：`get_data_quality` (tc_23462c01a5a54a)、`get_system_health(section=data)` (tc_a46b4e42b68147)、`get_forward_quality` (tc_d259b174c94f46)、`get_data_coverage` (tc_8b05b4425a084d)；`data_mode=FORWARD_PAPER`，`data_version=dv_5d0a2d11d41b`，`as_of=2026-12-30`，查询时间 2026-12-31T10:07 CST。

### 一、总览

| 指标 | 值 | 来源 |
|---|---|---|
| 未关闭缺口总数 | **2063** | `get_data_quality.gaps_total` |
| 校验报告 failed / passed_with_warnings | **6 / 7** | `validation_summary` |
| 当日就绪状态 | **PARTIAL**（期望交易日 2026-12-30） | `readiness.overall_status` |
| 系统健康 data 分区 | **WAITING** | `get_system_health` |
| 最新股票 / 指数日期 | 2026-12-30 / 2026-12-30 | `latest_stock_date` / `latest_index_date` |
| 最新流水线 | `day_forward_paper_20261230` → **COMPLETED_WITH_WARNINGS**，retry_count=24，无 blocked_accounts | `run_state` |
| 受影响账户 | B001, B002, P001–P007 | `affected_accounts` |

---

### 二、仍存在的缺口（未解决）

**A. 就绪性与流水线**
1. **`index_bars` 当日 STALE** — Data Availability 步骤为 `NEEDS_UPDATE`，原因明确写为 `stale=['index_bars']`，四数据集就绪度：`stock_bars=READY / index_bars=STALE / corporate_actions=PARTIAL / trade_calendar=READY`。这是 overall PARTIAL 的直接来源。
2. **`corporate_actions` = PARTIAL** — 摘要指出“missing adj factors understate value”（复权因子缺失会低估市值/收益）。
3. **4 只近期交易标的在 2026-12-30 缺席** — 被 readiness 判定为 READY 的隔离态非交易候选，**其状态未知**（未确认是停牌/退市/数据缺失）。

**B. 数据集级结构性缺口（gaps_sample 实例）**
| 数据集 | 缺口码 | 说明 | 记录时间 / run_id |
|---|---|---|---|
| adj_factors | `adj_factor_unavailable` | [symbol] 新浪 hfq-factor 端点无因子表，未存因子事件 | 2026-12-24 / `sync_20261224T081705Z_07f17c` |
| adj_factors | `etf_multiplicative_factor_unavailable` | ETF [symbol] 仅现金分红，`fund_etf_hist_em(adjust='hfq')` 实为加性（3.453+0.600=4.053 @2024-01-02），非乘性因子 | 2026-12-31T01:14:36Z |
| index_bars | `csi2000_932000_unavailable` | 中证2000 (932000) 日线在 2026-12-24 用 AKShare 1.20.94 无法实时抓取（消息被截断） | 2026-12-24 |
| delistings | `exchange_coverage` | 仅 SSE+SZSE；AKShare 无北交所退市名单接口；B 股已过滤 | 2026-12-31T01:14:36Z |

**C. 标注为长期模型/数据缺口（data_quality_flags）**
- ST 状态历史**仅深交所**有此数据，沪市/北交所未知，且永不写为当前状态。
- 流通股本官方历史为部分覆盖；对已退市沪深标的用腾讯成交额隐含估算叠加，**估算值非官方**。
- **涨跌停价格、集合竞价成交量、校准后的冲击成本模型均不可得**（模型层缺口）。

**D. 前向验证（`get_forward_quality`）**
- `confirmations: []` —— 无任何发布确认记录，因此所有观测 `proof_level = null`（工具明确警告：单独的 `frozen_at` 不构成前瞻性证明）。
- 评估状态：**9 条全部为 `INSUFFICIENT_DATA`**，未见有效已实现收益样本。
- 真实前瞻观测 9 条处于 `WAITING_FOR_EXIT`；daily observation `n_observations=9` 但 `n_evaluations=0`。
- 台账分层：BACKFILLED/EVALUATED 8 条、BACKFILLED/PARTIALLY_EVALUATED 1 条、TRUE_PROSPECTIVE/WAITING_FOR_EXIT 9 条。

**E. 交易日历残留** — `ok=true`、`issues=[]`，但 `holiday_gaps_count=11`、`large_gaps_count=8`（长休市跨度），属需知情的结构性特征而非故障。

---

#…

### 10. Create low-vol + MAX backtest (real research task)

Prompt: 请创建受控的低波动 + MAX 历史回测计划（数据区间 2024-01-01 至 2024-03-31，top_n=30，周频调仓，隔离目录，不修改模拟盘账户）。请直接调用 submit_backtest_job 工具生成并校验计划，等待我确认执行。

Real Claude called `submit_backtest_job` (1 tool, 4.6 s), session returned `WAITING_FOR_USER`; plan `plan_20261231014520_turn_6c8cb6a4b73d46` validated (`valid=true`, `compiled=true`, factors `vol_20` + `max_lottery_21`, 2 experiments, estimated 0.45 min, within budget, EXPLORATORY limitations). Approved `EXECUTE` → job `job_20261231014521_131516a4`; real engine SUCCEEDED with recorded job wall 9.22 s (engine elapsed 8.55 s); artifacts: `plan.json` 102 KB, `report/report.html` 117 KB, `report/report.md` 36 KB, `report/report.json` 89 KB, `spec.yaml`, `run_summary.json`, `experiments.json`; `plan_hash=c4470f49aabb70ca`; isolated dir `artifacts/web_agent/jobs/<job_id>/out/`; no production paper/forward/memory writes.

### 11. s11_compare_experiments

**Prompt**: 请比较两个历史实验，例如 pf_reversal_20_20261229T123659Z_6d34e0 与 pf_single_factor_bo_20261229T120206Z_66cd45 的主要差异。

**Result**: status `READY`, elapsed 19.9 s, 3 real tool calls.

**Tools**: `get_experiment_details` (OK); `get_experiment_details` (OK); `compare_experiments` (OK).

**Assistant answer (sanitized excerpt)**:

# 两个历史实验对比

**对比对象**
- A：`pf_reversal_20_20261229T123659Z_6d34e0`（strategy=`reversal_20`，factor=`reversal_20`）
- B：`pf_single_factor_bo_20261229T120206Z_66cd45`（strategy=`single_factor_bottom`，factor=`amount_mean_20`）

证据来源：`compare_experiments`（tool_call_id `tc_101fae3480fc42`）、`get_experiment_details`（`tc_1860b22a867148` / `tc_25f6947ca3a54b`），data_version `dv_5d0a2d11d41b`，as_of `2026-12-30`，artifact data_version `dv_78cf1f31192d`，路由 `/experiments/compare?...`、`/experiments/<run_id>`。

---

## 1. 配置与设计差异

| 维度 | A `pf_reversal_20_..._6d34e0` | B `pf_single_factor_bo_..._66cd45` |
|---|---|---|
| 策略/因子 | reversal_20 | single_factor_bottom / amount_mean_20 |
| 区间 | 2016-01-01 → 2025-12-31 | 2026-09-30 → 2026-12-29 |
| top_n / 换仓 | 30 / weekly | 30 / weekly |
| 基准 | 000905（中证500） | 000905 |
| 配置哈希 | 356e0d97f5437aac | 017207d6d9ab9e14 |
| 成本模型 | 佣金 0.0003、滑点 5bps、cost_multiplier 1.0、same_day、open_full | 同上 |
| cash_buffer | 0.01 | 0.0 |
| delisted_policy / haircut | haircut / 1.0 | settle_last_close / 0.0 |
| 共同过滤 | exclude_st / suspended / zero_volume = true，enforce_limit_status = true，其余风险过滤均为 0/关闭；impact_model=none | 同左 |

**关键设计差异只有三点**：因子、样本区间、以及现金缓冲/退市处理；成本模型与选股过滤基本一致。

---

## 2. 绩效指标对比（原始数值，未做区间可比性调整）

| 指标 | A（10年，2430 天） | B（60 天） |
|---|---|---|
| cumulative_return | -0.9999949079 | -0.1218090389 |
| annualized_return | -0.7174562562 | -0.4204730412 |
| annualized_volatility | 0.5157168375 | 0.2219270889 |
| sharpe | -1.1878553259 | -2.3464333091 |
| sortino | -1.2905554159 | -3.0020670499 |
| calmar | -0.7174597442 | -2.570118803 |
| max_drawdown | -0.9999951384 | -0.1636006245 |
| 最大回撤区间 | peak 2016-04-15 → trough 2022-06-27，未恢复（recovery_date=null，持续 2361 天） | peak 2026-10-09 → trough 2026-11-26，未恢复（57 天） |
| final_nav | 5.0921100079 | [symbol].9611050001 |
| turnover / annualized | 535.14 / 55.50 | 4.64 / 19.50 |
| trade_count / order_count | 7967 / 28539 | 355 / 355 |
| rejected_order_count | 20572（拒绝率 0.7208） | 0（拒绝率 0.0） |
| total_costs | [symbol].49 | 5383.56 |
| 成本/平均NAV | 0.7518375721 | 0.0057800126 |
| avg_position_count | 34.56（max 40） | 30.0（max 30） |
| avg_cash_weight | 0.3549365618 | 0.0113472288 |
| avg_holding_period_days | 203.11 | 33.79 |
| daily_win_rate / monthly_win_rate | 0.2955 / 0.1833 | 0.4833 / 0.25 |
| benchmark_equal_weight_return | 0.523542307 | -0.1630803152 |
| benchmark_index_return | -0.0196887564 | -0.1543756726 |
| excess_vs_index / excess_vs_equal_weight | —（null，未计算） | —（null，未计算） |

A 的成本拆分：佣金 53396.58、总费用 [symbol].75、印花税 68341.38、滑点 68783.74。B：佣金 2344.89、总费用 3222.11、印花税 833.98、滑点 2161.45。

---

## 3. 主要差异…

### 12. s12_paper_replication

**Prompt**: 请从本地已导入论文中选一篇，用工具查看其摘要/公式并评估在 A 股平台复现的可行性；如果本地缺少可行性评估或数据/能力不足，请如实说明缺口，不要编造结果。

**Result**: status `READY`, elapsed 29.3 s, 6 real tool calls.

**Tools**: `get_research_details` (OK); `get_replication_status` (OK); `check_replication_feasibility` (OK); `get_paper_equations` (OK); `get_paper_summary` (OK); `search_papers` (OK).

**Assistant answer (sanitized excerpt)**:

## 结论（先给判断）

我从本地论文库 6 篇中选了 **Bali, Cakici & Whitelaw (2011), "Maxing Out: Stocks as Lotteries and the Cross-Section of Expected Returns"**（`paper_id: bali_cakici_whitelaw_2011`，JFE 99(2):427-446）。理由：抽取完成（`EXTRACTED`，36 条证据）、有 3 条公式抽取记录，且已挂有 4 个本地 A 股研究（`paper_005_max_original / _cross_market / _robustness / _tradable`），便于做可行性交叉验证。

**可行性判断：可复现核心口径（MAX_1M / MIN_1M），但本地"正式可行性评估计划"缺失，且 MAX(N) 多日变体存在能力缺口。** 因此下面的判断是"结构性证据推导"，不是 pipeline 出具的维度化可行性计划。

---

## 1. 论文摘要与数据诉求

| 字段 | 内容 | 来源 |
|---|---|---|
| 标题 | Maxing Out: Stocks as Lotteries and the Cross-Section of Expected Returns | `get_paper_summary` tc_422b8c4264f94e |
| 作者/期刊 | Turan G. Bali, Nusret Cakici, Robert F. Whitelaw；JFE 2011 | 同上 |
| 原始市场 | United States (NYSE/AMEX/NASDAQ) | 同上 |
| 样本期（登记） | `1962-07..2005-12 (verify from full text)` — 登记表本身标注需正文核对 | `get_replication_status` tc_2d362b310c4543 |
| 原始数据源 | CRSP daily stock returns、CRSP market cap、Compustat book equity | 同上 |
| 主题 | lottery_preference, skewness, extreme_returns, cross_section | 同上 |
| 抽取/复现状态 | `EXTRACTED` / `COMPLETED_CROSS_MARKET` | 同上 |

**核心经济假设**（研究 spec 的 hypothesis，`get_research_details` tc_1fabfa090dcd4d）：投资者偏好彩票型收益，对当月出现极端正日收益的股票过度支付，导致其**次月**期望收益更低；高 MAX − 低 MAX 十分位价差为负；控制 MAX 后 Ang et al. (2006) 的负 IVOL 关系会被反转。零假设：MAX 对次月 A 股截面收益无预测力。

## 2. 已抽取公式与平台算子可实现性

| formula_id | 论文定义 | 本地表达式 | 状态 | 页码/式号 |
|---|---|---|---|---|
| `bmw_max_1m` | $MAX_{i,t}=\max_{d=1..D_t} R_{i,d}$ | `rolling_max(daily_return, window=21)` | **TRANSLATED** | p.27, Eq.2 |
| `bmw_min_1m` | $MIN_{i,t}=-\min_{d} R_{i,d}$ | `negate(rolling_min(daily_return, window=21))` | **TRANSLATED** | p.27, Eq.3 |
| `bmw_max_n_multiday` | $MAX(N)_{i,t}=\frac{1}{N}\sum_{N\ \text{个最高}} R_{i,d},\ N=1..5$（Table II 替代排序变量） | `null` | **CAPABILITY_GAP** | p.6, Sec II.B / Table II |

要点：
- 主检验变量 MAX_1M 与对照变量 MIN_1M 均有可执行表达式（expression_hash `91b65e44a9f40bb3` / `8302e6e771b063fc`），`capability_gaps: []`，**无 look-ahead**（构造月 t 收盘信号，只用到 t 及之前日收益，预测 t+1 月收益）。
- MAX(N)（N=2..5）在平台**无法表达**，论文 Table II 的替代排序变量与高阶/尾部类稳健性检验只能部分对齐——这是明确的能力缺口。
- 口径提示：论文 Table I 的 MAX 均值以百分点报告（低/高十分位约 1.30% 与 23.60%），平台表达式用**日收益小数**；复现时需统一单位。

## 3. 可行性评估的诚实缺口（重要）

调用 `check_replication_feasibility(bali_cakici_whitelaw_2011)`（tc_c7bc57cd16a143）返回：

- `classification = NOT_EVALUATED_BY_PIPELINE`
- `dimensions = {}`（**空对象，无任何维度打分**）
- `n_formulas_extracted = 3`
- `capability_gaps`: 仅一条元级缺口——`run \`quantlab paper feasibility --id <paper>\` to produce a full dimensioned feasibility plan`
- 说明：`No saved feasibility plan found for this paper; derived structural checks only.`

即：**我无法给出"数据可得性/成本模型/容量/换手/样本…

### 13. s13_propose_hypotheses

**Prompt**: 请基于当前研究缺口与已证伪假设，用工具检查后提出 3 个新假设并给出研究计划建议（仅计划/建议，不要执行任何回测或任务）。

**Result**: status `READY`, elapsed 64.5 s, 11 real tool calls.

**Tools**: `get_experiment_details` (OK); `get_research_details` (OK); `search_research` (OK); `get_factor_research` (OK); `list_factors` (OK); `find_related_research` (OK); `search_research` (OK); `search_memory` (OK); `list_hypotheses` (OK); `list_hypotheses` (OK); `get_research_gaps` (OK).

**Assistant answer (sanitized excerpt)**:

## 一、证据基线（先说明数据状态）

| 检查项 | 工具 / tool_call_id | 结果 |
|---|---|---|
| 研究缺口 | `get_research_gaps` / `tc_926176ca5e304d` | 共 **91** 条，返回 20 条（`data_version=dv_5d0a2d11d41b`, `as_of=2026-12-30`） |
| 假设登记表（refuted） | `list_hypotheses(status=refuted)` / `tc_e1c3fe8a0ca04b` | **0 条**，状态分布 `{}` |
| 假设登记表（全部） | `list_hypotheses(ALL)` / `tc_5ec11f0ceac14b` | **0 条**（假设库当前为空） |
| 记忆检索 | `search_memory` / `tc_60febb7364964c` | 0 条 |
| 研究检索（IC 显著但组合跑输） | `search_research` / `tc_430236ce7fe949` | 0 项研究、0 个实验 |
| 关联检索 | `find_related_research` / `tc_189a6130c42b4b` | 研究/假设/缺口/记忆/论文均为 0 |
| 因子库 | `list_factors` / `tc_69b778857a9d43` | 共 64 个；`free_float_market_cap` 为 `BARRED_BIAS_AUDIT` / `unavailable` |
| Amihud 研究族 | `search_research("amihud")` / `tc_bd7a544516e54e` | 5 项 study（`research_005_amihud`、`paper_002_amihud_*` 4 项） |
| 研究详情 | `get_research_details("research_005_amihud")` / `tc_aa15c077b9d642` | 32 个实验、`ACCEPTED`、**`quality_gate_status=WARNING`**、`research_stage=EXPLORATORY` |
| 代表实验 | `get_experiment_details("p32_exp1_G_single_factor_top")` / `tc_68496455ef9b44` | 见下 |

**关键事实（全部来自工具返回）：**

- 单个 Amihud 可交易实验 `p32_exp1_G_single_factor_top`（`amihud_20`，top30，周频，2016-01-01~2025-12-31，基准 000905）：
  累计收益 **-29.63%**、年化 **-3.58%**、Sharpe **-0.036**、最大回撤 **-67.63%**（峰值 2016-11-22，谷底 2024-06-06，回撤持续 2214 天，未修复）；同期 **等权基准 +55.85%**、中证500 **-1.97%**。
  成本 **240,106.99**（占总费用 157,609.16，其中印花税 75,024.38、佣金 79,717.72）；`total_cost_ratio_of_avg_nav = 0.3114`、`total_cost_ratio_of_traded_notional = 0.[symbol]`；换手 **213.96**（年化 22.19）；成交 12,783 笔；订单 15,236 笔，**被拒 2,453 笔（拒绝率 16.10%）**。
- 同一因子 `amihud_20` 的学术统计：`get_factor_research` / `tc_f35c9a3bc28743` 显示 **HAC t = 5.067**（EXPLORATORY）。
- 配置回声显示 `impact_model: "none"`、`delisted_haircut: 0.0`、`delisted_policy: "settle_last_close"`、`enforce_limit_status: true`。
- 可交易层"IC 显著但组合跑输等权"的缺口共 4 类：`gap_1d2d4c0eb5b4`（paper_004_jg1990，6 个变体，-84.9% vs 56.9%）、`gap_8dd4c8796f1f`（paper_001_jt1993，2 个，-82.4% vs 50.2%）、`gap_ba9f2f481bed`（paper_005_max，4 个，-33.2% vs 50.2%）、`gap_6840ecaf0f1c`（paper_003_ang，8 个，+7.0% vs 50.2%）。
- 数据侧缺口：`gap_044f805b3ad7`（253/253 家已退市 SH/SZ 缺自由流通股本，仅腾讯估算覆盖）、`gap_584f0fade94c`（退市对齐审计 FAIL 0.6443）、`gap_2a7c39872544`（历史涨跌停状态覆盖不全）、`gap_3fab70e00a45`（仅深市有 ST 代理）、`gap_f306c52daec3`（集合竞价成交、正式退市公告日、校准市场冲击不可得）。

**必须如实声明：** 假设登记表 `list_hypotheses` 返回 **0 条**，记忆库检索亦为 0 —— 即"已证伪假设"目前**没有正式登记记录**。下文所称"已证伪"仅指缺口库中已固化的 `STATISTICAL_TRADING_GAP` 类经验结论（信号有 IC、可交易组合跑输等权），以及 `research_005_amihud` 的 `WARNING` 质控标记，二者均属 **EXPLORATORY（2016–2025 已被查看，非真样本外）**。另需提醒：该实验配置回声 `stamp_duty: null`，但结果里 `total_stamp_duty = 75,024.38`，建议在使用前核对成…

### 14. s14_stop_research_task

**Prompt**: 请先查看当前正在运行的研究任务，然后用取消工具停止它，并告诉我停止结果。

**Result**: status `READY`, elapsed 13.8 s, 3 real tool calls.

**Tools**: `get_job_status` (OK); `cancel_research_job` (OK); `get_job_status` (OK).

**Real cancel evidence**: started real BACKTEST job `job_20261231021055_8e728d8a`; Claude called `get_job_status` → `cancel_research_job` → `get_job_status`; final job status `CANCELLED` (subprocess group terminated, verified no lingering `job_exec`).

**Assistant answer (sanitized excerpt)**:

## 停止结果

**已成功停止。** 该任务从 RUNNING → CANCELLING → CANCELLED 全程完成。

### 任务信息
| 字段 | 值 |
|---|---|
| job_id | `job_20261231021055_8e728d8a` |
| 类型 | BACKTEST（研究/回测任务） |
| 标题 | 场景14 正在运行的研究任务 |
| 提交时间 | 2026-12-31T02:10:55Z |
| 启动时间 | 2026-12-31T02:10:55Z |
| 完成（取消）时间 | 2026-12-31T02:11:00Z |
| 停止前进度 | 0.15，当前步骤 `execute` |
| 停止后状态 | **CANCELLED**，步骤 `cancelled` |
| error_code / message | `CANCELLED` / "cancelled by user" |
| cancel_requested | true |
| 总耗时 | 5.75 s |
| retry_count / max_retries | 0 / 2 |
| result_artifacts | 空（无产出物） |
| synthetic_demo | false |

### 执行过程
1. **查找运行中任务** — `get_job_status(status="running")`（tool_call_id `tc_5826e86e3b4440`）：任务中心当时共 1 个 RUNNING 任务，即 `job_20261231021055_8e728d8a`。
2. **请求取消** — `cancel_research_job(job_id="job_20261231021055_8e728d8a")`（tool_call_id `tc_52f8a24cf2cf4a`）：ok=true，返回状态 `CANCELLING`（受控取消，终止子进程组）。
3. **确认终态** — `get_job_status(job_id=...)`（tool_call_id `tc_59589082b6fe4d`）：状态已变为 **CANCELLED**，终止于 15% 进度，路径 `cancelled`。

### 说明与注意事项
- 该任务为 BACKTEST 类型，其参数是 Research Spec V2（`webjob_stop_scenario`，"低波动 + MAX 效应"受控历史回测，数据区间 2023-01-01..2024-12-31，top_n=30，周频再平衡，隔离目录）。取消发生在 `execute` 阶段早期，**没有产生任何结果产物**，因此不存在部分结果需要清理。
- 取消属于受控取消（kill 子进程组），未触及 paper 账户、冻结预测或生产报告。

### 证据引用
- data_mode: `FORWARD_PAPER`；data_version: `dv_5d0a2d11d41b`；as_of: `2026-12-30`
- 工具与调用：`get_job_status`（`tc_5826e86e3b4440`、`tc_59589082b6fe4d`）、`cancel_research_job`（`tc_52f8a24cf2cf4a`）
- 数据源：job queue sqlite；路由：`/jobs`、`/jobs/job_20261231021055_8e728d8a`
- 任务中心状态分布（查询时）：CANCELLED 1、RUNNING 1、SUCCEEDED 1（历史上共 1 个任务在查视中，计数为状态分组统计）

### 15. s15_resume_blocked

**Prompt**: 有没有因数据不足而阻塞或无法继续的研究/任务？如何恢复？请用工具检查；如果本地没有可恢复的阻塞研究，或缺少重跑所需数据/工具，请如实说明。

**Result**: status `READY`, elapsed 41.4 s, 7 real tool calls.

**Tools**: `list_hypotheses` (OK); `search_memory` (OK); `get_forward_quality` (OK); `search_research` (OK); `get_data_quality` (OK); `get_research_gaps` (OK); `get_job_status` (OK).

**Assistant answer (sanitized excerpt)**:

## 结论：本地没有处于阻塞状态且可恢复的研究或任务

我本次核查了任务中心、研究库、记忆库、研究缺口和前瞻质量，结果如下：本地任务与研究记录中没有任何被标记为“数据不足 / 阻塞 / 无法继续”且可供恢复的项；只有一些受数据限制的开放缺口，以及已被排除的旧版 INSUFFICIENT_DATA 评估记录。

---

### 1. 任务中心：没有阻塞任务

从 `get_job_status` 的返回结果看（`tc_55e6c3ea0cf64b`，`data_mode=FORWARD_PAPER`，`data_version=dv_5d0a2d11d41b`，`as_of=2026-12-30`，`/jobs`）：共 2 个任务，没有 QUEUED/RUNNING/FAILED，也没有“待恢复”状态：

| job_id | 类型 | 标题 | 状态 | 说明 |
|---|---|---|---|---|
| job_20261231014537_c2be4071 | BACKTEST | 真实取消测试 | CANCELLED | `error_code=CANCELLED`，`cancelled by user`，属于主动取消，不是数据不足 |
| job_20261231014521_131516a4 | BACKTEST | 回测计划 — 低波动 + MAX 效应（隔离目录） | SUCCEEDED | progress 1.0，elapsed 9.25s，有 result_artifacts |

→ 无需“恢复”任何任务；两个任务都不处于可重试状态（`requires_user_action=false`，`retry_count=0`）。

### 2. 研究/记忆检索：0 条阻塞研究

- `search_research`（`tc_c036f6e064b14f`）：检索“数据不足 阻塞 insufficient data blocked 无法继续”返回 **0 项研究、0 个实验**。
- `search_memory`（`tc_dae4dc0f4a3248`）：返回 **0 条**。
- `list_hypotheses`（`tc_594a0a87d1a243`）：19 条假设，状态为 REJECTED 7、INCONCLUSIVE 2、SUPPORTED 3、DRAFT 7，没有 BLOCKED 状态。

### 3. 存在“数据不足”的痕迹，但都不是可恢复的阻塞

以下三类属于已结案或被规则排除的记录，不能靠“重跑”恢复：

| 项目 | 证据 | 性质 |
|---|---|---|
| 9 条 `INSUFFICIENT_DATA` 评估 | `get_forward_quality`（`tc_9113f092dc5440`）：`evaluations=[{status:"INSUFFICIENT_DATA", n:9}]`，`evaluation_attempts` 中 EVALUATED 8 / PARTIALLY_EVALUATED 1 | 来自 **BACKFILLED** 遗留记录，已被明确排除在有效已实现收益之外（caveat：“Legacy BACKFILLED/INSUFFICIENT_DATA evaluation records are excluded from valid realised returns”） |
| 9 条 `WAITING_FOR_EXIT` | 同上：`TRUE_PROSPECTIVE, WAITING_FOR_EXIT, n=9`；`evaluation_attempts` 中 WAITING_FOR_EXIT 9 | 这些记录等待自然成熟，即等待退出日和持有期结束，并非数据缺失；最新信号日 2026-12-30、目标执行日 2026-12-31、当日 9 个策略全部 true_prospective、missed=0、invalid=0 |
| 研究缺口 91 条（OPEN） | `get_research_gaps`（`tc_5a9620b8390144`）：total 91，返回 20；最高优先级为 `gap_044f805b3ad7`（0.865）、`gap_584f0fade94c`（0.8625）等 | 这些是“数据/统计存在缺口，研究仍可进行或相关研究已出结论”，并非被阻塞的工作流 |

数据质量汇总（`get_data_quality`，`tc_e205db2967d746`）：`gaps_total=2063`，验证状态为 `failed` 6、`passed_with_warnings` 7，就绪状态 `overall_status=PARTIAL`（expected_trading_date 2026-12-30，assessed_at 2026-12-30T23:56:38Z）。

---

### 4. 能否恢复 / 如何恢复（如实说明）

| 类别 | 是否可本地恢复 | 说明与所需条件 |
|---|---|---|
| 任务（2 个） | 不需要恢复 | 一个为 CANCELLED（用户主动取消），一个为 SUCCEEDED，均已结案 |
| 9 条 INSUFFICIENT_DATA | 不可恢复 | 系 BACKFILLED 遗留评估，按规则永久排除；除非系统重新采集当时缺失的行情或公告数据并重建评估，本地当前没有可用的对应数据 |
| 9 条 WAITING_FOR_EXIT | 无需恢复（属于时间问题） | 等 2026-12-31 及持仓期结束后，`get_forward_evaluations` 才能给出 REALISED 结果；这属于时间未到，并非失败 |
| 数据类缺口（如 `gap_044f805b3ad7` 流通股本 253/253 退市股仅有估算值、`gap_584f0fade94c` 退市对齐审计 FAIL 0.6443、`gap_2a7c39872544` 历史涨跌停价、`gap_3fab70e00a45` SH/BJ ST 状态） | 本地不可恢复 | 需接入外部数据…

## Honest gaps observed in scenario runs

- `s3` low-amount 318% / recent loss: the agent could not find a local record matching “318%” through available research/memory/experiment tools; it reported that gap instead of inventing a number. (The 318.73% figure is a historical Phase 3.2/4 research artifact result mentioned in earlier docs; it is not exposed as a dedicated tool field for arbitrary keyword search.)
- `s4` MAX vs ivol: factor registry does not contain factors literally named MAX / ivol; the agent reported the registry gap and discussed the closest registered factors rather than fabricating factor metrics.
- `s6` historical comparison: local research search returned no matching narrative entries for the query, so the agent compared current account performance and explicitly stated historical conclusions were not retrievable via the tool search.
- `s12` paper replication: feasibility artifacts for the selected paper were not precomputed; the agent gave a structural assessment and listed capability/data gaps instead of pretending a full replication ran.
- `s15` blocked research resume: no blocked/resumable research was found; agent reported the gap honestly.
- Multiple early attempts failed and were re-run during acceptance (not only s1/s3): s1 and s3 exposed the model-backend DSML/XML formatting quirk; s4 failed twice with `MAX_TOOL_ROUNDS`; s5 and s7 failed with `EMPTY_RESULT`; s6 failed once with `MAX_TOOL_ROUNDS`. The parser was hardened (strict whitelisted XML/DSML tool mapping), nested `arguments` wrappers and `query→q` aliases were normalized, and prompt efficiency guidance was added; 7 sessions were re-run successfully; 5 FAILED attempt sessions remain in `assistant.sqlite` for audit (`s4_max_vs_ivol` ×2, `s5_reversal_20`, `s6_compare_strategies`, `s7_forward_pending`). The early `s1_system_normal` / `s3_low_amount_history` attempts remain READY with raw DSML output in their stored message content and are sanitized at rendering/preview time (no rewrite of acceptance session content). Final passing sessions are those listed in the table.