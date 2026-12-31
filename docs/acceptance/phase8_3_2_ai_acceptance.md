# Phase 8.3.2 Real AI Assistant Acceptance (live isolated server, real Claude Code)

- Generated: 2026-12-31T15:27:55.936442Z
- Server: `http://127.0.0.1:8790` (isolated deployment, production data copied read-only)
- Runtime: `claude_code` (real adapter; no mock)
- Questions: 10 · answered 10 · with tool calls 10 · total tool calls 40
- Redaction: 6-digit security/index codes are replaced with `[REDACTED_SYMBOL]` in answers and tool records; aggregate counts, dates and account ids (P/B/D) preserved.
- Answers are recorded verbatim (except secret/path/ticker redaction) — never hardcoded; each question created a fresh session.

## q1_runtime_version — 当前 QuantLab 实际运行的版本是什么？与 Git HEAD 是否一致？

- status: `READY` · elapsed: 9.53s · tool calls: 1 · session: `ses_5e35966486774f90`

## QuantLab 运行版本与 Git HEAD 一致性核查

**结论：运行版本与 Git HEAD 完全一致，一致性状态为 `CONSISTENT`，无需重启。**

### 版本对照

| 维度 | 值 |
|---|---|
| 包版本（code_version） | `0.1.0+1c7419751d05` |
| 已加载进程启动时 commit | `1c7419751d051b7901e7daa584ba06848689abfe` |
| 当前源码 Git HEAD | `1c7419751d051b7901e7daa584ba06848689abfe` |
| 构建 commit | `1c7419751d051b7901e7daa584ba06848689abfe` |
| 前端构建 commit | `1c7419751d051b7901e7daa584ba06848689abfe` |
| 分支 | `siyu618/phase8-3-2-runtime-operations`（非 detached） |
| 构建 ID | `1c7419751d05-2026-12-31T15:27:44.022548Z` |
| 部署 ID | `rel_1c7419751d05_f67be97a_3b1848e9` |

### 一致性与进程状态

- `consistency_state = CONSISTENT`：`consistent=true`、`restart_required=false`、`source_ahead=false`、`frontend_outdated=false`、`mixed_version_risk=false`、`warnings=[]`
- 进程启动于 `2026-12-31T15:27:49Z`（PID 39975，CPython 3.11.5，Darwin，`deployment_local`），启动时工作区干净（`process_start_dirty=false`），源码当前也干净（`source_dirty=false`）
- 说明：`process_start_commit` 取自 OS 进程启动时刻，`source_head_commit` 为当前磁盘读取值；两者当前相同，故不存在"代码已更新但进程未重启"的漂移

### 需要注意的历史版本盲区

- **最近每日运行版本证据：UNKNOWN**。`last_daily_run_commit = null`，`last_daily_run_code_source = UNKNOWN`——因为 `daily_runs` 记录中没有 `code_version` 列/元字段，历史执行版本无法从当前服务版本反推，工具也未做任何回填。
- 最近一次每日运行：`run_id = day_forward_paper_20261231`，`run_date = 2026-12-31`，状态 `COMPLETED_WITH_WARNINGS`，`config_hash = 2b7a65e1898cd8c31a2538d2ad8fc69a35183a21cbd0b3b807b2ad2f7485fcb8`，`data_version = dv_3d1780008440`。该次运行与当前进程版本的关系**无法证明**，只能确认其数据版本与当前 `data_version` 相同。
- 另：`snapshot_commit = null`（未记录快照 commit），`execution_model_version = THEORETICAL_OPEN_V2`，`strategy_version = 1.0.0`。

---

**证据来源**：`get_runtime_identity`（tool_call_id `tc_1fcd6373c78f4c`，`ok=true`），schema `quantlab.runtime_identity.v1`，生成时间 `2026-12-31T15:27:58Z`；`data_mode=FORWARD_PAPER`，`data_version=dv_3d1780008440`，`as_of=2026-12-31`；路由 `/operations?tab=health`，数据源为"process-start snapshot + git HEAD + frontend build-info.json"。

Tools used: `get_runtime_identity`

## q2_dec31_settlement_version — 12月31日模拟账户实际使用哪个版本结算？

- status: `READY` · elapsed: 41.56s · tool calls: 5 · session: `ses_578a98eb32724619`

## 结论：12月31日模拟账户结算的「数据版本」可确认，但「代码版本」无记录，为 UNKNOWN

**直接回答：** 2026-12-31 的 PAPER 账户结算使用 **数据版本 `dv_3d1780008440`**、**执行模型 `THEORETICAL_OPEN_V2`**（开盘价模拟成交 + 不利滑点）、配置哈希 `2b7a65e1898cd8c31a2538d2ad8fc69a35183a21cbd0b3b807b2ad2f7485fcb8`；但**实际结算所跑的代码版本（commit）没有记录，只能标为 UNKNOWN**，不能用当前运行进程版本去反推。

---

### 1. 证据要点

| 项目 | 值 | 来源 |
|---|---|---|
| 每日流水线 run | `day_forward_paper_20261231`，状态 `COMPLETED_WITH_WARNINGS` | get_pipeline_status (tc_e662b7c035e44a) |
| run 时间 | 2026-12-31T09:39:17Z → 10:32:37Z | get_pipeline_status / get_run_manifests |
| 数据版本 | `dv_3d1780008440` | get_runtime_identity (tc_906c0b03379a49)、get_run_manifests (tc_9f03959b1fd041) |
| 代码版本（run） | **UNKNOWN**（manifest `inferred=true`，`task_execution_version_provenance=UNKNOWN`） | get_run_manifests (tc_9f03959b1fd041) |
| `last_daily_run_commit` | `null`，`last_daily_run_code_source=UNKNOWN` | get_runtime_identity (tc_906c0b03379a49) |
| 执行模型 | `THEORETICAL_OPEN_V2`（成交为 raw open + 不利滑点的理论开盘模拟） | get_runtime_identity、get_account_summary (tc_5c64374762594b) |
| 账户结算结果 | 7 个 PAPER 账户，日盈亏合计 29,633.77 元，权益 6,991,399.56 / 初始 7,000,000.00；成交 0 笔、费用 0 | get_account_summary (tc_5c64374762594b) |

**为什么代码版本是 UNKNOWN（关键判断）：** 当前加载进程启动于 `2026-12-31T15:27:49Z`（进程 commit `1c7419751d051b7901e7daa584ba06848689abfe`，版本 `0.1.0+1c7419751d05`），而该 run 已于 `10:32:37Z` 结束——**run 完成时间早于当前进程启动时间**，因此当前进程不可能是执行该次结算的进程；而 `daily_runs` 行本身没有 `code_version` 字段，历史执行版本按规则不做推断回填。

### 2. 可佐证的相邻版本记录（不等于结算 run 代码版本）

- 冻结前瞻观测 `daily_observation_2026-12-31`（状态 `FROZEN`，10:32:29Z–10:32:30Z）**有记录**的 `code_version = 8eec0dd891b67f6c`，`task_execution_version_provenance = RECORDED`，数据版本同为 `dv_3d1780008440`（get_run_manifests tc_9f03959b1fd041）。同一天前一日评估 `daily_observation_2026-12-30` 记录为 `1a951c62b4fa9130`（数据版本 `dv_5d0a2d11d41b`）——说明当日不同步骤确实存在不同短哈希，进一步说明不能简单套用单一版本号。
- 当前服务/前端/源码一致性：`CONSISTENT`，无 dirty、无需重启（get_runtime_identity tc_906c0b03379a49）。

