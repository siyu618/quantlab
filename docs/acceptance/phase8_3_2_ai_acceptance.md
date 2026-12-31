# Phase 8.3.2 Real AI Assistant Acceptance (live isolated server, real Claude Code)

- Generated: 2026-12-31T13:48:20.913305Z
- Server: `http://127.0.0.1:8790` (isolated deployment, production data copied read-only)
- Runtime: `claude_code` (real adapter; no mock)
- Questions: 10 · answered 10 · with tool calls 10 · total tool calls 40
- Redaction: 6-digit security/index codes are replaced with `[REDACTED_SYMBOL]` in answers and tool records; aggregate counts, dates and account ids (P/B/D) preserved.
- Answers are recorded verbatim (except secret/path/ticker redaction) — never hardcoded; each question created a fresh session.

## q1_runtime_version — 当前 QuantLab 实际运行的版本是什么？与 Git HEAD 是否一致？

- status: `READY` · elapsed: 9.55s · tool calls: 1 · session: `ses_f56b713654104dcd`

## 结论

**当前实际运行的版本是 `0.1.0+4fd322309112`，其 commit 与 Git HEAD 的 commit 指向同一提交，一致性状态为 `CONSISTENT`，因此无需重启服务。** 但有一个需要说明的例外：**进程启动时和当前源码工作区都处于 dirty 状态（有未提交的改动）**，因此"版本号一致"并不等于"运行代码可以逐字节复现"。

## 证据明细

| 项目 | 值 |
|---|---|
| 加载进程版本（code_version） | `0.1.0+4fd322309112` |
| 进程启动 commit | `4fd322309112322f8ead58bfdf789bdfccdf888a` |
| 源码 Git HEAD commit | `4fd322309112322f8ead58bfdf789bdfccdf888a` |
| 前端构建 commit | `4fd322309112322f8ead58bfdf789bdfccdf888a` |
| 分支 | `siyu618/phase8-3-2-runtime-operations` |
| 构建 ID / 时间 | `4fd322309112-2026-12-31T13:47:56.[REDACTED_SYMBOL]Z` |
| 部署 ID | `rel_20261231T[REDACTED_SYMBOL]Z_4fd32230` |
| 进程启动时间 / PID | `2026-12-31T13:48:02.[REDACTED_SYMBOL]Z` / 91329（CPython 3.11.5，Darwin，production） |
| 一致性状态 | `CONSISTENT`（consistent=true，source_ahead=false，frontend_outdated=false，mixed_version_risk=false，restart_required=false，warnings 为空） |
| package_version | `0.1.0` |
| 执行模型版本 | `THEORETICAL_OPEN_V2` |
| strategy_version | `1.0.0` |
| config_hash | `2b7a65e1898cd8c31a2538d2ad8fc69a35183a21cbd0b3b807b2ad2f7485fcb8` |
| data_version | `dv_3d1780008440` |

## 需要特别注意的两点情况

1. **由未提交改动产生的脏工作区（Dirty 状态）**
   - `process_start_dirty = true` 且 `source_dirty = true`。
   - 含义：API、前端和源码 HEAD 的 commit 完全一致，但磁盘上的工作区包含尚未提交的修改；这些修改在进程启动那一刻就已经存在，并随该进程一起被加载。因此 `CONSISTENT` 只能说明"没有版本滞后的混合风险"，不能证明"运行代码等价于该 commit 的干净快照"。如果需要严格审计或复现，应当提交或清理改动，并重新部署（重新部署后会生成新的 `build_id` / `deploy_id`）。

2. **当日每日运行的版本证据为 UNKNOWN**
   - `last_daily_run_commit = null`，`last_daily_run_code_source = "UNKNOWN"`。
   - 最近一次每日运行：`run_id = day_forward_paper_20261231`，`run_date = 2026-12-31`，状态 `COMPLETED_WITH_WARNINGS`，`data_version = dv_3d1780008440`，`config_hash = 2b7a65e1…`（与当前配置一致）。
   - 按工具说明，历史运行中未记录版本证据的，一律不回溯补填为 `UNKNOWN`。因此"今天的 daily run 由哪个 commit 产生"目前没有确证记录，不能据此断定它就等于当前 HEAD；只有 `config_hash` 和 `data_version` 能与当前环境对齐。

## 引用

- 工具：`get_runtime_identity`，`tool_call_id = tc_f1ac9f3e197a44`
- data_mode：`FORWARD_PAPER`；data_version：`dv_3d1780008440`；as_of：`2026-12-31`
- 路由：`/operations?tab=health`
- 说明：该工具返回的是"进程启动快照 + 当前磁盘 HEAD + 前端 build-info.json"的对比结果，并非仅依据 commit 字符串推断的结论。

补充：本次调用只涉及只读的运行身份查询，未触发任何研究或回测作业，也未改动任何账户或数据。

Tools used: `get_runtime_identity`

## q2_dec31_settlement_version — 12月31日模拟账户实际使用哪个版本结算？

- status: `READY` · elapsed: 35.29s · tool calls: 6 · session: `ses_b500c9dbd3fa48a4`

## 结论

**12月31日模拟账户（7 个 PAPER 账户）的结算记录中，无法确认其代码版本（commit）——运行清单明确标注 `code_version = UNKNOWN`（inferred，无记录证据）。可确认的是结算所用的执行模型/策略/配置/数据版本。**

## 一、可确认的结算版本要素（run_id = `day_forward_paper_20261231`）

| 版本要素 | 实际值 | 来源 |
|---|---|---|
| 执行模型版本 | `THEORETICAL_OPEN_V2` | get_run_manifests / get_daily_operations |
| 策略版本 | `paper_continuous_v1__6ba0c2406808` | get_run_manifests |
| 配置哈希 config_hash | `2b7a65e1898cd8c31a2538d2ad8fc69a35183a21cbd0b3b807b2ad2f7485fcb8` | get_daily_operations |
| 数据版本 data_version | `dv_3d1780008440` | get_daily_operations |
| 运行区间（UTC） | 2026-12-31T09:39:17Z → 10:32:37Z | get_daily_operations |
| 状态 | `COMPLETED_WITH_WARNINGS`（步骤 17/17 完成，step 4 数据质量降级；step 11 账户对账标记 COMPLETED） | get_daily_operations |
| 代码版本 code_version | **UNKNOWN**（manifest `inferred=true`，`task_execution_version_provenance=UNKNOWN`） | get_run_manifests (tc_893070916a3845) |

## 二、为什么不能把当前运行版本当作“结算版本”

- 当前加载进程：`0.1.0+4fd322309112`，commit `4fd322309112322f8ead58bfdf789bdfccdf888a`，**进程启动于 2026-12-31T13:48:02Z**（get_runtime_identity, tc_85e69e3a09754a）。
- 12月31日结算已在该进程启动前约 3 小时（10:32:37Z）**结束**。因此该 commit 是“现在加载的版本”，不是“当时跑结算的版本”。
- 运行时身份也显式声明：`last_daily_run_commit = null`，`last_daily_run_code_source = UNKNOWN`，并注明“历史运行无记录证据的版本一律记为 UNKNOWN，绝不回填”。
- `get_pipeline_status` 中 run_state 显示的 `code_version: 0.1.0+4fd322309112`，其 `version_source = PROCESS_START_SNAPSHOT`（快照生成于 13:48:51Z）——同样反映的是当前进程，不是结算进程。

> 补充：唯一带有 **RECORDED** 版本证据的 12月31日运行是前台观测冻结 `daily_observation_20261231`（状态 FROZEN，code_version `8eec0dd891b67f6c`，data_version `dv_3d1780008440`，10:32:29Z），那是预测冻结步骤，不是模拟账户结算。

## 三、结算结果的可信度提示（不可忽略）

- 独立账务核验：`reconciliation_result.status = ERROR`，`n_pass=0 / n_fail=9`，`n_errors=11, n_warnings=2`，`paper_accounts_ok=false`（get_account_summary tc_78d4a5fa27534b；get_daily_operations tc_eeef271b[REDACTED_SYMBOL]）。合计口径：7 个 PAPER 账户权益 6,991,399.56、日盈亏 29,633.77 元；但账务合法性标记为不可发布（`publishable_absolute=False, excess_publishable=False`）。
- 基准为 `RESTATED_DERIVED_BENCHMARK_VIEW`（quantlab.paper_benchmark.v2），因 B001 first-day placeholder 被保留（stored nav 1.[REDACTED_SYMBOL] vs derived 1.[REDACTED_SYMBOL]），过额为派生重述口径，非原表改写。
- 版本一致性存在冲突：`get_runtime_identity`（13:48:23Z）返回 `CONSISTENT`，而 13:48:51Z 的 `get_pipeline_status` 返回 `RESTART_REQUIRED`（“working tree changed on disk after process start”）。说明在查询间隔内工作区又发生改动，进一步削弱把当前 commit 反推为结算版本的做法。
- 同一数据版本 `dv_3d1780008440` 下，12-30 那次日运行（`day_forward_paper_20261230`，`dv_5d0a2d11d41b`，config_hash `985eee9d…`）的 code_version 同样是 UNKNOWN。