### 3. 结算质量与重要限制

- 独立对账结果为 **ERROR**：11 个 error、2 个 warning，9/9 项 FAIL，其中 `n_accounting_errors = 0`、`n_benchmark_restatement_errors = 11`（`BENCHMARK_NAV_VS_DERIVED=2`、`BENCHMARK_STORED_MISMATCH=7`、`DAILY_PNL_ROLLFORWARD=2`）。分类说明：**绝对收益账务恒等式通过（`publishable_absolute=true`），但基准一致性未通过（`excess_publishable=false`）**，历史基准 placeholder 行保持不可改写。→ 当日超额收益不可对外发布。（get_account_summary tc_5c64374762594b；get_pipeline_status tc_e662b7c035e44a）
- 基准权威视图为派生 v2（RESTATED_DERIVED_BENCHMARK_VIEW）：中证500 close_to_close 收益 2.1064%，等权市场 1.9393%，组合绝对 0.4257%，算术超额 −1.6808%（get_account_summary tc_5c64374762594b）。
- 调度器状态 `NOT_INSTALLED`，本次 run 触发源为 `cli_daily_run`（非自动调度）（get_pipeline_status tc_e662b7c035e44a）。
- 执行对等性整体为 `PARTIAL`（`all_passed=false`）——仅 60 日修复后 L1–L10 通过，250 日只覆盖独立 L1–L5，旧版引擎对比不构成完整对等（get_execution_parity tc_5428d948fd4f45）。

### 4. 一句话给出可落地答案

> 12 月 31 日的模拟账户结算是 **run `day_forward_paper_20261231`** 产出，**数据版本 `dv_3d1780008440`、执行模型 `THEORETICAL_OPEN_V2`、配置哈希 `2b7a65e1…85fcb8`**；**执行代码版本因未记录而为 UNKNOWN**（当前进程版本 `0.1.0+1c7419751d05` 启动于 15:27:49Z，晚于 run 结束时间 10:32:37Z，不能视为结算版本）。若需要可审计的代码版本结论，只能在后续 run 上补记 provenance，历史值不可回填。

*数据模式：FORWARD_PAPER（前瞻模拟，非回测）；data_version=dv_3d1780008440；as_of=2026-12-31；引用：get_runtime_identity(tc_906c0b03379a49)、get_run_manifests(tc_9f03959b1fd041)、get_account_summary(tc_5c64374762594b)、get_pipeline_status(tc_e662b7c035e44a)、get_execution_parity(tc_5428d948fd4f45)。*

Tools used: `get_execution_parity`, `get_pipeline_status`, `get_account_summary`, `get_run_manifests`, `get_runtime_identity`

## q3_csi500_original_vs_correct — 为什么12月31日中证500的原始累计收益与正确累计收益不同？

- status: `READY` · elapsed: 17.83s · tool calls: 2 · session: `ses_73dc7544e8764cab`

## 结论：原始累计收益与衍生 v2 “正确”累计收益为何不同

**核心原因：12-30（首日）的基准净值被写成了占位值 `1.000000`，丢掉了首日真实的涨幅；正确值由衍生基准 v2 基于本地标准化行情数据重算得到。**

### 1. 两个数字的对照（中证500 / 基准 B002，交易日 2026-12-31）

| 项目 | 原始存储叙事 (ledger) | 衍生基准 v2 (权威) |
|---|---|---|
| 2026-12-30 净值 | `1.000000`（首日占位） | `1.004216` |
| 2026-12-31 净值 | `1.021064` | `1.025369` |
| 累计收益 | `+2.1064%`（即存储净值 − 1） | `+2.5369%` |
| 当日 close_to_close 收益 | —（原始无） | `+2.10643%` |

- 原始账本路径：$1.000000 \times 1.0210643 = 1.021064$
- 衍生 v2 路径：$1.004216 \times 1.0210643 = 1.025369$（按累计收益 0.025369 反算一致）

两者差异约 **+0.4306 个百分点**，恰等于首日那一步没被计入的涨幅（约 0.4216%）在 12-31 上的复利累积。

### 2. 为什么会有这个占位值

`get_benchmark_check` / `get_data_integrity` 给出的重述原因原文：

> `ORIGINAL_STORED_NAV_PLACEHOLDER: legacy first-day stored benchmark_nav=1.000000 was written before the matched-interval resolver existed; derived v2 recomputes the matched-interval path from local standardized index_bars/stock_bars. Original ledger rows are immutable and never rewritten.`

即：早期流程在匹配区间解析器（matched-interval resolver）上线之前，把首日基准净值硬写成 1.000000；而中证500 在 2026-12-30 当天本身并非零收益（真实为 1.004216），于是原始存储的“累计收益”从错误的起点起算，缺失了首日区间。

### 3. 关键事实与边界

- **视图标签**：`RESTATED_DERIVED_BENCHMARK_VIEW`，计算版本 `quantlab.paper_benchmark.v2`，状态 `READY`。
- **原始账本未被改写**：`original_paper_db_modified = false`；占位行仍保留在数据库里作为审计痕迹。
- **占位标记**：`get_data_integrity` 列出 4 条 `first_day_stored_nav_placeholder`，涉及 B001（等权市场）与 B002（中证500）在 2026-12-30、2026-12-31 两日：
  - B002: 12-31 存 `1.021064` → 衍生 `1.025369`；12-30 存 `1.0` → 衍生 `1.004216`
  - B001: 12-31 存 `1.019393` → 衍生 `1.005853`；12-30 存 `1.0` → 衍生 `0.986717`
- **对账户超额的影响**：所有 P 账户（P001–P0xx，如 P001 `low_amount_top30`、P002 `min_float_market_cap_top30`、P003 `low_volatility_top30`）的基准使用同一权威值 `0.021064311`（close_to_close），因此超额收益也应按衍生 v2 口径重算，而非按存储净值口径。仓位/账户净值本身未受影响（`account_nav` 与 `account_original_stored_nav` 一致）。
- 派生数据源为本地标准化 `index_bars`/`stock_bars`；未改写 paper DB，也未触及任何账户/预测/生产报告。

### 4. 使用建议

- 报告、绩效对比、超额归因请**统一采用衍生 v2 权威值**（中证500 累计 `2.5369%`，等权市场累计 `0.5853%`）。
- 若引用历史存储值，必须标注其为 `first_day_stored_nav_placeholder`，避免与权威口径混用产生约 0.43pp 的口径漂移。
- 相关数据质量提示：共 7 条告警（含上述 4 条占位、217 条 known data gaps、9 条 legacy INSUFFICIENT_DATA 评估、9 条 BACKFILLED 记录）——这些属于文档化限制，不影响本条问题的解释。

### 引用证据

- `get_benchmark_check`，tool_call_id `tc_e22bf2f3a4ef41`，data_mode `FORWARD_PAPER`，data_version `dv_3d1780008440`，as_of `2026-12-31`（benchmark_check route `/paper`）
- `get_data_integrity`，tool_call_id `tc_1b261ddbb8bc4f`，data_mode `FORWARD_PAPER`，data_version `dv_3d1780008440`，as_of `2026-12-31`（route `/operations?tab=health`）
- 相关实体 ID：基准账户 `B001`（等权市场）、`B002`（中证500）；样本账户 `P001`–`P003`

Tools used: `get_data_integrity`, `get_benchmark_check`

## q4_two_day_portfolio_vs_csi500 — 七个模拟账户两日累计收益是多少？跑赢中证500了吗？