## 四、要拿到确切结算版本的可行动建议（需你授权，我不执行）

1. 若需事后可追溯：恢复/安装 daily pipeline 的 run manifest 记录（当前 `recorded_count=0, inferred_count=5`），使后续结算落盘 code_version。
2. 对 12-31 而言，唯一可判定的版本证据是：`THEORETICAL_OPEN_V2` + `paper_continuous_v1__6ba0c2406808` + config_hash `2b7a65e1…` + `dv_3d1780008440`；如需精确 commit，可按 `get_execution_replay` 在隔离环境中用冻结状态重放该日（重放会标注所用版本），但那是重放，不等同于原始结算进程。
3. 鉴于对账 11 项错误且 `paper_accounts_ok=false`，12-31 的组合绝对收益（0.4257%）与算术超额（-1.6808%）**不建议对外引用**。

**证据引用**：`get_run_manifests`(tc_893070916a3845)、`get_runtime_identity`(tc_85e69e3a09754a)、`get_daily_operations`(tc_eeef271b[REDACTED_SYMBOL])、`get_pipeline_status`(tc_c[REDACTED_SYMBOL]ab52647)、`get_account_summary`(tc_78d4a5fa27534b)；data_mode=FORWARD_PAPER，data_version=`dv_3d1780008440`，as_of=2026-12-31。

Tools used: `get_daily_operations`, `get_pipeline_status`, `quantlab_tool_requests`, `get_run_manifests`, `get_runtime_identity`, `get_account_summary`

## q3_csi500_original_vs_correct — 为什么12月31日中证500的原始累计收益与正确累计收益不同？

- status: `READY` · elapsed: 15.31s · tool calls: 2 · session: `ses_1a3feeff67664470`

## 结论

2026-12-31 中证500（账本基准 `B002`）的“原始累计收益”没算错某一天的价格，而是**漏掉了建账首日 2026-12-30 的基准涨跌**：原始导航账本（`nav_history`）在首日写入的是 `1.[REDACTED_SYMBOL]` 占位值，而基准 v2 衍生视图用本地标准化 `index_bars` 重算，把 12-29 收盘当作基点。所以 12-31 的**单日收益完全一致**（都是 $+2.1064\%$），差异只体现在**净值水平／累计收益**上。

## 证据（tool `get_benchmark_check`, tool_call_id `tc_fa85ac7e170a4a`, data_mode=FORWARD_PAPER, data_version=dv_3d1780008440, as_of=2026-12-31；tool `get_data_integrity`, tool_call_id `tc_864e5afb22aa48`）

| 项目（2026-12-31） | 原始账本存储值 | 基准 v2 衍生/权威值 |
|---|---|---|
| B002 中证500 基准净值 | 1.[REDACTED_SYMBOL] | 1.[REDACTED_SYMBOL] |
| B002 前一日（2026-12-30）基准净值 | 1.[REDACTED_SYMBOL]（占位） | 1.[REDACTED_SYMBOL] |
| 匹配区间日收益 `authoritative_daily_return` | — | 0.021064311388972135 |
| 单位净值口径 | 1.[REDACTED_SYMBOL] → 1.[REDACTED_SYMBOL] | 1.[REDACTED_SYMBOL] → 1.[REDACTED_SYMBOL] |

关键点：

1. **单日收益相同**：`original_stored_nav`=1.[REDACTED_SYMBOL] 与 `derived_nav`=1.[REDACTED_SYMBOL] 的差为 $0.[REDACTED_SYMBOL]$，恰好等于 12-30 的基准涨幅 $1.[REDACTED_SYMBOL]-1=0.4216\%$。衍生口径为 $1.[REDACTED_SYMBOL] / 1.[REDACTED_SYMBOL] - 1 = 2.[REDACTED_SYMBOL]\%$，与权威日收益 `0.021064311388972135` 一致。
2. **原始累计收益=把首日涨幅吃掉了**：原始账本 12-30 记为 `1.0`，因此 12-31 的“累计”看起来等于当天的 $+2.1064\%$；正确口径应从 12-29 收盘起算，累计为 $1.[REDACTED_SYMBOL] \times 1.[REDACTED_SYMBOL] = 1.[REDACTED_SYMBOL]$，即 $+2.5369\%$。
3. **占位行被保留、账本未被改写**：`get_data_integrity` 显示 `historical_placeholders_present=true`，共 **4 条**占位行（`B001`/`B002` 于 2026-12-30 与 2026-12-31 各 1 条，`kind=first_day_stored_nav_placeholder`），`original_paper_db_modified=false`，视图为 `RESTATED_DERIVED_BENCHMARK_VIEW`，计算版本 `quantlab.paper_benchmark.v2`，`benchmark_source=derived v2 from local standardized index_bars/stock_bars (read-only)`。其中 B002 的 12-31 行 `stored_benchmark_nav_is_placeholder=false`（真正占位的是 12-30 的 1.0）。
4. **同源问题也存在于等权市场基准**：`B001` 原始 1.[REDACTED_SYMBOL] vs 衍生 1.[REDACTED_SYMBOL]（前一日原始 1.0 vs 衍生 0.[REDACTED_SYMBOL]），方向相反，属于同一“首日占位”机制。
5. **超额收益不受影响**：账户层面（如 P001 `low_amount_top30`）`benchmark_return`、`arithmetic_excess_return`(-0.0030613)、`geometric_relative_return`(-0.0029982) 均基于**匹配区间 close_to_close 收益**计算，12-31 聚合口径 $+0.4257\%$ vs 基准 $+2.1064\%$、算术超额 $-1.6808\%$ 使用的是同一权威日收益，因此只重述净值水平与累计展示，不改变超额判断。

## 说明与局限

- 数据完整性同时提示 **7 条质量警告**、**217 条已知数据缺口**、`validation.failed=6`、`passed_with_warnings=7`；历史占位行是 `FORWARD_PAPER` 账本的已知限制（保留不改写），并非新发生的行情错误。
- 以上为 `RESTATED_DERIVED_BENCHMARK_VIEW`（read-only 衍生视图）口径；页面若直接读原始 `nav_history`，会看到 1.[REDACTED_SYMBOL] / 1.[REDACTED_SYMBOL] 这类占位净值。
- 引用：`get_benchmark_check` (`tc_fa85ac7e170a4a`)、`get_data_integrity` (`tc_864e5afb22aa48`)，data_version `dv_3d1780008440`，as_of `2026-12-31`，路由 `/paper`、`/operations?tab=health`，涉及主体 `B001`、`B002`、`P001`–`P006`。

Tools used: `get_data_integrity`, `get_benchmark_check`

## q4_two_day_portfolio_vs_csi500 — 七个模拟账户两日累计收益是多少？跑赢中证500了吗？

- status: `READY` · elapsed: 36.47s · tool calls: 4 · session: `ses_2969e222f8644bd8`

## 结论（截至 2026-12-31，FORWARD_PAPER，data_version=dv_3d1780008440）

七个模拟账户（P001–P007）**两日累计亏损 8,600.44 元，累计收益 -0.1229%**；同期中证500（衍生基准 v2，匹配区间）**两日累计约为 +2.5369%**。账户整体**未跑赢**中证500，累计落后约 2.66 个百分点；7 个账户**无单个跑赢**，且 2026-12-31 当日 7 个账户的算术超额收益均为负。

---

### 一、组合层面两日累计（capital-weighted）

| 交易日 | 账户日盈亏(元) | 权益(元) | 当日收益 | 中证500(匹配区间) | 算术超额 | 基准区间 |
|---|---|---|---|---|---|---|
| 2026-12-30（首个交易日） | -38,234.21 | 6,961,765.79 | -0.5462% | +0.4216% | -0.9678% | open_to_close（匹配首日） |
| 2026-12-31 | +29,633.77 | 6,991,399.56 | +0.4257% | +2.1064% | -1.6808% | close_to_close |
| **两日累计** | **-8,600.44** | **6,991,399.56** | **-0.1229%** | **+2.5369%** | 约 **-2.66pp** | — |

- 累计收益来自 tool 字段 `aggregate.cumulative_return = -0.00122863`；中证500 两日累计使用 `authoritative_csi500_nav = 1.[REDACTED_SYMBOL]`（由 12-30 的 1.[REDACTED_SYMBOL] 与 12-31 的 +2.1064% 复合）。逐日算术超额相加仅作近似。
- 12-31 当日无成交（`fee_summary.n_trades = 0`，佣金/印花税/过户费/滑点均为 0），因此当期不存在费用拖累。
- 相对中证500 的几何相对收益（我按工具值复合后计算）：账户 0.[REDACTED_SYMBOL] ÷ 基准 1.[REDACTED_SYMBOL] ≈ **-2.58%**。

### 二、分账户两日累计（相对初始 100 万）

| 账户 | 策略 | 12-30 日盈亏 | 12-31 日盈亏 | 12-31 权益 | 两日累计 NAV | 两日累计收益 | 12-30 超额 | 12-31 超额 |
|---|---|---|---|---|---|---|---|---|
| P001 | low_amount_top30 | -10,558.23 | +17,813.09 | 1,007,254.86 | 1.[REDACTED_SYMBOL] | +0.73% | -1.48% | -0.31% |
| P002 | min_float_market_cap_top30 | -16,159.46 | +7,734.48 | 991,575.02 | 0.[REDACTED_SYMBOL] | -0.84% | -2.04% | -1.32% |
| P003 | low_volatility_top30 | +5,611.18 | -2,198.00 | 1,003,413.18 | 1.[REDACTED_SYMBOL] | +0.34% | +0.14% | -2.33% |
| P004 | ivol_proxy_top30 | -4,215.90 | +12,467.10 | 1,008,251.20 | 1.[REDACTED_SYMBOL] | +0.83% | -0.84% | -0.85% |
| P005 | max_lottery_low_top30 | +5,581.59 | +5,286.42 | 1,010,868.01 | 1.[REDACTED_SYMBOL] | +1.09% | +0.14% | -1.58% |
| P006 | reversal20_negative_control | -4,420.29 | -25,744.10 | 969,835.61 | 0.[REDACTED_SYMBOL] | -3.02% | -0.86% | -4.69% |
| P007 | random_top30_seed20260101 | -14,073.10 | +14,274.78 | 1,000,201.68 | 1.[REDACTED_SYMBOL] | +0.02% | 负（约 -1.83%） | 负（约 -0.66%） |

- 12-30 仅有 P003、P005 相对中证500 取得正超额收益；12-31 **全部 7 个账户超额收益为负**。
- 两日累计有 5 个账户为正收益（P001、P003、P004、P005、P007），但**最高者 P005 也为 +1.09%，仍低于中证500 的 +2.54%**。
- P007 的两项超额收益：工具摘要在截断处未直接给出，这两项数值由绝对收益 12-30 为 -1.4073%、12-31 为 +1.4478%，以及对应当日中证500 匹配收益，按同一算法计算的。

### 三、需要提示的数据质量事项（请勿忽略）

1. **账务核验 ERROR**：`get_account_summary` 摘要显示独立账务核验 `ERROR/level=ERROR（errors=11, warnings=2; publishable_absolute=False, excess_publishable=False）`，因此上述超额数值**不可作为正式发布指标**引用。
2. **盈亏对账不一致**：`get_account_daily_pnl` 的 `reconciliation` 显示 2026-12-31 账户表日盈亏合计 29,633.77 元，而 nav_history（含 B001/B002 基准账户行）合计 70,091.30 元，差 -40,457.53 元，`matches=false`；本回答中“七账户”口径均采账户表口径（仅 P001–P007，不含 B001/B002）。
3. **基准口径**：12-30 为账户首日，使用 open_to_close 匹配区间；12-31 使用 close_to_close。中证500 使用衍生基准 v2（原始存储占位 nav）重算值 1.[REDACTED_SYMBOL]。请勿将 12-30 的 open_to_close 与 close_to_close 直接混用。
4. **样本极短**：仅 2 个交易日（inception 2026-12-30），统计意义有限，不能据此推断策略有效性；且此为模拟/前向纸面账户（FORWARD_PAPER）理论开盘成交，不代表真实可成交性。

---

**证据来源**
- `get_account_summary`（tool_call_id `tc_ae64c532e12249`，as_of 2026-12-31，data_version `dv_3d1780008440`，route `/paper`，source paper.sqlite read-only）
- `get_account_daily_pnl`（`tc_b58c764ec7d149`，同日）
- `get_benchmark_check`（`tc_f3edf71d3e4848`，date 2026-12-31）与（`tc_74ab[REDACTED_SYMBOL]f649`，date 2026-12-30）

Tools used: `get_benchmark_check`, `get_benchmark_check`, `get_account_daily_pnl`, `get_account_summary`

## q5_unattended_automation — 当前系统是否已经实现无人值守自动运行？

- status: `READY` · elapsed: 22.09s · tool calls: 3 · session: `ses_7170e9017f334a5d`

## 结论：**尚未实现无人值守自动运行**

当前系统具备完整的“每日流水线”与调度器**配置**，但调度器**未安装、未启用**，实际运行仍依赖人工触发（`cli_daily_run`）。因此当前属于**可手动一键执行的日常运维流程**，而非无人值守自动运行。

### 一、直接证据：调度器未安装

| 检查项 | 观测值 | 来源 |
|---|---|---|
| 调度器安装状态 | `scheduler_installed = false`，`scheduler_state = NOT_INSTALLED` | `get_daily_operations` (tc_c08281ad2e5241) |
| 调度器启用状态 | `scheduler_enabled = false` | 同上 |
| launchd plist | `plist_installed = false` | `get_pipeline_status` (tc_d7614c3b8d2841)、`get_system_health` (tc_7583d762b5b443) |
| 最近一次运行触发源 | `last_trigger_source = cli_daily_run`（人工/CLI 触发，非定时器） | `get_daily_operations` |
| 心跳进程 | `pid = 81740`，`trigger = cli_daily_run`，`auto_update = false` | 同上 |
| 平台说明 | “configuration does not imply installation；launchd timer 仅在显式执行 `quantlab ops scheduler install` 后才安装/启用” | 同上 |

工具中也明确给出计划时间 `next_planned_time = 2027-01-01T16:30:00+08:00`（Asia/Shanghai），但这是**配置中的计划时刻**，并非已安装定时器的证据；两个工具返回的计划时刻列表也不一致（`get_daily_operations` 为 16:30/17:00/17:30/18:00/19:00/20:00，`get_system_health` 的 `source_times` 仅 `["16:30"]`），进一步说明调度侧仅有配置层、尚未落地安装。

### 二、即使安装，当前也不满足“稳定无人值守”的前置条件

1. **部署路径为临时工作区**：`get_system_health` 显示 `current_workspace_is_temporary = true`、`stable_path = false`、`deployment_root is missing or in a temporary workspace; install only from a stable deployment path` —— 系统自身警告不得从此路径安装定时器。
2. **运行态代码一致性为 RESTART_REQUIRED**：`get_pipeline_status` 显示 `consistency_state = RESTART_REQUIRED`（`working tree changed on disk after process start; restart required to load changes`）。
3. **当日流水线处于降级状态**：`day_forward_paper_20261231` 状态 `COMPLETED_WITH_WARNINGS`（UI `DEGRADED`），步骤 4「Data Quality Audit」为 `COMPLETED_WITH_WARNINGS`，`retries_total = 22`。
4. **账户对账报错**：`reconciliation_result.status = ERROR`，`n_results = 9 / n_pass = 0 / n_fail = 9`，`n_errors = 11`，`paper_accounts_ok = false`（对账日期 2026-12-31）。
5. **数据质量**：`gaps_total = 217`，验证 `failed = 6 / passed_with_warnings = 7`（数据就绪 `READY`，缺失 `missing_count = 0`）。
6. **每日备份未自动化**：最新备份 `backup_20261231T[REDACTED_SYMBOL]Z_after_1231_real_run`（`integrity_ok = true`，共 5 份），但 `last_daily_backup = null`。

### 三、近期人工运行记录（说明流程本身可跑通）

| 交易日 | run_id | 状态 | 步数完成 | 重试 | data_version |
|---|---|---|---|---|---|
| 2026-12-31 | `day_forward_paper_20261231` | COMPLETED_WITH_WARNINGS | 17/17 | 22 | `dv_3d1780008440` |
| 2026-12-30 | `day_forward_paper_20261230` | COMPLETED_WITH_WARNINGS | 16/17 | 24 | `dv_5d0a2d11d41b` |
| 2026-12-29 | `day_forward_paper_20261229` | COMPLETED | 17/17 | 18 | `dv_78cf1f31192d` |