- status: `READY` · elapsed: 37.9s · tool calls: 4 · session: `ses_a30632a5289e49dd`

## 结论：两日累计收益为 **−8,600.44 元（−0.1229%）**，七个账户两日累计收益均未跑赢中证500（+2.5369%）

数据时点：`as_of=2026-12-31`，`data_mode=FORWARD_PAPER`，`data_version=dv_3d1780008440`。账户建仓日为 2026-12-30，因此“两日”指 **2026-12-30 至 2026-12-31**。

### 1. 七账户两日累计表现

| 账户 | 策略 | 12-30 日盈亏 | 12-31 日盈亏 | 两日累计盈亏 | 两日累计收益 | 两日 vs 中证500（百分点差值，本地相减） |
|---|---|---|---|---|---|---|
| P005 | max_lottery_low_top30 | +5,581.59 | +5,286.42 | **+10,868.01** | +1.0868% | −1.45pp |
| P004 | ivol_proxy_top30 | −4,215.90 | +12,467.10 | **+8,251.20** | +0.8251% | −1.71pp |
| P001 | low_amount_top30 | −10,558.23 | +17,813.09 | **+7,254.86** | +0.7255% | −1.81pp |
| P003 | low_volatility_top30 | +5,611.18 | −2,198.00 | **+3,413.18** | +0.3413% | −2.20pp |
| P007 | random_top30_seed20260101 | −14,073.10 | +14,274.78 | **+201.68** | +0.0202% | −2.52pp |
| P002 | min_float_market_cap_top30 | −16,159.46 | +7,734.48 | **−8,424.98** | −0.8425% | −3.38pp |
| P006 | reversal20_negative_control | −4,420.29 | −25,744.10 | **−30,164.39** | −3.0164% | −5.55pp |
| **合计** | 7 个 PAPER 账户 | — | **+29,633.77** | **−8,600.44** | **−0.1229%** | **−2.66pp** |

- 期末权益 6,991,399.56 元 / 初始 7,000,000.00 元（`get_account_summary`，tc_fdfd6e3d03e84d）。
- 合计两日累计盈亏 −8,600.44 元与工具的 `totals.sum_cumulative_pnl_cny` 一致；各账户两日盈亏之和与逐日 PnL 完全对账。

### 2. 是否跑赢中证500：**没有，7 个账户全部跑输**

- 中证500（[REDACTED_SYMBOL]）2026-12-31 close-to-close **+2.1064%**；衍生基准 v2 两日累计 **+2.5369%**（权威净值 1.025369）。
- 12-31 单日：组合绝对 **+0.4257%**，算术超额 **−1.6808%**，几何相对 **−1.6461%**；`compare_accounts`（tc_81cb444983e345）明确列出“跑赢中证500：无；跑输：P005, P004, P001, P003, P007, P002, P006”。
- 单日最好的 P001 也仅 +1.8003%，对中证500算术超额 −0.3061%；其余 P004 +1.252%、P002 +0.7861%、P005 +0.5257%、P007 +1.4478%，P003 −0.2186%、P006 −2.5859%。
- 相对等权市场（B001，两日 +0.5853%）而言，P005、P004、P001 两日跑赢，其余跑输。

### 3. 必须披露的数据口径与质量提示

1. **基准曾被回填修正**：B002 原始存储首日 benchmark_nav=1.000000 为占位值（`ORIGINAL_STORED_NAV_PLACEHOLDER`），本答复采用 `RESTATED_DERIVED_BENCHMARK_VIEW / quantlab.paper_benchmark.v2` 的衍生值（中证500 原始存储 1.021064 → 衍生 1.025369；等权 1.019393 → 1.005853）。原始账本行不可变（`get_benchmark_check` tc_92672cd280a34d）。
2. **独立账务核验 ERROR**：`get_account_summary` 报告 level=ERROR（errors=11, warnings=2），`publishable_absolute=True` 但 **`excess_publishable=False`** —— 即绝对收益可用，**超额收益/相对结论当前不具发布资格**，上表的跑输结论应视为口径一致的模拟盘点，而非可发布业绩。
3. **nav_history 对账差异为口径造成**：`get_account_daily_pnl`（tc_c45089a2295f4e）显示账户合计日盈亏 29,633.77 vs nav_history 合计 70,091.30，差 −40,457.53，即混入了两个基准账户 B001(+19,393.22) 与 B002(+21,064.31)；剔除基准后与 7 个 PAPER 账户一致，非账实不符。
4. **交易与费用**：当日 `n_trades=0`，佣金/过户费/印花税/滑点均为 0.00；两日盈亏全部来自持仓估值变动，且成交为 THEORETICAL_OPEN 开盘价+逆向滑点模拟，100% 成交不代表真实可成交性。
5. 两日样本极短（仅 2 个结算日，单日一个交易日即占权重 50%），统计意义有限，不能据此评判策略优劣。

**引用**：`get_account_summary`（tc_fdfd6e3d03e84d）、`get_account_daily_pnl`（tc_c45089a2295f4e）、`get_benchmark_check`（tc_92672cd280a34d）、`compare_accounts`（tc_81cb444983e345）；data_mode=FORWARD_PAPER，data_version=dv_3d1780008440，as_of=2026-12-31；route=`/paper`；账户 P001–P007。

Tools used: `compare_accounts`, `get_benchmark_check`, `get_account_daily_pnl`, `get_account_summary`

## q5_unattended_automation — 当前系统是否已经实现无人值守自动运行？

- status: `READY` · elapsed: 20.85s · tool calls: 3 · session: `ses_16b01e664e4049a1`

## 结论：否——定时自动运行尚未实现。系统目前具备无人值守运行所需的大部分基础件，但定时器未安装，最近一次运行由人工通过 CLI 触发。

### 核心证据

| 检查项 | 结果 | 来源 |
|---|---|---|
| 调度器安装状态 | `NOT_INSTALLED`（`scheduler_installed=false`，`scheduler_enabled=false`，`plist_installed=false`） | `get_daily_operations` tc_2990f6b340f242；`get_pipeline_status` tc_4a86d92d09d441 |
| 最近一次触发来源 | `cli_daily_run`（人工或命令行触发，并非定时器） | `get_daily_operations` heartbeat.detail.trigger |
| 调度器说明 | 配置本身不代表已经安装；launchd timer 只有在获得明确的 owner 授权并运行 `quantlab ops scheduler install` 后才会安装或启用 | `scheduler_note` |
| 安装前置条件 | 部署根目录 `current_workspace_is_temporary=true`、`stable_path=false`，工具给出的告警是只能在稳定部署路径下安装 | `get_system_health` tc_4d337a3846e441（sections.scheduler.deployment） |
| 每日备份机制 | `last_daily_backup=null`（现有 5 个备份中，最新的 `backup_20261231T103355Z_after_1231_real_run` 完整度 `integrity_ok=true`，但它只是本次运行后生成的快照，没有形成每日自动备份的证据） | `get_daily_operations` backup_status |

### 已经就绪的部分（即“基本具备无人值守的运行能力”，但尚未启用）