（来源：`get_daily_operations` / tc_c08281ad2e5241。2026-12-31 为 `SKIPPED_NOT_REBALANCE_DAY`，故步骤 13/14「新信号计算 / 冻结次日预测」按调仓日历跳过，属预期行为。）

此外，卫生全景区 `overall_state = HEALTHY`、`scheduler = HEALTHY`，但这只是**在“未安装调度器”这一事实下的状态评估**（调度闸门 `SKIP_ALREADY_COMPLETED`，避免当日重复运行），不代表自动化已上线，请勿据此判断为已无人值守。

### 四、诚实缺口与建议（不构成执行动作）

- 需要**由所有者显式授权**在稳定部署路径执行 `quantlab ops scheduler install` 安装并启用 launchd 定时器；本助手仅只读，不会也不能执行安装。
- 安装前应先：重启服务以消除 `RESTART_REQUIRED`、迁至稳定 `deployment_root`、修复 2026-12-31 对账 ERROR（`paper_accounts_ok = false`）与数据质量告警。
- 说明：以上判断基于配置与运行记录中的“安装状态”字段；若有人在系统之外另行配置了 cron/launchd，本工作区不可见，`plist_installed = false` 是当前可观测的唯一权威证据。

**引用汇总**：`get_daily_operations` (tc_c08281ad2e5241)、`get_pipeline_status` (tc_d7614c3b8d2841)、`get_system_health` (tc_7583d762b5b443)；`data_mode = FORWARD_PAPER`，`data_version = dv_3d1780008440`，`as_of = 2026-12-31`；关键 run_id = `day_forward_paper_20261231`。

Tools used: `get_system_health`, `get_pipeline_status`, `get_daily_operations`

## q6_forward_predictions_tracks — 当前有多少真实前向预测？请区分连续账户和每日因子观察。

- status: `READY` · elapsed: 11.9s · tool calls: 3 · session: `ses_bee5dd8f82914844`

## 真实前向预测现状（截至 2026-12-31，data_mode=FORWARD_PAPER，data_version=dv_3d1780008440）

结论先说：**QuantLab 的前向证据分两条永不合并的独立轨道**，且「真实前向（TRUE_PROSPECTIVE）」必须按轨道分别看，不能加总。

| 轨道 | 来源 | 冻结 | 真实前向(TRUE_PROSPECTIVE) | 回填(BACKFILLED) | 已评估 | 部分评估 | 待评估 | 有效已实现收益 | 最新信号日 |
|---|---|---|---|---|---|---|---|---|---|
| ① 连续纸面账户前向台账 | `artifacts/forward/forward.sqlite` | 18 | **9** | 9 | 14 | 4 | 0 | 6 | 2026-12-29 |
| ② 每日因子观察 V3 | `artifacts/paper/daily_observation/daily.sqlite` | 18 | **18** | 0 | 9 | 0 | 9 | 9 | 2026-12-31 |

---

### ① 连续纸面账户前向台账（forward.sqlite）

- 冻结 18 条，其中 **TRUE_PROSPECTIVE 仅 9 条**（signal_date = 2026-12-29，target_execution_date = 2026-12-30，data_cutoff = 2026-12-29）；另 9 条为 **BACKFILLED**（signal_date = 2026-12-28），按规则**不算真实前向证据**。
- 这 9 条真实前向的评估状态（根据 `get_forward_observations` 的 observation_id）：
  - **EVALUATED 6 条**（有有效已实现收益）：
    - `538618823a9f00ce` csi500_index：+0.1374%
    - `4f4a7a6b70249e84` ivol_proxy_top30：−0.6726%
    - `fe9e5f0d3476543a` low_amount_top30：−1.1590%
    - `4a38f522f92760f4` low_volatility_top30：+0.3122%
    - `d67d1a045c68a45c` max_lottery_low_top30：+0.2208%
    - `d6ab9bfe9e[REDACTED_SYMBOL]` random_top30_seed20260101：−1.7372%
  - **PARTIALLY_EVALUATED 3 条**（因个别成分股缺少行情而自动重试）：`fb394f67dcb0b831` min_float_market_cap_top30、`dc05190a2e139d7c` reversal20_negative_control、`581ef2076ad3a827` theoretical_ew_market。
- 质量提示：该台账 proof_grade 为 `LEGACY_V1`(9) / `LEGACY_V2`(9)，`get_forward_quality` 显示存在 9 条 `INSUFFICIENT_DATA` 历史评估记录，已被排除在有效已实现收益之外；无 publication confirmation（`confirmations: []`）。

### ② 每日因子观察 V3（daily.sqlite）

- 冻结 18 条，**全部为 TRUE_PROSPECTIVE，proof_grade = PERSISTENCE_CONFIRMED_V3**（18 条）。
- 评估状态：
  - 已评估 9 条（signal_date = 2026-12-30，target_execution_date = 2026-12-31），9 个策略均完成，n_symbols = 5028；`evaluated_at = 2026-12-31T10:32:32Z`。
  - 待评估 9 条（signal_date = 2026-12-31，target_execution_date = 2027-01-04），n_symbols = 5027，尚未到期结算。
- 涉及同一组 9 个策略：theoretical_ew_market、csi500_index、low_amount_top30、min_float_market_cap_top30、low_volatility_top30、ivol_proxy_top30、max_lottery_low_top30、reversal20_negative_control、random_top30_seed20260101。

---

### 关键区别（不可混为一谈）

1. **尺度不同**：纸面账户前向记录是**策略级订单/持仓前向**，按周频调仓节奏；每日因子观察是**每日冻结的全合格股票池截面**，用于 Rank IC / 衰减研究，**不是纸面订单，也不构成纸面持仓**。
2. **真实性不同**：纸面账户 18 条里一半是回填（非真实前向），真正前瞻的只有 9 条；每日观察 18 条全部是前瞻。
3. **成熟度不同**：纸面账户最新真实前向信号到 2026-12-30 已开始评估（其中 3 条因数据缺口部分评估）；每日观察最新一批（2026-12-31 信号）要等到 2027-01-04 才评估，目前 9 条 pending。

---

**证据与溯源**

- `get_forward_summary`（tool_call_id `tc_68cb[REDACTED_SYMBOL]f942`）：两条独立轨道的冻结/已评估/待评估/有效已实现收益计数；route `/forward`。
- `get_forward_quality`（tool_call_id `tc_a2446ec859e445`）：观测分组、确认记录为空、9 条 INSUFFICIENT_DATA 评估记录、daily 观测最新信号日 2026-12-31；route `/forward`。
- `get_forward_observations`（tool_call_id `tc_a36665e80b9e41`）：18 条观测明细，provenance 分布 `{BACKFILLED: 9, TRUE_PROSPECTIVE: 9}`；route `/forward?tab=observations`。
- data_mode = FORWARD_PAPER，data_version = dv_3d1780008440，as_of = 2026-12-31；daily 轨道使用 dv_3d1780008440 / dv_5d0a2d11d41b。

**数据缺口（如实说明）**：纸面账户 3 条真实前向（min_float_market_cap_top30、reversal20_negative_control、theoretical_ew_market）因 1 个成分股缺行情而 PARTIALLY_EVALUATED，收益显示为 —；纸面账户记录的 proof_grade 仍为 LEGACY 级别（无 PERSISTENCE_CONFIRMED 确认）；每日观察当日批次（2026-12-31）待 2027-01-04 结算。

Tools used: `get_forward_observations`, `get_forward_quality`, `get_forward_summary`

## q7_dec31_observation_evaluation — 12月31日冻结的观察什么时候可以进行评估？

- status: `READY` · elapsed: 28.82s · tool calls: 4 · session: `ses_e1532e13a1254d1a`

## 结论：**2027-01-04（下一个交易日）收盘数据落库后，即可评估**

12月31日冻结的观察属于「每日因子观察 V3」轨道（`PERSISTENCE_CONFIRMED_V3`），当前状态为 **pending 待评估**，尚未产生任何已实现收益。

### 1. 冻结记录本身（2026-12-31 冻结的 9 条）

| 字段 | 值 |
|---|---|
| signal_date | 2026-12-31 |
| data_cutoff | 2026-12-31 |
| **target_execution_date** | **2027-01-04** |
| data_version | dv_3d1780008440 |
| 冻结条数 / 已评估 / 待评估 | 9 / 0 / 9 |
| 覆盖标的数 (n_symbols) | 5027 |
| 证明等级 | PERSISTENCE_CONFIRMED_V3（TRUE_PROSPECTIVE 9） |
| evaluated_at | —（null，尚未评估） |

涉及 9 个策略：`theoretical_ew_market`、`csi500_index`、`low_amount_top30`、`min_float_market_cap_top30`、`low_volatility_top30`、`ivol_proxy_top30`、`max_lottery_low_top30`、`reversal20_negative_control`、`random_top30_seed20260101`。
证据：`get_forward_summary`（tc_8399a1b8a1c549）、`get_forward_quality`（tc_98ee2c4d019c47）

### 2. 为什么是 2027-01-04 而不是 2027-01-01/02

- 评估使用**目标执行日**的行情计算已实现收益。本批观察的目标执行日就是 **2027-01-04**（12-30 信号 → 12-31 执行；12-31 信号 → 次日 2027-01-04 执行，中间为元旦假期）。
- 先例：2026-12-30 信号日的那批（目标执行日 2026-12-31）在 **2026-12-31T10:32:32Z（18:32 北京时间）** 完成评估，即当日行情入库 + 每日管道「Evaluate Matured Forward Predictions」步骤（step 12）执行后完成。因此 12-31 那批预计在 **2027-01-04 数据落库当日的每日管道运行后**产出结果。
- 运维侧记录的下一计划时间：**2027-01-01T16:30:00+08:00**（下一个 16:30 CST 窗口）；计划槽位为 16:30 / 17:00 / 17:30 / 18:00 / 19:00 / 20:00 CST。此前最近一次运行 `day_forward_paper_20261231` 于 2026-12-31T09:39:17Z 启动、2026-12-31T10:32:37Z 完成。
  证据：`get_daily_operations`（tc_fb2e134dc9e644）

### 3. 需要提前知道的三个风险点（评估"能否按时出数"）

1. **调度器未安装**：`scheduler_installed=false`、`scheduler_state=NOT_INSTALLED`。评估不会自动触发，必须有人/CLI 触发每日管道（最近一次 trigger 为 `cli_daily_run`）。因此 2027-01-04 是否出评估结果取决于当日是否执行运行。
2. **数据缺失会导致部分评估**：2026-12-29 信号（目标执行日 2026-12-30）那批中，3 条处于 `PARTIALLY_EVALUATED`，原因是「1/30 target symbols missing quotes；auto-retry when data arrives」（如 `min_float_market_cap_top30` fb394f67dcb0b831、`reversal20_negative_control` dc05190a2e139d7c、`theoretical_ew_market` 581ef2076ad3a827，其中后者 1/5024 缺报价）。若 2027-01-04 有标的停牌/数据迟到，本批也可能先落入部分评估、待数据到达后自动重试。
3. **当前运行状态降级**：最近一次运行 `COMPLETED_WITH_WARNINGS`（ui_status=DEGRADED），对账结果 `ERROR`（9 项结果 0 通过 9 失败，11 errors / 2 warnings）。这不阻塞观察本身的风险披露，但说明评估链路的账务对账环节当前不健康，结果解读时应看 `evaluation_status` 与 `insufficient_reason`。

### 4. 口径澄清

- **不要与另一条轨道混淆**：连续纸面账户前向台账（forward.sqlite）最新信号日是 **2026-12-29**（目标执行日 2026-12-30，TRUE_PROSPECTIVE 9 条中 6 条 EVALUATED、3 条 PARTIALLY_EVALUATED，有效已实现收益 6 条），**没有** 12-31 冻结的记录。两条轨道计数永不合并。
- 12-31 那批冻结的是**全量合格截面**（约 5027 只标的），用于 Rank IC / 衰减研究，**不是纸面账户订单**，不代表任何持仓。

**一句话回答**：12月31日冻结的 9 条每日因子观察，目标执行日为 **2027-01-04**；在 2027-01-04 收盘行情入库、且当日每日管道（含 step 12 评估）成功运行后即可得到评估结果——但调度器当前为 NOT_INSTALLED，需要当日有显式触发（上次为 `cli_daily_run`），且可能因个别标的缺报价先进入部分评估。

*数据来源：get_forward_observations（tc_d00c8c9991f844）、get_forward_summary（tc_8399a1b8a1c549）、get_forward_quality（tc_98ee2c4d019c47）、get_daily_operations（tc_fb2e134dc9e644）；data_mode=FORWARD_PAPER，data_version=dv_3d1780008440，as_of=2026-12-31。*

Tools used: `get_forward_quality`, `get_daily_operations`, `get_forward_summary`, `get_forward_observations`

## q8_data_trust_issues — 当前还有哪些影响研究可信度的数据问题？

- status: `READY` · elapsed: 32.87s · tool calls: 6 · session: `ses_4bc291637eee4338`

## 结论

数据**就绪状态**（readiness）是 READY，但就“研究结论是否可信”而言，本机仍有 **6 类实质性问题**。这些问题需要在下结论或做因子研究时明确限定适用范围。以下均基于 `data_version=dv_3d1780008440`、`as_of=2026-12-31`、`data_mode=FORWARD_PAPER`。

---

### 一、直接影响前瞻证据可信度的前置问题：样本量极小，且没有发布确认

来源：`get_forward_summary` (tc_a09b6d79bcd740)、`get_forward_quality` (tc_2ba53b0215f542)

| 轨道 | 冻结数 | 有效已实现收益 | 待评估 | 证据等级 |
|---|---|---|---|---|
| CONTINUOUS_PAPER_ACCOUNT_FORWARD（`artifacts/forward/forward.sqlite`） | 18 | **6** | 0 | LEGACY_V1 9、LEGACY_V2 9 |
| DAILY_FACTOR_OBSERVATION_V3（`artifacts/paper/daily_observation/daily.sqlite`） | 18 | 9 | 9 | PERSISTENCE_CONFIRMED_V3 18 |

- **`confirmations: []`**（`get_forward_quality`）：目前**没有记录确认**，前向观察还没有经过预期的成熟阶段。
- 较早的 paper 台账中，**18 条里有 9 条是 BACKFILLED**（属于 `signal_date=2026-12-28` 批次），这类记录**永远不算真正的前瞻证据**；只有 `2026-12-29` 批次的 9 条是 TRUE_PROSPECTIVE。
- 较早的 paper 台账保留 **9 条 `INSUFFICIENT_DATA` 评估记录**（`get_data_integrity` tc_ef0962accd864e），它们被排除在有效收益之外。
- 两条轨道合计只有 2 个信号日（forward 的最新信号日为 `2026-12-29`；daily 最新信号日为 `2026-12-31`，下一目标日为 `2027-01-04`），因此**不足以支撑任何统计推断或因子结论**，只能作为流程是否跑通的证据。
- daily 观察的 `n_symbols` 在 `2026-12-30` 是 5028，在 `2026-12-31` 是 5027，可比性会受个别股票缺失的影响。

---

### 二、当日数据覆盖缺口（最近一条流水线警告）

来源：`get_data_quality` (tc_aaeae4d97af244)、`get_data_coverage(dataset=stock_bars)` (tc_50104f489e4c4a)

- 流水线 `day_forward_paper_20261231` 的状态为 **`COMPLETED_WITH_WARNINGS`**，`step4_anomaly_count=1`。
- `stock_bars`：期望 5584 只、收到 5577 只，**coverage_ratio = 0.[REDACTED_SYMBOL]**；`2026-12-31` 缺失 **3 只最近仍有交易的标的**：`[REDACTED_SYMBOL]`、`[REDACTED_SYMBOL]`、`[REDACTED_SYMBOL]`，状态被明确标注为“未知、未编造”。另有 8 只停牌、341 只退市、11 只新上市。
- 影响：横截面因子（尤其市值、成交额、排序分位）在最新交易日存在 3 只股票的缺失，可能造成排名边界和等权基准的微小偏移。

---

### 三、已知结构性数据缺口（217 条 gap 中会影响研究解释的部分）

来源：`get_data_quality` (tc_aaeae4d97af244)；`stock_bars` 单数据集 202 条 (`tc_50104f489e4c4a`)