- **运行锁与心跳**：锁在 `2026-12-31T10:31:57Z` 由 pid 81740 获取并已释放；心跳存在（`2026-12-31T10:32:42Z`）。
- **重复运行防护**：scheduler gate 返回 `should_run=false`，`action=SKIP_ALREADY_COMPLETED`，原因是当天的 `day_forward_paper_20261231` 已运行，以避免重复工作。
- **流水线完整性**：`day_forward_paper_20261231` 共 17 个步骤全部执行完毕（step 3 `SKIPPED_DATA_PRESENT`，step 13/14 `SKIPPED_NOT_REBALANCE_DAY`），`n_steps_completed=17/17`，`error=null`，`blocked_reason=null`，状态为 `COMPLETED_WITH_WARNINGS`（UI `DEGRADED`），耗时约 3200.5 s（流水线步骤汇总 40.3 s），`retries_total=22`。
- **配置时间点**：`get_daily_operations` 返回 `scheduler_times_cst = ["16:30","17:00","17:30","18:00","19:00"]`，而 `get_system_health` 的 scheduler 段 `source_times = ["16:30"]`。两处时间配置不一致，属于需要核对的配置疑点（如果这些时间点未生效，实际安装时会按其中一套执行）。工具推算的 `next_planned_time = 2027-01-01T16:30:00+08:00` 只是配置推算值，**不等于会自动触发**。

### 需要特别注意的质量问题（与是否无人值守无关，但会影响“无人值守后能否直接宣布可用”）

- **独立对账结果为 `ERROR`**（`2026-12-31`）：9/9 个结果均未通过，共出现 11 个错误和 2 个告警。错误码为 `BENCHMARK_NAV_VS_DERIVED=2`、`BENCHMARK_STORED_MISMATCH=7`、`DAILY_PNL_ROLLFORWARD=2`。
  - 会计恒等式方面：`accounting_ok=true`、`publishable_absolute=true`、`n_accounting_errors=0`、`paper_accounts_ok=true`（7 个模拟盘账户正常）。
  - 基准重述方面：`benchmark_restatement_ok=false`、`excess_publishable=false`；相关样本为 B001、B002 的 `nav_history`（例如 B001 的 `daily_pnl` 期望 32676.22，实际 19393.22；B001 的 nav 期望 1.005853，实际 1.019393；P001 的 `benchmark_nav` 期望 1.025369，实际 1.021064）。告警 `BENCHMARK_PRIOR_PLACEHOLDER` 显示，历史占位行（2026-12-30 nav=1.0）不会被用作复利基数，原始行保持不可变。
- **这意味着**：绝对收益类口径可发布，**超额收益和基准对比类口径当前不可发布**；健康快照 `overall_state=HEALTHY`（scheduler 段亦为 `HEALTHY`）只反映组件与运行态可用性，不能据此认为对账已通过。

### 若要真正实现无人值守，待办事项（按优先级）

1. 在**稳定的部署路径**下固定 release commit，并把部署根目录从临时工作区迁移出去（当前工具的 deployment 检测为 temporary）。
2. 由 owner 授权执行 `quantlab ops scheduler install`，安装并启用 launchd 定时器（当前 `plist_installed=false`）。
3. 统一 `16:30` 与 `16:30/17:00/17:30/18:00/19:00` 两处时间配置。
4. 解决基准重述错误（11 项）后，再对外发布超额口径；并补齐每日备份记录（`last_daily_backup` 目前为 null）。
5. 安装后首次自动触发需要人工确认第一次自动运行结果（含心跳、锁、对账），才能确认闭环已成立。

### 引用

- 数据模式 `FORWARD_PAPER`，数据版本 `dv_3d1780008440`，`as_of=2026-12-31`；运行标识 `day_forward_paper_20261231`；代码版本 `0.1.0+1c7419751d05`，commit `1c7419751d051b7901e7daa584ba06848689abfe`（branch `siyu618/phase8-3-2-runtime-operations`，`runtime_consistency_state=CONSISTENT`）。
- 工具：`get_daily_operations` (tc_2990f6b340f242)、`get_system_health(section="scheduler")` (tc_4d337a3846e441，截断)、`get_pipeline_status` (tc_4a86d92d09d441，截断)；路由 `/operations?tab=overview`、`/health`、`/operations`。
- 注：本环境采用 FORWARD_PAPER（前瞻模拟）数据；其中任何历史回看成分均属探索性，不能等同真实样本外表现。

Tools used: `get_pipeline_status`, `get_system_health`, `get_daily_operations`

## q6_forward_predictions_tracks — 当前有多少真实前向预测？请区分连续账户和每日因子观察。

- status: `READY` · elapsed: 12.03s · tool calls: 2 · session: `ses_cd83fb1690344056`

## 结论：真实前向预测（TRUE_PROSPECTIVE）分两条**独立轨道**统计，不可相加

截至 **as_of = 2026-12-31**（data_mode = FORWARD_PAPER，data_version = `dv_3d1780008440`）：

| 轨道 | 台账 | 冻结总数 | 真实前向（TRUE_PROSPECTIVE） | 回填（BACKFILLED） | 已评估 | 有效已实现收益 | 最新信号日 |
|---|---|---:|---:|---:|---:|---:|---|
| ① 连续纸面账户前向 | `forward.sqlite`（legacy 前向台账） | 18 | **9** | 9 | 14（+4 部分评估） | 6 | 2026-12-29 |
| ② 每日因子观察 V3 | `daily_observation/daily.sqlite` | 18 | **18**（全部） | 0 | 9（9 待评估） | 9 | 2026-12-31 |

> 规则声明（get_forward_summary）：两条轨道独立建模、**永不合并计数**；BACKFILLED 记录从不作为真实前向证据；每日因子观察不是纸面账户下单/持仓；V3 记录不冒充 legacy 记录。（tool_call_id `tc_df41180f72e34b`，route `/forward`）

---

### ① 连续纸面账户前向（真实前向 = 9）

按信号日拆分（tool_call_id `tc_df41180f72e34b`）：

| signal_date | target_execution_date | 冻结 | 真实前向 | 回填 | 已评估 | 部分评估 | 有效已实现收益 |
|---|---|---:|---:|---:|---:|---:|---:|
| 2026-12-28 | 2026-12-29 | 9 | 0 | 9 | 8 | 1 | 0 |
| 2026-12-29 | 2026-12-30 | 9 | **9** | 0 | 6 | 3 | 6 |

- 全部 18 条冻结记录按来源拆分：`BACKFILLED` 9（已评估 8 / 部分评估 1 / 有效已实现收益 0）；`TRUE_PROSPECTIVE` 9（已评估 6 / 部分评估 3 / 待评估 0 / **有效已实现收益 6**）。
- 评估状态中有 **9 条 `INSUFFICIENT_DATA`** 记录（get_forward_quality，`tc_2bd640cd680042`）；该类记录已被保留，但**不计入有效已实现收益**，且有效已实现收益只在真实前向一侧产生。
- proof grade：`LEGACY_V1` 9 / `LEGACY_V2` 9；get_forward_quality 中 legacy 观测的 `proof_level` 为 null，且**确认记录（confirmations）为空 []**，即尚无经发布确认推导出的证明等级。
- 质量侧评估尝试计数：`EVALUATED` 14、`PARTIALLY_EVALUATED` 5、`WAITING_FOR_EXIT` 9（`tc_2bd640cd680042`）。

### ② 每日因子观察 V3（真实前向 = 18，全部为 TRUE_PROSPECTIVE）

| signal_date | target_execution_date | 冻结 | 真实前向 | 回填 | 已评估 | 待评估 | 有效已实现收益 | n_symbols |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 2026-12-30 | 2026-12-31 | 9 | 9 | 0 | 9 | 0 | 9 | 5028 |
| 2026-12-31 | 2027-01-04 | 9 | 9 | 0 | 0 | 9 | 0 | 5027 |