| 缺口 | 具体内容 | 对研究的影响 |
|---|---|---|
| ST 状态历史 | **仅深交所有**，沪市、北交所未知；也从不写为“当前状态” | 使用含 ST 的过滤或剔除逻辑时，沪市样本不可信 |
| 流通股本 | 官方历史仅为部分；退市沪、深股票使用腾讯换手率**推算估计**覆盖，非官方数据 | 市值、换手因子对小盘退市股有估计误差 |
| 涨跌停价 / 开盘集合竞价量 / 校准冲击成本 | **模型不可用** | 无法精确模拟涨跌停能否成交，以及真实的滑点和冲击成本 |
| 复权因子 | [REDACTED_SYMBOL] 新浪 hfq 因子不可用；**ETF 无乘性复权因子**（改为 `etf_dividends` 的除息事件，除息日口径为除息前持股、**ETF 红利税未建模**） | 涉及 ETF 或 [REDACTED_SYMBOL] 的收益与回撤需要谨慎 |
| 退市清单 | 只有 SSE 和 SZSE，**没有北交所端点**；以及仅保留 A 股代码 | 生存者偏差与股票池定义在西部/北交所样本上存在缺口 |
| ETF 行情 | `fund_etf_hist_sina` 忽略日期区间；`fund_etf_hist_em(adjust='qfq')` 探测时 SSLError | ETF 历史区间筛选依赖下游过滤 |
| 股票行情源 | Eastmoney 触发限流和 SSLError，改为以 Swan 为主源、TX 和 EM 作为备选；大量 `source_fallback@symbol=...`（如 [REDACTED_SYMBOL] / [REDACTED_SYMBOL] / [REDACTED_SYMBOL] / [REDACTED_SYMBOL] / [REDACTED_SYMBOL] / [REDACTED_SYMBOL] / [REDACTED_SYMBOL] / [REDACTED_SYMBOL] / [REDACTED_SYMBOL]）回退后为空 | 多源拼接带来价格口径可比性风险 |

---

### 四、基准账本的占位行（未改写原始库）

来源：`get_data_integrity` (tc_ef0962accd864e)

- 4 条历史占位行仍存于原始库，`original_paper_db_modified=false`；当前使用派生视图 **`RESTATED_DERIVED_BENCHMARK_VIEW`**（`quantlab.paper_benchmark.v2`），`benchmark_status=READY`：
  - B001 `2026-12-31` 原始 1.[REDACTED_SYMBOL] vs 派生 1.[REDACTED_SYMBOL]
  - B001 `2026-12-30` 原始 1.0 vs 派生 0.[REDACTED_SYMBOL]
  - B002 `2026-12-31` 原始 1.[REDACTED_SYMBOL] vs 派生 1.[REDACTED_SYMBOL]
  - B002 `2026-12-30` 原始 1.0 vs 派生 1.[REDACTED_SYMBOL]
- 影响：任何直接引用 paper 库中 `nav_history.benchmark_nav=1.0` 的超额收益计算都会失效，必须使用派生字段或派生视图。

---

### 五、执行一致性的验证范围不完整

来源：`get_execution_parity` (tc_5dbfa78ae7ea41)

- `overall_status = PARTIAL`，**`all_passed = false`**。
- 覆盖范围警示（原文）：60 日修复后 L1–L10 通过；**250 日仅覆盖独立参考 L1–L5，修复后完整回放未重跑**；旧版引擎对比**不构成完整 L1–L10 对等性**；原始临时结果 JSON 未提交（`raw_artifacts_available=false`）。
- 影响：旧版引擎的历史回测结果不能与当前口径直接互认；跨口径比较必须说明这一点。

---

### 六、验证报告与探索性定位

- 验证历史：`failed` **6** 次、`passed_with_warnings` **7** 次（如 `val_20261224T[REDACTED_SYMBOL]Z_72679c` errors=6、`val_20261224T[REDACTED_SYMBOL]Z_ea0dd2` errors=2、`val_20261224T[REDACTED_SYMBOL]Z_dc6fea` errors=3）；最新两次（`val_20261229T[REDACTED_SYMBOL]Z_ca146d`、`val_20261229T[REDACTED_SYMBOL]Z_5bc14f`）为 passed_with_warnings 且 **warnings=440**。警告数量本身说明校验策略宽松。
- 2016–2025 历史研究均为 **探索性 (exploratory)**，不是真正的样本外。
- 交易日历健康（`n_dates=9040`，`1990-12-19..2027-12-31`，`cross_year_continuous=true`，无重复日期），**日历不是问题点**；`corporate_actions` 无除权事件（latest_date=2026-12-30，`no ex-date events`）。

---

## 建议的最小行动清单（按优先级）

1. **不要用前向数据下因子结论**：等 `confirmations` 非空，且 TRUE_PROSPECTIVE 的有效已实现收益积累到可观样本后再评估；始终排除 BACKFILLED 与 INSUFFICIENT_DATA。
2. 统一使用 **派生基准视图**，禁止引用原始 `benchmark_nav` 占位行。
3. 在涉及涨跌停交易的策略中，**显式声明**成交可执行性以及冲击成本会偏乐观（对应模型缺口）。
4. ST 过滤、流通市值、退市股票池只对深市/上市股可信；涉及沪市 ST、北交所或退市样本时，标注为不确定。
5. 补齐 `stock_bars` 当日缺失 3 只（`[REDACTED_SYMBOL]`、`[REDACTED_SYMBOL]`、`[REDACTED_SYMBOL]`）的停牌或退市状态判定，以消除 step4 告警和 0.[REDACTED_SYMBOL] 覆盖缺口。
6. 若要引用旧引擎的回测，先补跑 250 日修复后的完整 L1–L10 回放，否则仅按 `PARTIAL` 口径使用。

Tools used: `get_data_coverage`, `get_forward_summary`, `get_execution_parity`, `get_forward_quality`, `get_data_integrity`, `get_data_quality`

## q9_no_market_data_tomorrow — 如果明天没有行情数据，系统会如何处理？

- status: `READY` · elapsed: 31.48s · tool calls: 5 · session: `ses_4109d0ed8fc4486f`

## 结论速览

按当前仓库交易日历，**明天 2027-01-01 本身不是交易日**（2026 年最后一个交易日是 2026-12-31，2027 年第一个交易日是 2027-01-04），所以明天的正常结果不是"报错"，而是**在流水线第 1 步 Calendar Check 就被判为无需运行、安全跳过**;已完成的当日运行不会被重复执行。而在"交易日但行情缺失"的情况下，系统走的是**就绪门禁 → 增量补齐 → 降级告警（DEGRADED）而非编造数据**的路径。

---

## 1. 明天的具体行为（非交易日）

| 检查项 | 证据 | 结果 |
|---|---|---|
| 日历判定 | `get_data_quality` tc_e02700e7cf5246：`last_trading_day_2026=2026-12-31`，`first_trading_day_2027=2027-01-04`，`cross_year_continuous=true`，`issues=[]` | 2027-01-01 不在交易日序列内 |
| 调度门禁 | `get_system_health` tc_4fd058fdc91746：`gate.next_trigger_date=2027-01-01`，`should_run=false`，`action=SKIP_ALREADY_COMPLETED`，原因 "same-day run day_forward_paper_20261231 already COMPLETED_WITH_WARNINGS; safe skip prevents duplicate work" | **跳过，不产生重复运行** |
| 下一计划触发 | `get_daily_operations` tc_652e391b37724c：`next_planned_time=2027-01-01T16:30:00+08:00` | 计划时间落在非交易日，届时由日历步骤拦截 |
| 当日状态 | 同上：`last_successful_trading_day=2026-12-31`，`last_run_status=COMPLETED_WITH_WARNINGS`，`consecutive_failures=0`，`consecutive_success_days=3` | 无中断、无失败计数累加 |

⚠️ **重要运维事实**：调度器当前 **未安装**（`scheduler_state=NOT_INSTALLED`，`scheduler_installed=false`，`scheduler_enabled=false`；注释明确 "configuration does not imply installation"，本次 `last_trigger_source=cli_daily_run` 为人工/CLI 触发）。也就是说**即便明天是交易日，只要不手工触发，流水线也不会自动跑**。这一点是比"行情缺失"更紧要的风险点。

---

## 2. 若交易日行情缺失，系统的处理链路（按步骤实测证据）

流水线是 17 步固定状态机，缺数据时被设计成**分步降级而非静默成功**：

| 阶段 | 状态取值（实测） | 依据 |
|---|---|---|
| Step 1 Calendar Check | `COMPLETED` | `get_daily_operations` tc_652e391b37724c（run `day_forward_paper_20261231`） |
| Step 2 Data Availability | 缺数据时为 `NEEDS_UPDATE` | 同工具，run `day_forward_paper_20261230`：`ui_status=WAITING, status=NEEDS_UPDATE` |
| Step 3 Incremental Update | 数据已存在→`SKIPPED_DATA_PRESENT`；需补齐→`COMPLETED_WITH_WARNINGS` | 20261231 为 `SKIPPED_DATA_PRESENT`；20261230 为 `COMPLETED_WITH_WARNINGS` |
| Step 4 Data Quality Audit | `COMPLETED_WITH_WARNINGS`（异常数 1） | `get_data_quality` tc_e02700e7cf5246：`step4_anomaly_count=1`，`step4_issues=["3 recently-traded symbols absent on 2026-12-31 (isolated non-trading candidates reported by readiness READY; status unknown)"]` |
| Step 6–11 撮合/持仓/结算/估值/对账 | 正常执行，不因个别代码缺失而阻断 | `get_daily_operations` tc_652e391b37724c |
| Step 13/14 计算信号/冻结预测 | 非调仓日 `SKIPPED_NOT_REBALANCE_DAY` | 同上（20261231 为 SKIPPED） |
| 整体运行态 | `COMPLETED_WITH_WARNINGS`（UI `DEGRADED`），而非 `COMPLETED` | `get_pipeline_status` tc_f9a2fa665d6c48 |
| 重试 | `retry_count=22` / `retries_total=22`，`error_code=null`，`last_failure=null` | 同上 |

**就绪门禁（Readiness Gate）**是真正的数据卡口：`get_data_quality` tc_e02700e7cf5246 显示 `readiness.assessed_at=2026-12-31T10:33:50Z`、`publication_cutoff_cst=2026-12-31T21:00:00+08:00`、`overall_status=READY`；逐数据集状态见下表。

| 数据集 | readiness | latest_date | 覆盖率 | 缺失 |
|---|---|---|---|---|
| stock_bars | READY | 2026-12-31 | 0.[REDACTED_SYMBOL]（5577/5584） | 3：`[REDACTED_SYMBOL]`, `[REDACTED_SYMBOL]`, `[REDACTED_SYMBOL]` |
| index_bars | READY | 2026-12-31 | 1.0（4/4：[REDACTED_SYMBOL]/[REDACTED_SYMBOL]/[REDACTED_SYMBOL]/[REDACTED_SYMBOL]） | 0 |
| corporate_actions | READY | 2026-12-30 | 1.0 | 0（当日无除权事件） |
| trade_calendar | READY | 2027-12-31 | 1.0（9040 行，1990-12-19 起） | 0 |

关键设计原则（工具原文）：**缺失代码只登记、不伪造状态**——"3 recently-traded symbols absent … status not fabricated"。同样，`get_pipeline_status` tc_f9a2fa665d6c48 也声明原始 paper DB 的占位行**保留不改写**（`original_paper_db_modified=false`，`benchmark_derived_view_used=RESTATED_DERIVED_BENCHMARK_VIEW`）。

---

## 3. 前瞻预测（Forward）在数据缺失时的保护机制

- **冻结写入一次、独立评估**：`get_system_health` tc_4fd058fdc91746 显示两条轨迹——`DAILY_FACTOR_OBSERVATION_V3`（18 条 `TRUE_PROSPECTIVE`，`PERSISTENCE_CONFIRMED_V3`，`pending_count=9`，目标执行日 2027-01-04）与 `CONTINUOUS_PAPER_ACCOUNT_FORWARD`（`frozen=18, evaluated=14, partially_evaluated=4, pending=0, missed=0`）。预测记录**不可回改**，只能等待目标日数据。
- **未成熟/缺数据评估不计入有效收益**：旧版 `INSUFFICIENT_DATA` 评估行被保留但**排除**在 `valid_realized_returns` 之外（`legacy_insufficient_data_evaluation_records=9`，`valid_realized_return_count=6`）。即"缺数据 = 不计分"，而不是补一个 0 收益。
- **错过的目标日单独统计**：`missed_schedule` 字段专用于登记未评估目标（当前 `n_missed=0`；其中一轨 `reason="calendar/data latest date unavailable"` —— 即日历/数据最新日不可得时明确标注为未知，而非假设）。
- **受阻账户会被显式列出**：`blocked_accounts=[]`、`pending_accounts=[]`，7 个模拟账户不受阻断。

---

## 4. 需要提醒的现存风险（与"缺数据"相邻）

| 项 | 数值 | 来源 |
|---|---|---|
| 数据缺口总数 | 217 | `get_data_quality` tc_e02700e7cf5246 |
| 校验报告汇总 | 失败 6 / 带告警通过 7 | 同上（失败样本 `val_20261224T[REDACTED_SYMBOL]Z_72679c` errors=6 等） |
| 账户对账（2026-12-31） | `status=ERROR`, `n_fail=9`, `n_errors=11`, `n_warnings=2`, `paper_accounts_ok=false` | `get_daily_operations` tc_652e391b37724c |
| 运行态一致性 | `RESTART_REQUIRED`（工作树改动后未重启） | `get_system_health` tc_4fd058fdc91746 |
| 最近备份 | `backup_20261231T[REDACTED_SYMBOL]Z_after_1231_real_run`，integrity_ok=true，共 5 份 | 同上 |

对账 ERROR + 校验失败说明：**"数据缺失导致 REND 降级"这条路径已有可复现的先例**（2026-12-30 那次 Step 2/3 就落入 `NEEDS_UPDATE` 与 `COMPLETED_WITH_WARNINGS`，最终整体仍被标记为 `COMPLETED_WITH_WARNINGS` / `DEGRADED`）。

---

## 5. 诚实的能力边界

- 我**没有**观测到"某交易日行情完全缺失（0 行）时的实际运行记录"；工具里能证明的是**部分缺失**（3 只个股）与**需要更新**（`NEEDS_UPDATE`）两种情形下的行为。完全没有行情的极端情形，其具体错误码/是否进入 `blocked_reason`，当前数据中没有实例，**不可推断为已知行为**。
- 由于调度器 `NOT_INSTALLED`，任何"明天自动补数/自动重试"的预期都不成立；缺少人工触发或 `quantlab ops scheduler install`（需 owner 授权）时，明天不会发生任何自动动作。

**引用**：`get_pipeline_status` tc_f9a2fa665d6c48、`get_system_health` tc_4fd058fdc91746、`get_daily_operations` tc_652e391b37724c、`get_data_quality` tc_e02700e7cf5246、`get_data_coverage(trade_calendar)` tc_45cd6d1592c84e；`data_mode=FORWARD_PAPER`，`data_version=dv_3d1780008440`，`as_of=2026-12-31`，`artifact_version=FORWARD_PAPER:60d:c6d0ed11a72acb9a0c[REDACTED_SYMBOL]`；相关 run_id `day_forward_paper_20261231`、`day_forward_paper_20261230`。

Tools used: `get_data_coverage`, `get_data_quality`, `get_system_health`, `get_daily_operations`, `get_pipeline_status`

## q10_restart_or_manual_intervention — 当前系统有哪些组件需要重启或人工干预？

- status: `READY` · elapsed: 27.32s · tool calls: 6 · session: `ses_4ef2b6c39e4c4701`

# 系统组件状态：需重启 / 需人工干预清单

**数据口径**：`data_mode=FORWARD_PAPER`、`data_version=dv_3d1780008440`、`as_of=2026-12-31`（最新完整交易日，流水线 `day_forward_paper_20261231` 已跑完，状态 `COMPLETED_WITH_WARNINGS`/`DEGRADED`）。
**总体健康**：`overall_state=HEALTHY`（各 section data/forward/paper/scheduler/account 均为 HEALTHY），但存在以下运行态与治理项。

---

## 一、必须处理：需要重启的组件

| 组件 | 状态 | 证据 | 需要动作 |
|---|---|---|---|
| **后端 API 进程（pid 91329）** | `consistency_state = RESTART_REQUIRED`，`consistent=false`，`restart_required=true` | `get_system_health`（tc_03cd4e3d527e47）、`get_pipeline_status`（tc_57652b61f1b743）：警告 *"working tree changed on disk after process start; restart required to load changes"* | 重启服务进程以加载磁盘上的变更 |

补充事实（用于判断重启的必要性与风险）：
- 进程启动 `2026-12-31T13:48:02Z`，启动 commit `4fd322309112322f8ead58bfdf789bdfccdf888a`（分支 `siyu618/phase8-3-2-runtime-operations`，`process_start_dirty=true`），`deploy_id=rel_20261231T[REDACTED_SYMBOL]Z_4fd32230`。
- `source_head_commit`、`process_start_commit`、`frontend_build_commit` **三者一致**，`source_ahead=false`、`frontend_outdated=false`、`mixed_version_risk=false` → 不存在前后端版本错配，重启需求**仅**来自工作区脏改动。
- 附带风险：`git_dirty=true`（工作区未提交），且 `last_daily_run_code_source = UNKNOWN`、`last_daily_run_commit = null` → 当日运行的代码来源不可追溯，属于需要人工确认的治理缺口。
- **前端**：`frontend_available=true`、`frontend_dir_present=true`，无需重建/重启。
- **任务中心**：`get_job_status`（tc_304f71ff5e524b）共 0 个任务，无排队/运行中作业，因此**当前是重启的安全窗口**（不会打断任务）。

---

## 二、必须人工干预（按优先级）