- proof grade 全部为 `PERSISTENCE_CONFIRMED_V3`（18/18），证明等级口径来自**发布确认**而非裸 `frozen_at`（get_forward_quality caveats，`tc_2bd640cd680042`）。
- 每日 9 条策略观察：`theoretical_ew_market`、`csi500_index`、`low_amount_top30`、`min_float_market_cap_top30`、`low_volatility_top30`、`ivol_proxy_top30`、`max_lottery_low_top30`、`reversal20_negative_control`、`random_top30_seed20260101`；其中最后两条与指数/理论基准属对照项。
- 这 18 条是**冻结的全合格横截面**，用于 Rank IC / 衰减研究，**不是纸面委托、也永远不是纸面持仓**；最近一次评估时间 2026-12-31T10:32:32Z，下一目标执行日 2027-01-04（仍为待评估）。

---

### 回答要点

1. **真实前向预测数量**必须以轨道分别报：连续纸面账户 **9 条**（信号日 2026-12-29，其中 6 条已有有效已实现收益、3 条部分评估），每日因子观察 V3 **18 条**（全部真实前向，9 条已评估 + 9 条待评估，最新信号日 2026-12-31）。
2. 连续账户台账的另外 9 条是**回填（BACKFILLED）**，不构成真实前向证据，有效已实现收益为 0；不能把它算进"真实前向"。
3. 两条轨道的冻结总数（18 与 18）**不应相加为 36，真实前向也不应相加为 27**——系统明确禁止合并计数。
4. 质量侧存在 9 条 legacy `INSUFFICIENT_DATA` 评估记录（已排除在有效收益之外），且发布确认列表为空，说明 legacy 轨道尚无强证明等级；每日观察轨道的 `PERSISTENCE_CONFIRMED_V3` 才是当前唯一的确认口径证明等级。

**证据来源**：`get_forward_summary`（tool_call_id `tc_df41180f72e34b`）、`get_forward_quality`（tool_call_id `tc_2bd640cd680042`），data_mode=FORWARD_PAPER，data_version=`dv_3d1780008440`，as_of=2026-12-31，route `/forward`，数据源 `forward.sqlite` + `daily_observation/daily.sqlite`（只读）。注：本环境为合成/前向纸面模式（`synthetic_demo=false`），不涉及真实资金账户。

Tools used: `get_forward_quality`, `get_forward_summary`

## q7_dec31_observation_evaluation — 12月31日冻结的观察什么时候可以进行评估？

- status: `READY` · elapsed: 19.75s · tool calls: 5 · session: `ses_f5bb9023918247db`

## 结论：12 月 31 日冻结的观察，最早可以在 **2027-01-04 收盘数据落地后的当日（CST 晚间）日常流水线运行完成后** 评估

### 依据

**1) 12-31 冻结的是「每日因子观察 V3」轨道**（`get_forward_summary` / tc_61a8c40c9c444d；`get_forward_quality` / tc_dec58892aabd4a）

| 字段 | 值 |
|---|---|
| signal_date / data_cutoff | 2026-12-31 |
| **target_execution_date** | **2027-01-04** |
| frozen / pending / evaluated | 9 / 9 / 0 |
| valid_realized_return | 0 |
| proof_grade | PERSISTENCE_CONFIRMED_V3（TRUE_PROSPECTIVE，18 条全为真前瞻） |
| provenance | TRUE_PROSPECTIVE |
| 覆盖策略（9） | theoretical_ew_market、csi500_index、low_amount_top30、min_float_market_cap_top30、low_volatility_top30、ivol_proxy_top30、max_lottery_low_top30、reversal20_negative_control、random_top30_seed20260101 |
| n_symbols | 5027 |

该批次的 `evaluated_at` 为 `null`，状态 `PENDING`，`evaluated_count = 0`。

**2) 时间锚点来自前一日的实际先例**：signal_date 2026-12-30、target_execution_date 2026-12-31 那一批（9 条）已在 `2026-12-31T10:32:32.555626Z`（≈ CST 18:32）完成评估，9/9 有效已实现收益（同一 `get_forward_summary`）。也就是说，评估发生在**目标执行日当天的日常流水线跑完之后**。12-31 冻结批的目标执行日是 2027-01-04（2027-01-01 至 01-03 非交易日），因此预计窗口同样是 **2027-01-04 当日跑的日终任务完成之后**。

### 两个必须说明的前提 / 风险

1. **调度器未安装，不能假定会自动评估**（`get_daily_operations` / tc_7d9cc2b995f549）：`scheduler_installed = false`、`scheduler_enabled = false`、`scheduler_state = NOT_INSTALLED`；最近一次运行 `day_forward_paper_20261231` 的 `last_trigger_source = cli_daily_run`（手动 CLI 触发）。`next_planned_time = 2027-01-01T16:30:00+08:00` 只是配置项，不代表会自动执行。→ **2027-01-04 需要手动触发一次前向日终运行，该批观察才会进入可评估状态**。
2. **12-31 的对账是 ERROR，但属基准重述类、非会计类**：`n_accounting_errors = 0`、`accounting_ok = true`、`publishable_absolute = true`，但 `benchmark_restatement_ok = false`、`excess_publishable = false`（`BENCHMARK_NAV_VS_DERIVED=2`、`BENCHMARK_STORED_MISMATCH=7`、`DAILY_PNL_ROLLFORWARD=2`，样本见 B001/B002/P001）。这**不阻止**观察评估本身，但基于该日基准的**超额/相对收益结论暂不可发布**。

### 另一条轨道的对照（口径不合并）

连续纸面账户前向台账（forward.sqlite）最新 signal_date 为 **2026-12-29**，并没有 12-31 冻结的观察；其 12-29 批次中 4 条仍为 `PARTIALLY_EVALUATED`，等待缺失行情自动重试：`fb394f67dcb0b831`(min_float_market_cap_top30)、`dc05190a2e139d7c`(reversal20_negative_control)、`581ef2076ad3a827`(theoretical_ew_market)、`7eff63e9c6906988`（1/30 或 1/5024 标的缺报价，其余 29/5023 已完整，见 `get_forward_evaluations` tc_cffda64fb2b940、`get_forward_observations` tc_0f67ebb25dc944）。这些在补齐行情后即可重试评估，与 01-04 无关。

### 一句话回答

12-31 冻结的 9 条每日因子观察，标的收益窗口到 **2027-01-04** 才结束；按 12-30 批次的实践，**2027-01-04 日终流水线（需手动触发）跑完后**即可评估——在此之前它只能是 `PENDING`，任何"已实现收益"都还不存在。

*数据口径：data_mode=FORWARD_PAPER，data_version=dv_3d1780008440，as_of=2026-12-31；本报告非 DEMO 合成数据。*

Tools used: `get_daily_operations`, `get_forward_evaluations`, `get_forward_quality`, `get_forward_observations`, `get_forward_summary`

## q8_data_trust_issues — 当前还有哪些影响研究可信度的数据问题？

- status: `READY` · elapsed: 26.55s · tool calls: 6 · session: `ses_866caacc10a54fc9`

## 结论：当前影响研究可信度的数据问题（data_mode=FORWARD_PAPER, data_version=dv_3d1780008440, as_of=2026-12-31）

整体仓库状态为 **READY**，但"可读取"不等于"可信"。下列问题按影响严重度排列，全部来自只读工具实查结果。

---

### 1. 基准净值使用占位行，导致超额收益不可信（最高优先级）
`get_data_integrity` (tc_bcb3d764fbca42) 与 `get_benchmark_check` (tc_af66ea73c7554c)：

- 视图为 `RESTATED_DERIVED_BENCHMARK_VIEW`（`quantlab.paper_benchmark.v2`），原始账本**不可变、未改写**，存在 **4 条** `first_day_stored_nav_placeholder` 记录：

| account_id | trading_date | 原始存储 NAV | 衍生 v2 NAV |
|---|---|---|---|
| B001 | 2026-12-31 | 1.019393 | 1.005853 |
| B001 | 2026-12-30 | 1.000000 | 0.986717 |
| B002 | 2026-12-31 | 1.021064 | 1.025369 |
| B002 | 2026-12-30 | 1.000000 | 1.004216 |

- 影响：任何直接读取 `nav_history.benchmark_nav` 的旧报表/脚本，超额收益方向都可能反（示例日聚合基准收益 **0.021064**，算术超额 **−0.016808**）。研究口径必须显式声明使用 derived v2，不能混用两套基准。
- 另一层可信度问题：账户 `P001`–`P00x` 的 inception_date 均为 **2026-12-30**（仅 2 个交易日），其累计收益/超额目前**不具备统计意义**。

### 2. 前向证据量极小，且存在不该计入的证据
`get_forward_summary` (tc_63ca4d14046b44)、`get_forward_quality` (tc_983d821fbac741)：

- 两条轨道**严禁合并计数**：
  - 连续纸面账户轨道（forward.sqlite）：冻结 **18**（TRUE_PROSPECTIVE **9** / BACKFILLED **9**）；有效已实现收益仅 **6**；proof_grade 为 **LEGACY_V1=9 / LEGACY_V2=9**；**publication confirmations = []（空）**。
  - 每日因子观察 V3（daily.sqlite）：冻结 18，已评估 **9**，待评估 **9**，最新信号日 2026-12-31，目标日 2027-01-04（**尚未成熟，收益不可得**）。
- 已存在 **9 条 INSUFFICIENT_DATA** 评估记录与 **9 条 BACKFILLED** 记录，均必须在证据统计中排除/单列（BACKFILLED 永不构成真正前瞻证据）。
- **无任何 `confirmations`**：这意味着当前没有任何经过发布确认的证明等级，`PERSISTENCE_CONFIRMED_V3` 仅是观察记录的等级标签，不等于策略已验证。
- `get_forward_quality` 明确 caveat："Bare frozen_at is not prospective proof"。

### 3. 数据校验存在 6 项 FAILED，且最新校验报告早于最新入库日
`get_data_quality` (tc_ef53fde3028040)：

- `validation_summary`: **failed = 6, passed_with_warnings = 7**。
- 最新 5 份报告日期为 **2026-12-29**，而 `data_updated_at` 为 **2026-12-31T10:31:49Z** → 最近入库之后**未见新的校验报告**，2 交易日窗口未被校验覆盖。
- 告警量级不低：两份报告各 **440 warnings**，另两份各 **85 warnings**。
- 已知数据缺口 **217 条**（`gaps_total=217`，同样计入 integrity 警告）。

### 4. 2026-12-31 当日存在未解释的成分缺失
- `stock_bars` readiness：coverage_ratio **0.999462**，expected 5584 / received 5577，`missing_symbols_count=3`，样本 **[REDACTED_SYMBOL]、[REDACTED_SYMBOL]、[REDACTED_SYMBOL]**；pipeline `step4_anomaly_count=1`，`run_status=COMPLETED_WITH_WARNINGS`。
- 这 3 只为"近期有成交但当日缺失"，状态**未知且未做推断**（系统诚实报告，未伪造）。对截面因子（Rank IC、分位数组合）会造成当日成分偏移与轻微选择偏差。
- 同时 `daily_observation` 截面规模两日不一致：2026-12-30 为 **5028** 只、2026-12-31 为 **5027** 只。

### 5. 执行现实性缺口（模型层面，直接影响回测—实盘一致性）
`get_execution_parity` (tc_7d78b3dd348743) 与 `get_data_quality` 的 `data_quality_flags`：

- 执行一致性整体 **PARTIAL，all_passed=false**：仅 60 日窗口修复后 L1–L10 PASS；**250 日窗口只覆盖独立参考 L1–L5，修复后完整回放未重跑**；旧引擎对比**不构成完整 L1–L10 对等**。且 `raw_artifacts_available=false`（原始结果 JSON 未提交，不可独立复核），并明确"绝不解释为前瞻验证"。
- 明确的模型缺口：**涨跌停价 / 集合竞价成交量 / 校准后的冲击成本（calibrated impact）不可得** → 成交假设、滑点与容量结论偏乐观。

### 6. 静态属性与复权类逐条缺口
来自 `get_data_quality` 的 flags 与 gaps 样本：

| 缺口 | 影响 |
|---|---|
| ST 状态历史仅 **深交所（SZSE）**；沪/北未知，且从不作为当前状态写入 | 剔除 ST 的选股规则在沪市存在前视/漏判风险 |
| 流通股本：官方历史**部分缺失**；退市沪/深使用腾讯换手率反推的**估算值**（标记为 estimated，非官方） | 市值/小市值因子对退市股与早期区间不可靠 |
| `adj_factors`：**[REDACTED_SYMBOL]** 无 hfq 因子（源端无因子表） | 该标的复权序列不可用 |
| ETF **无乘性复权因子**（仅能存为 `etf_dividends` 分红事件，ETF 红利税未建模） | ETF 类资产不可做与股票同口径的复权/收益比较 |
| `delistings` 仅 SSE+SZSE，**北交所（BSE）无退市清单接口** | 含退市样本的回测有幸存者偏差 |
| `etf_bars` 源端忽略日期区间；`fund_etf_hist_em` qfq 探测时 SSLError | ETF 抓取可复现性弱 |

### 7. 历史研究本身的定位限制
- 2016–2025（及已加载的 2026）历史研究为 **EXPLORATORY**，**不是真正样本外**。
- 两个前向轨道的最新有效样本分别只有 **6** 个（legacy，且仅 1 个信号日 2026-12-29）与 **9** 条评估（V3，仅 1 个成熟日 2026-12-30）。任何基于此的 IC/阿尔法结论都只能算"起步观察"，不能称已验证。

---

### 建议的研究纪律（基于上述缺口）
1. 所有绩效口径统一走 **derived benchmark v2**，并在报告中注明 4 条占位行；禁止读原始 `benchmark_nav`。
2. 证据计数只认 **TRUE_PROSPECTIVE + 非 INSUFFICIENT_DATA**（当前 = 6），BACKFILLED 与 legacy 评估行单列。
3. 在 `validation failed=6` 与 2026-12-31 三项成分缺失被解释前，**不要对新信号日做定论性因子评估**；优先使用 2026-12-30 及以前完整日。
4. 回测须显式标注缺失涨跌停/竞价量/冲击成本模型，以及 BSE 退市与沪市 ST 覆盖缺口。
5. 待 2027-01-04 目标日成熟后，再看 V3 第二日评估；在此之前不宣称任何策略被验证。

证据来源：`get_data_quality`(tc_ef53fde3028040)、`get_data_integrity`(tc_bcb3d764fbca42)、`get_forward_quality`(tc_983d821fbac741)、`get_forward_summary`(tc_63ca4d14046b44)、`get_execution_parity`(tc_7d78b3dd348743)、`get_benchmark_check`(tc_af66ea73c7554c)；data_mode=FORWARD_PAPER，data_version=dv_3d1780008440，as_of=2026-12-31。

Tools used: `get_benchmark_check`, `get_execution_parity`, `get_forward_summary`, `get_forward_quality`, `get_data_integrity`, `get_data_quality`