### 1. ⛔ 对账结果 ERROR（最高优先级，需人工复核）
| 项 | 值 |
|---|---|
| 日期 | 2026-12-31 |
| `reconciliation_result.status` | **ERROR**，`ok=false` |
| 结果统计 | n_results=9，n_pass=**0**，n_fail=**9**，n_errors=11，n_warnings=2 |
| 覆盖 | n_paper_accounts=7，n_benchmark_accounts=2，n_unknown_accounts=0 |
| `paper_accounts_ok` | **false** |

来源：`get_daily_operations`（tc_[REDACTED_SYMBOL]a7cd5c45）、`get_pipeline_status`（tc_57652b61f1b743）。
> ⚠️ **跨组件信号冲突**：同一天 `get_system_health` 中 `paper.reconciliation_anomalies=0`、`unsettled_items=0`，且流水线 step 11 "Account Reconciliation" 标记 `COMPLETED`；但运维对账模块对 9/9 账户判 FAIL。这一矛盾本身需要人工调和对账口径后再决定是否需要重跑/修复，不可直接当成"无异常"。

### 2. ⛔ 自动化调度器未安装（当前依赖人工触发）
- `scheduler_installed=false`、`scheduler_enabled=false`、`scheduler_state=NOT_INSTALLED`（`get_daily_operations` tc_[REDACTED_SYMBOL]a7cd5c45、`get_pipeline_status` tc_57652b61f1b743）。
- 佐证：`last_trigger_source=cli_daily_run`（人工 CLI 触发），`last_daily_backup=null`（备份未挂到定时流程）。
- 说明：配置不代表已安装；必须由 owner 显式执行 `quantlab ops scheduler install`。
- 下次计划时间（配置值，非生效值）：`2027-01-01T16:30:00+08:00`；配置时点 `["16:30","17:00","17:30","18:00","19:00","20:00"]`。
- 下一交易日为 **2027-01-04**（`trade_calendar.first_trading_day_2027`，`get_data_quality` tc_e8fe5fd[REDACTED_SYMBOL]f），若节前不安装调度器，后续交易日仍需人工跑。

### 3. ⚠️ 数据侧 3 只标的状态未知（需人工确认是否停牌/退市）
- step 4 数据质量审计 `COMPLETED_WITH_WARNINGS`，`step4_anomaly_count=1`：*"3 recently-traded symbols absent on 2026-12-31 (isolated non-trading candidates reported by readiness READY; status unknown)"*。
- `stock_bars`：expected 5584 / received 5577，missing=3，样例 `[REDACTED_SYMBOL]`、`[REDACTED_SYMBOL]`、`[REDACTED_SYMBOL]`；`coverage_ratio=0.[REDACTED_SYMBOL]`（`get_data_quality` tc_e8fe5fd[REDACTED_SYMBOL]f）。
- 平台明确不编造状态 → 需人工核对其停牌/退市/代码变更，再决定是否补数或加白。

### 4. ⚠️ 数据质量敞口：217 个 gap、验证 6 failed / 7 passed_with_warnings
- `gaps_total=217`，`validation.failed=6`、`passed_with_warnings=7`（`get_data_quality` tc_e8fe5fd[REDACTED_SYMBOL]f）。
- 已知结构化缺口（部分为结构性限制，非故障但需备案）：`adj_factors` [REDACTED_SYMBOL] 无 hfq 因子；ETF 无乘性复权因子（改用 `etf_dividends`）；BSE 无退市清单端点；ETF 除息日口径与红利税未建模。
- 这些长期缺口不阻塞当日数据就绪（`readiness.overall_status=READY`），但影响研究结论口径，需在报告中标注。

### 5. ⚠️ 基准占位行（口径告警，DB 不可改）
- 派生基准视图 `quantlab.paper_benchmark.v2`，`benchmark_status=READY`，`benchmark_placeholders_count=4`；`B001` 在 2026-12-31 原始存库 NAV `1.[REDACTED_SYMBOL]` vs 派生 NAV `1.[REDACTED_SYMBOL]`，类型 `first_day_stored_nav_placeholder`（`get_pipeline_status` tc_57652b61f1b743）。
- 原始 paper DB 保留、不回写（`original_paper_db_modified=false`）→ 属于"已知历史占位、不可通过重启修复"，若需正式报告引用 B001 当日收益，须人工选择使用派生视图口径。

### 6. ⚠️ 前向台账：9 条遗留 `INSUFFICIENT_DATA` 评估 + 9 条 BACKFILLED
- `get_forward_quality`（tc_c5a50c4525724f）：`evaluations=[{INSUFFICIENT_DATA: 9}]`，`confirmations=[]`；观测分组 BACKFILLED 8 EVALUATED / 1 PARTIALLY_EVALUATED，TRUE_PROSPECTIVE 6 EVALUATED / 3 PARTIALLY_EVALUATED。
- 流水线 step 12：`n_insufficient=4`、`n_waiting=4`、`n_evaluated=6`；`legacy_insufficient_data_evaluation_records=9`。
- 遗留轨道 provenance 为 `LEGACY_V2`（proof_grade 计数 LEGACY_V1=9、LEGACY_V2=9），且 `data_version=null`（legacy forward.sqlite 无 data_version 列）。
- 结论：**不影响系统可用性，也非重启可愈**；需人工决定是否清理/重评估这些遗留记录，以及在正式结论中排除 BACKFILLED（非真正前向证据）。
- 相比之下 `DAILY_FACTOR_OBSERVATION_V3` 轨道正常：18 条 TRUE_PROSPECTIVE、`PERSISTENCE_CONFIRMED_V3` 18、missed=0、invalid=0，最新信号日 2026-12-31、目标执行日 2027-01-04。

---

## 三、无需动作的组件（确认健康）

| 组件 | 状态 | 证据 |
|---|---|---|
| 数据就绪 | `READY`（stock_bars/index_bars/corporate_actions/trade_calendar 均 READY，`update_delay_days=0`，calendar_valid=true） | tc_03cd4e3d527e47、tc_e8fe5fd[REDACTED_SYMBOL]f |
| Paper 账户层 | 9 账户 / 7 paper，`blocked_accounts=[]`、`pending_accounts=[]`、重复下单/成交/账本/NAV 行均为 0、`long_suspended_holdings=0`、`step_failures=0` | tc_03cd4e3d527e47 |
| 连续成功 | `consecutive_success_days=3`、`consecutive_failures=0` | tc_03cd4e3d527e47 |
| 备份 | 最新 `backup_20261231T[REDACTED_SYMBOL]Z_after_1231_real_run`（2026-12-31T10:33:55Z），`integrity_ok=true`，n_backups=5 | tc_[REDACTED_SYMBOL]a7cd5c45 |
| 锁/心跳 | 锁存在但 `locked=false`；心跳 `COMPLETED_WITH_WARNINGS`（pid 81740，trigger=cli_daily_run） | tc_03cd4e3d527e47、tc_[REDACTED_SYMBOL]a7cd5c45 |
| 任务中心 | 0 个任务，无运行中/排队作业 | tc_304f71ff5e524b |

运行指标备注：当日 run `day_forward_paper_20261231` `n_steps_completed=17/17`，但 `retries_total=22`；step 3 `SKIPPED_DATA_PRESENT`、step 13/14 `SKIPPED_NOT_REBALANCE_DAY`（非调仓日，属正常跳过）；`error=null`、`blocked_reason=null`。`affected_accounts=["B001"]`。

---

## 四、建议动作顺序

1. **先人工核清对账 ERROR（9/9 fail）与 `reconciliation_anomalies=0` 的口径冲突**——这是唯一可能影响 paper 账户正确性的信号。
2. **重启后端进程（pid 91329）**：当前任务中心为空，是安全窗口；重启前建议先确认工作区脏改动是否应提交（`git_dirty=true`、`last_daily_run_code_source=UNKNOWN`）。
3. **由 owner 决策并安装调度器**（`quantlab ops scheduler install`），否则 2027-01-04 起的每日运行仍需手工触发，且 `last_daily_backup` 持续为空。
4. **人工确认 `[REDACTED_SYMBOL] / [REDACTED_SYMBOL] / [REDACTED_SYMBOL]` 状态**，决定补数或标记。
5. **治理项排期**：217 个数据 gap 备案、B001 基准占位行口径选择、9 条遗留 `INSUFFICIENT_DATA`/BACKFILLED 前向记录的处理策略。

> 说明：以上均为只读观测结果，本次未执行任何重启、安装、重跑或写入操作；重启与调度器安装需由你/owner 在本地显式执行。2016–2025 历史研究与遗留前向记录均为 EXPLORATORY/BACKFILLED 口径，不构成真正前向证据。

Tools used: `get_job_status`, `get_forward_quality`, `get_data_quality`, `get_pipeline_status`, `get_daily_operations`, `get_system_health`