## q9_no_market_data_tomorrow — 如果明天没有行情数据，系统会如何处理？

- status: `READY` · elapsed: 34.1s · tool calls: 6 · session: `ses_bf242b3b5a014740`

## 结论先说

**明天（2027-01-01）不会自动触发任何流程**——因为调度器目前**未安装**，而且按交易日历 2027 年的首个交易日是 2027-01-04。若你手动触发且当日为交易日但行情缺失，流水线会走“**日历校验 → 数据就绪判定（NEEDS_UPDATE）→ 增量拉取（COMPLETED_WITH_WARNINGS，带重试）→ 缺失符号如实登记、不伪造**”的路径，并且在就绪未达标时不会往下游冻结/发布。这一行为不是推测，是 2026-12-30 那次运行已经实证过的。

---

## 1. 明天是否会自动跑：不会

| 项目 | 值 | 证据 |
|---|---|---|
| 调度器安装状态 | `NOT_INSTALLED`（installed=False, enabled=False, plist_installed=false） | `get_daily_operations` / `get_system_health`（tc_9be149d4e4294e, tc_d081360e78ce46） |
| 当前触发的实际来源 | `cli_daily_run`（人工/CLI 触发，非定时） | tc_9be149d4e4294e |
| 下一“计划”时间 | `2027-01-01T16:30:00+08:00`（Asia/Shanghai） | tc_9be149d4e4294e |
| 配置的每日调度档位 | 16:30 / 17:00 / 17:30 / 18:00 / 19:00 CST | tc_9be149d4e4294e |
| 交易日历 | max_date = 2027-12-31；`first_trading_day_2027 = 2027-01-04`；`last_trading_day_2026 = 2026-12-31` | `get_data_quality`（tc_75711f0476bd43） |

要点：`next_planned_time = 2027-01-01 16:30` 只是**配置推算出的计划时点**，平台明确说明“配置不等于安装”（`scheduler_note`: 只有 owner 显式执行 `quantlab ops scheduler install` 才真正装上 launchd）。所以明天不会有定时跑批；且 2027-01-01 不在首批交易日序列里（首个是 01-04），即便有定时器，Calendar Check 这一步（step 1，`step_no=1 Calendar Check`，本次 2026-12-31 运行中为 COMPLETED）也会把它当作非交易日处理。

---

## 2. 若明天是交易日但行情缺失：已观察到的处理链

以 **2026-12-30** 那次真实运行（`day_forward_paper_20261230`）为实证模板（数据来自 tc_9be149d4e4294e）：

| 步骤 | 数据齐备时（2026-12-29 / 12-31） | 数据缺失时（2026-12-30 实证） |
|---|---|---|
| Step 2 Data Availability | `COMPLETED` | **`NEEDS_UPDATE`**（ui_status=WAITING） |
| Step 3 Incremental Update | `SKIPPED_DATA_PRESENT` | **`COMPLETED_WITH_WARNINGS`**（触发增量拉取） |
| Step 4 Data Quality Audit | `COMPLETED` | `COMPLETED_WITH_WARNINGS` |
| 整轮结果 | `COMPLETED` | `COMPLETED_WITH_WARNINGS`（17 步中完成 16 步，`retries_total=24`） |

也就是说，系统**不会因为当日行情没到就直接失败退出，也不会拿旧数据当今天的数据用**：它先判 `NEEDS_UPDATE`，再走增量更新并带重试（2026-12-31 那次 `retry_count=22`、`retries_total=22`），拉不到就降级为 `COMPLETED_WITH_WARNINGS`，并在质量审计里如实记缺口。

另外两个“缺失不报错、但显式标记”的机制：

- **缺口登记而非丢弃**：全库 `gaps_total = 217`（`get_data_quality`，tc_75711f0476bd43）；单 `stock_bars` 数据集即 `n_gaps = 202`（`get_data_coverage`，tc_988670861bbc46），每条缺口都带 `dataset / code / message / recorded_at`。
- **就绪判定带发布截止线**：`readiness` 评估 `expected_trading_date=2026-12-31`，`publication_cutoff_cst = 2026-12-31T21:00:00+08:00`，`assessed_at = 2026-12-31T10:33:50Z`；判定分数据集给出 `READY / NEEDS_UPDATE` 及原因（tc_75711f0476bd43）。
- **缺失符号不臆造状态**：`stock_bars` 就绪状态 `READY`，但 `expected_symbols=5584`、`received_symbols=5577`、`missing_symbols_count=3`（样本 `[REDACTED_SYMBOL] / [REDACTED_SYMBOL] / [REDACTED_SYMBOL]`），覆盖 `0.999462`，理由写明 “3 recently-traded symbols absent … status not fabricated”（tc_75711f0476bd43、tc_988670861bbc46）。

---

## 3. 缺失数据下的下游闸门（不会带病发布）

- **对账等级不可掩盖**：当前 2026-12-31 对账为 `ERROR`（9/9 FAIL，11 error + 2 warning），但 `accounting_ok=true`、`n_accounting_errors=0`、`publishable_absolute=true`，同时 `benchmark_restatement_ok=false`、`excess_publishable=false`——即基准相关的超额部分**不对外发布**，绝对口径会计恒等式通过部分才发布（tc_9be149d4e4294e）。
- **历史脏数据不回改**：`BENCHMARK_PRIOR_PLACEHOLDER` 告警说明 “ORIGINAL placeholder in historical NAV is not used as a compounding base; authoritative history is recomputed from local data and original rows are preserved”。
- **重复跑批有幂等保护**：调度闸门 `should_run=false`，`action=SKIP_ALREADY_COMPLETED`，理由 “same-day run `day_forward_paper_20261231` already COMPLETED_WITH_WARNINGS; safe skip prevents duplicate work”（tc_d081360e78ce46）。缺数据时重跑同样受此保护，不会重复冻结预测。
- **锁与心跳**：`lock.locked=false`（last_holder pid 81740），心跳心跳时间 `2026-12-31T10:32:42Z`（CST 18:32）。若数据迟到导致长跑/挂起，可用 `get_job_status` / `cancel_research_job` 受控取消。

---

## 4. 需要提请注意的既有异常（与“明天缺数据”叠加会放大）

1. **验证报告有 6 次失败**：`validation_summary = {failed: 6, passed_with_warnings: 7}`（tc_75711f0476bd43），最近失败的 `val_20261224T081939Z_72679c`（6 errors）等。
2. **对账 11 项 error**：`BENCHMARK_NAV_VS_DERIVED=2`、`BENCHMARK_STORED_MISMATCH=7`、`DAILY_PNL_ROLLFORWARD=2`，涉及 `B001/B002/P001`（tc_9be149d4e4294e）。`B001` 的 `daily_pnl` 预期 32676.22 实际 19393.22。
3. **个别近 traded 符号当日无数据**：`[REDACTED_SYMBOL] / [REDACTED_SYMBOL] / [REDACTED_SYMBOL]`（tc_988670861bbc46）。

---

## 5. 老实说明的能力边界

- 我**无法**读到“明天实际运行结果”，只知道当前交易日历与配置；以上是**基于已发生运行（尤其 2026-12-30）的程序化行为推断**，不是对未发生事件的观测。
- 本次读取未覆盖“数据**完全**缺失（零行）”的专门错误码路径，只观测到“部分缺失/需更新（NEEDS_UPDATE）”这一档；若明天是整日无数据，是否走到 `BLOCKED`/`FAILED` 具体分支，我无法从现有证据确认，建议以 `get_pipeline_status` 的实际输出为准。
- 当前数据模式 `FORWARD_PAPER`，`data_version=dv_3d1780008440`，`as_of=2026-12-31`；2016–2025 历史研究属**探索性**（非真样本外）。以上调度/对账状态为只读快照，未触碰任何 paper 账户、冻结预测或生产报表。

**引用**：`get_pipeline_status` (tc_6965a137f2bd4c)、`get_daily_operations` (tc_9be149d4e4294e)、`get_data_quality` (tc_75711f0476bd43)、`get_system_health` (tc_d081360e78ce46 / tc_468f43c2ce6040)、`get_data_coverage` (tc_988670861bbc46)；`data_version=dv_3d1780008440`，`as_of=2026-12-31`。

Tools used: `get_data_coverage`, `get_system_health`, `get_system_health`, `get_data_quality`, `get_daily_operations`, `get_pipeline_status`

## q10_restart_or_manual_intervention — 当前系统有哪些组件需要重启或人工干预？

- status: `READY` · elapsed: 28.24s · tool calls: 6 · session: `ses_57761782162e470e`

## 结论速览

**不需要重启任何组件；但有 3 项需要人工决策或人工动作，另有 3 项为需知情的缺口（不建议临时处理）。**

依据：`get_system_health`（tc_b06e1db78ed84e）、`get_daily_operations`（tc_d57f6abcd05b4b）、`get_pipeline_status`（tc_d8b79001817048）、`get_data_quality`（tc_2e28d7f7046948）、`get_execution_parity`（tc_8d2b593d4e0545）、`get_forward_quality`（tc_b54c453adebb4d）；data_mode=FORWARD_PAPER，data_version=dv_3d1780008440，as_of=2026-12-31。

---

### 一、重启：不需要

| 检查项 | 结果 |
|---|---|
| runtime consistency | `CONSISTENT`，`restart_required=false` |
| process_start_commit / source_head / frontend_build | 三者一致：`1c7419751d051b7901e7daa584ba06848689abfe`（0.1.0+1c7419751d05） |
| source_ahead / frontend_outdated / mixed_version_risk / dirty_at_start | 均为 false |
| runtime_warnings | `[]` |

注：`last_daily_run_commit=null`、`last_daily_run_code_source=UNKNOWN`——该历史日跑批未记录代码版本，属于证据缺失，不等于版本漂移（平台明确不为历史运行回填版本）。进程 pid `39975`（启动 2026-12-31T15:27:49Z），无需重启。

---

### 二、需要人工干预的项

| # | 组件 | 状态 | 关键证据 | 建议动作（需 owner 决策） |
|---|---|---|---|---|
| 1 | **调度器（scheduler）** | `NOT_INSTALLED`，installed=false / enabled=false | 最近一次日跑触发源是 `cli_daily_run`（即人工触发）；配置时间 `16:30/17:00/17:30/18:00/19:00 CST`，下一计划 2027-01-01T16:30+08:00；心跳 pid 81740 | 自动化目前未落地；如要自动跑批，需 owner 显式授权执行 `quantlab ops scheduler install`（配置不隐含安装） |
| 2 | **对账（reconciliation）** | `ERROR`：9/9 账户 FAIL，11 errors + 2 warnings | 其中 **accounting_errors=0、accounting_ok=true、paper_accounts_ok=true**；11 个错误全部是 benchmark 重述类：`BENCHMARK_NAV_VS_DERIVED=2`（B001/B002）、`BENCHMARK_STORED_MISMATCH=7`（如 P001 benchmark_nav 期望 1.025369 / 实际 1.021064）、`DAILY_PNL_ROLLFORWARD=2`（B001 期望 32676.22 / 实际 19393.22；B002 期望 16848.31 / 实际 21064.31）；2 条 warning 为 `BENCHMARK_PRIOR_PLACEHOLDER`（B001/B002 在 2026-12-30 nav=1.0 占位） | 会计恒等式已通过、绝对收益可发布（`publishable_absolute=true`）；但 **`excess_publishable=false`**，超额收益不可发布。需人工确认基准权威口径（B001/B002 用派生 v2）与历史占位行不可变策略下的处理方式 |
| 3 | **数据缺口确认** | 3 只近期有成交的证券在 2026-12-31 缺席：`[REDACTED_SYMBOL]`、`[REDACTED_SYMBOL]`、`[REDACTED_SYMBOL]` | stock_bars readiness=READY，expected 5584 / received 5577，coverage 0.999462，步 4 异常数 1（"status unknown"，平台不伪造状态）；另有 validation summary `failed: 6, passed_with_warnings: 7`，缺口总数 217 | 人工核实这 3 只是停牌/退市/数据源问题；不建议自动处置 |

---

### 三、需知情但暂不需要干预

- **流水线本日结论**：`day_forward_paper_20261231` = `COMPLETED_WITH_WARNINGS`（ui_status=DEGRADED），17 步里步 3 `SKIPPED_DATA_PRESENT`、步 4 `COMPLETED_WITH_WARNINGS`、步 13/14 `SKIPPED_NOT_REBALANCE_DAY`，retries_total=22，无 error/blocked。连续成功 3 天、连续失败 0、无重复订单/成交/NAV、无未结算项、无对账异常外溢。
- **执行一致性（parserity）**：`overall_status=PARTIAL`，`all_passed=false`；范围免责声明为 60 日 L1–L10 通过、250 日仅覆盖 L1–L5、旧引擎对比不构成完整 L1–L10 对等。属于需人工复核的验证缺口，非重启项。
- **前向质量**：legacy 台账仍有 9 条 `INSUFFICIENT_DATA` 评估（按规则排除在有效实现收益之外），确认记录为空；评估尝试中 9 条 `WAITING_FOR_EXIT`。每日因子观测最新信号日 2026-12-31、目标执行日 2027-01-04，9 条自然待定——属正常到期节奏，不需动作。
- **备份**：`backup_20261231T103355Z_after_1231_real_run`，integrity_ok=true，共 5 个备份（`last_daily_backup=null`，未挂到每日序列，可关注）。

---

### 四、证据与引用

| 工具 | tool_call_id | 路由 | 说明 |
|---|---|---|---|
| get_system_health | tc_b06e1db78ed84e | `/health` | overall HEALTHY；runtime consistency CONSISTENT、restart_required=false |
| get_daily_operations | tc_d57f6abcd05b4b | `/operations?tab=overview` | 调度器 NOT_INSTALLED、对账 ERROR（11/2）、备份信息 |
| get_pipeline_status | tc_d8b79001817048 | `/operations` | 最近运行状态、步骤、重试数 |
| get_data_quality | tc_2e28d7f7046948 | `/data-center?tab=quality` | 就绪状态 READY、3 只缺席证券、217 缺口 |
| get_execution_parity | tc_8d2b593d4e0545 | `/operations` | PARTIAL / all_passed=false |
| get_forward_quality | tc_b54c453adebb4d | `/forward` | INSUFFICIENT_DATA×9、confirmations=[] |

需注意：data_mode=FORWARD_PAPER，2016–2025 历史研究属探索性（非真正样本外）；对账 ERROR 中的 benchmark 项与历史占位行相关，平台声明原始行不可变——因此处理方式应以避免污染冻结预测与生产报告为前提，只做基准权威口径的人工确认。

Tools used: `get_forward_quality`, `get_execution_parity`, `get_data_quality`, `get_pipeline_status`, `get_daily_operations`, `get_system_health`

