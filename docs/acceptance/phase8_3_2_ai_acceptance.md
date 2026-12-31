# Phase 8.3.2 Real AI Assistant Acceptance (live isolated server, real Claude Code)

- Generated: 2026-12-31T16:04:26.937052Z
- Server: `http://127.0.0.1:8790` (isolated deployment, production data copied read-only)
- Runtime: `claude_code` (real adapter; no mock)
- Questions: 10 · answered 10 · with tool calls 10 · total tool calls 43
- Redaction: 6-digit security/index codes are replaced with `[REDACTED_SYMBOL]` in answers and tool records; aggregate counts, dates and account ids (P/B/D) preserved.
- Answers are recorded verbatim (except secret/path/ticker redaction) — never hardcoded; each question created a fresh session.

## q1_runtime_version — 当前 QuantLab 实际运行的版本是什么？与 Git HEAD 是否一致？

- status: `READY` · elapsed: 6.99s · tool calls: 1 · session: `ses_a988ee87757841a9`

## 结论：一致（CONSISTENT）

| 项目 | 值 |
|---|---|
| 实际加载运行版本 | `0.1.0+ebf03f15d78c`（package_version `0.1.0`，build_commit `ebf03f15d78c369da16a3b8c8dc920dc499c2b8f`） |
| 进程启动 commit | `ebf03f15d78c369da16a3b8c8dc920dc499c2b8f`（启动时间 2026-12-31T16:02:35Z，PID 62172，Python 3.11.5） |
| 源码 Git HEAD | `ebf03f15d78c369da16a3b8c8dc920dc499c2b8f`（分支 `siyu618/phase8-3-2-runtime-operations`，dirty=false） |
| 前端构建 commit | `ebf03f15d78c369da16a3b8c8dc920dc499c2b8f`（build-info.json，build_id `ebf03f15d78c-2026-12-31T15:57:22.708514Z`，与运行进程一致） |
| 一致性状态 | `CONSISTENT`（consistent=true，source_ahead=false，frontend_outdated=false，mixed_version_risk=false，**无需重启**） |
| 构建 / 部署 | build_id `ebf03f15d78c-2026-12-31T15:57:22.708514Z`；deploy_id `rel_ebf03f15d78c_8e6d4e08_1f7b0cd2` |
| 其他版本标识 | 执行模型 `THEORETICAL_OPEN_V2`，策略版本 `1.0.0`，config_hash `2b7a65e1...f7485fcb8`，数据版本 `dv_3d1780008440` |

**要点与注意事项**
1. 运行中进程的启动 commit 与磁盘上的 Git HEAD **完全同一 commit**，且 `process_start_dirty=false`、`source_dirty=false`，不存在「源码已更新但未重启」的偏差（restart_required=false，warnings 为空列表）。前端构建 commit 亦在同一 commit，前后端无混版本风险。
2. **最近一次每日运行的代码版本为 UNKNOWN（不要反推）**：`last_daily_run`（run_id `day_forward_paper_20261231`，run_date 2026-12-31，状态 `COMPLETED_WITH_WARNINGS`，config_hash `2b7a65e1...`，数据版本 `dv_3d1780008440`）所在记录没有 code_version 字段/元数据，因此历史执行版本无证据可证，系统明确标为 `last_daily_run_code_source = UNKNOWN`，不会用当前服务版本回填。若需严格审计该日运行所用的代码版本，属于当前证据缺口。
3. 说明：`process_start_commit` 是进程启动时快照，`source_head_commit` 为当前读取；两者相等仅说明「此刻」一致，后续源码若有新提交需重新核查。

引用：工具 `get_runtime_identity`，tool_call_id `tc_a33a80ef08e44a`，data_mode `FORWARD_PAPER`，data_version `dv_3d1780008440`，as_of `2026-12-31`，route `/operations?tab=health`。

Tools used: `get_runtime_identity`

## q2_dec31_settlement_version — 12月31日模拟账户实际使用哪个版本结算？

- status: `READY` · elapsed: 37.87s · tool calls: 7 · session: `ses_e553a38018fb4609`

## 结论

**无法确证 12 月 31 日模拟账户结算所用的代码/引擎版本——账本里没有记录。** 能确证的是**数据版本、配置哈希与运行 ID**；代码版本在清单中明确标注为 `UNKNOWN`，且系统按设计拒绝用"当前服务版本"回填历史运行版本。

---

### 1. 12 月 31 日结算运行（已确证）

| 项目 | 值 | 来源 |
|---|---|---|
| run_id | `day_forward_paper_20261231` | tc_0bdcc1f670ac4d / tc_b64377ad9dcd48 |
| mode | FORWARD_PAPER | tc_0bdcc1f670ac4d |
| status | COMPLETED_WITH_WARNINGS（ui: DEGRADED），17/17 步完成，重试 22 次 | tc_0bdcc1f670ac4d |
| 起止时间(UTC) | 2026-12-31T09:39:17Z → 2026-12-31T10:32:37Z（CST 17:39 → 18:32） | tc_0bdcc1f670ac4d |
| **data_version** | **`dv_3d1780008440`** ⊂ 与当前一致 | tc_0bdcc1f670ac4d / tc_935a3d89ffaf43 |
| config_hash | `2b7a65e1898cd8c31a2538d2ad8fc69a35183a21cbd0b3b807b2ad2f7485fcb8` | tc_0bdcc1f670ac4d |
| **code_version** | **`UNKNOWN`**（inferred 清单，provenance = UNKNOWN） | tc_ef780f4a08e942 |
| execution_model_version | `UNKNOWN`（provenance = UNKNOWN） | tc_ef780f4a08e942 |
| 触发方式 | `cli_daily_run`（调度器 NOT_INSTALLED，installed=False） | tc_0bdcc1f670ac4d |

### 2. 为什么不能说"用的是当前线上版本"

- 当前加载的服务进程：`0.1.0+ebf03f15d78c`（commit `ebf03f15d78c369da16a3b8c8dc920dc499c2b8f`，build `ebf03f15d78c-2026-12-31T15:57:22.708514Z`），**进程启动时间 2026-12-31T16:02:35Z**，consistency = CONSISTENT，其 execution_model_version = THEORETICAL_OPEN_V2（tc_4f199a4d756941）。
- 该进程启动时间 **比 12-31 结算运行结束（10:32:37Z）晚约 5.5 小时**，因此它不可能参与当日那次结算；`last_daily_run_commit = null`，`last_daily_run_code_source = UNKNOWN`，工具原文说明：*"daily_runs row has no code_version column/meta field; historical execution version is unknown (not inferred from the current service version)"*（tc_4f199a4d756941）。
- 运行清单共 0 条 recorded、5 条 inferred，处于"推断"而非"记录"状态（tc_ef780f4a08e942）。

### 3. 同日观测冻结链条记录到的代码指纹（与账户结算不是同一条记录）

- `daily_observation_2026-12-31`（FORWARD_EVALUATION，FROZEN，10:32:29Z，data_version `dv_3d1780008440`）：`code_version = 8eec0dd891b67f6c`，provenance = RECORDED
- `daily_observation_2026-12-30`（EVALUATED，data_version `dv_5d0a2d11d41b`）：`code_version = 1a951c62b4fa9130`，provenance = RECORDED

这两个短哈希是**观测冻结/评估**步骤的记录，不能替代账户结算运行的代码版本声明（结算那行没有 code_version 字段）。

### 4. 基准对标所用的"版本"是另一回事（已确证）

- 基准权威视图：`RESTATED_DERIVED_BENCHMARK_VIEW`，算法版本 `quantlab.paper_benchmark.v2`，status READY，来源为本地标准化 index_bars/stock_bars 的重算派生（未改写原始账本，original_paper_db_modified=false）；历史占位行 4 条（B001/B002 各 2 行，2026-12-30 与 12-31）（tc_935a3d89ffaf43）。
- 因此 12-31 的对账为 **ERROR**：11 error / 2 warning，9/9 检查 FAIL，错误码 BENCHMARK_NAV_VS_DERIVED=2、BENCHMARK_STORED_MISMATCH=7、DAILY_PNL_ROLLFORWARD=2；但 `accounting_ok = true`（会计恒等式 0 错误）、`publishable_absolute = true`、`excess_publishable = false`（tc_0bdcc1f670ac4d / tc_7a77a353807c49）。

### 5. 12-31 结算出的账户口径（供参照）

7 个 PAPER 账户合计日盈亏 **29,633.77 元**，权益 6,991,399.56 / 初始 7,000,000.00，费用合计全为 0.00；组合绝对 0.4257%，算术超额 −1.6808%（中证500 2.1064%、等权市场 1.9393%，close_to_close，READY）（tc_7a77a353807c49）。

---

### 诚实缺口

要把 12-31 的结算追溯到具体代码 commit，需要 `daily_runs` 里存在 code_version/引擎版本字段——目前缺失，且系统策略是不做回填推断。可选的做法是：在未来的 daily run 写入时显式落 code_version/execution_model_version（当前 scheduler 未安装，运行由 CLI 触发），并对已存在的 12-31 记录保持 UNKNOWN 标注。

*数据标注：data_mode=FORWARD_PAPER，data_version=dv_3d1780008440，as_of=2026-12-31；证据来自 get_account_summary(tc_7a77a353807c49)、get_runtime_identity(tc_4f199a4d756941)、get_run_manifests(tc_ef780f4a08e942)、get_daily_operations(tc_0bdcc1f670ac4d)、get_data_integrity(tc_935a3d89ffaf43)、get_pipeline_status(tc_b64377ad9dcd48)、get_execution_parity(tc_f4ef01f0c65d4f)。*

Tools used: `get_execution_parity`, `get_pipeline_status`, `get_data_integrity`, `get_daily_operations`, `get_run_manifests`, `get_runtime_identity`, `get_account_summary`

## q3_csi500_original_vs_correct — 为什么12月31日中证500的原始累计收益与正确累计收益不同？

- status: `READY` · elapsed: 14.02s · tool calls: 2 · session: `ses_c048ee9a9ce947b0`

## 结论：原始值 1.021064 是遗留占位行，不是真实的累计区间收益

2026-12-31 中证 500 基准账户 **B002** 的两个数字来源不同：

| 项目 | 数值 | 来源/性质 |
|---|---|---|
| 原始存储净值（原始累计收益） | 1.021064（+2.1064%） | `nav_history` 中的历史占位行（`first_day_stored_nav_placeholder`），原始账本**不可变、未改写** |
| 衍生 v2 净值（正确累计收益） | 1.025369（+2.5369%） | 衍生基准 v2 视图按本地标准化数据重算的匹配区间路径 |
| 衍生 v2 匹配区间收益（12-30 → 12-31） | 0.0210643（+2.1064%） | 同上，单日匹配区间收益 |
| 差异 | 约 0.43 个百分点（2.5369% − 2.1064%） | 口径差异，非数据丢失 |

### 原因（来自 `get_data_integrity` / `get_benchmark_check`）

1. **旧存储是建仓首日的占位值**。B002 在 2026-12-30 的原始存储 `benchmark_nav = 1.000000`，而衍生 v2 同期为 **1.004216**；2026-12-31 原始存 1.021064，衍生 v2 为 1.025369。也就是说旧逻辑在匹配区间解析器（matched-interval resolver）存在之前，把首日净值写成 1.000000（占位），后续存储值实际接近于"从首日起点重定基"的路径，因而**原始存储在 12-30 被强制归零/归一，丢失了 12-30 之前的累计起点偏移**，与真正的匹配区间起点不一致。
2. **衍生 v2 重新按本地标准化 `index_bars` / `stock_bars` 计算匹配区间路径**，所以得到 1.004216 → 1.025369 的累计路径（+2.5369%），并把 12-31 的**单日匹配区间收益**报告为 0.0210643 —— 注意它与原始存储值 1.021064 数值巧合相近（原始存储值恰等于"1 + 单日匹配区间收益"），这是判定其为占位行而非真实长期累计值的直接证据。
3. **原始账本被刻意保留、不覆写**：`original_paper_db_modified = false`，`historical_placeholders_present = true`，全局共 4 条占位行（B001/B002 × 2026-12-30、2026-12-31）。同类情况也出现在等权市场账户 **B001**：原始存储 1.019393 vs 衍生 1.005853（12-30：1.000000 vs 0.986717）。

### 当天派生基准状态
- 基准计算版本：`quantlab.paper_benchmark.v2`，视图 `RESTATED_DERIVED_BENCHMARK_VIEW`，状态 **READY**，无 unavailable reason。
- 账户聚合（同一日）：绝对收益 0.00425665，算术超额 −0.01680767，几何相对 −0.01646093（基于衍生 v2 基准，而非占位原始值）。
- 数据质量：217 条已知数据缺口，7 条质量警告（其中 4 条即上述占位行），validation failed=6 / passed_with_warnings=7；最新市场/个股/指数日期均为 2026-12-31，missing_count=0。

### 使用建议
- 对外汇报与绩效归因请统一使用**衍生基准 v2**（1.025369）；不要用 `nav_history` 的 1.021064，否则会把"单日区间收益"误当成"累计收益"，系统性高估/低估相对表现。
- 原始占位行应由上游数据管线做受控回填（backfill）或明确标注为不可用于收益口径，不要在只读分析层直接覆写。

**证据引用**：`get_benchmark_check`（tool_call_id `tc_d59d2f64f49a46`）、`get_data_integrity`（tool_call_id `tc_524f16c3387245`）；`data_mode=FORWARD_PAPER`，`data_version=dv_3d1780008440`，`as_of=2026-12-31`；相关 ids：账户 B001、B002，路由 `/paper`、`/operations?tab=health`。

Tools used: `get_data_integrity`, `get_benchmark_check`

## q4_two_day_portfolio_vs_csi500 — 七个模拟账户两日累计收益是多少？跑赢中证500了吗？

- status: `READY` · elapsed: 24.84s · tool calls: 6 · session: `ses_18730bea66474de2`

## 七个模拟账户两日累计收益（2026-12-30 ~ 2026-12-31）

**结论先说：两日累计合计亏损 8,600.44 元（-0.123%），没有跑赢中证500 —— 且当前账务核验为 ERROR，「超额」数据暂不可发布。**

### 一、分账户两日累计（P001–P007）

| 账户 | 策略 | 12-30 日盈亏(元) | 12-31 日盈亏(元) | 两日累计盈亏(元) | 12-31 净值 | 两日累计收益 |
|---|---|---|---|---|---|---|
| P001 | low_amount_top30 | -10,558.23 | +17,813.09 | +7,254.86 | 1.007255 | +0.73% |
| P002 | min_float_market_cap_top30 | -16,159.46 | +7,734.48 | -8,424.98 | 0.991575 | -0.84% |
| P003 | low_volatility_top30 | +5,611.18 | -2,198.00 | +3,413.18 | 1.003413 | +0.34% |
| P004 | ivol_proxy_top30 | -4,215.90 | +12,467.10 | +8,251.20 | 1.008251 | +0.83% |
| P005 | max_lottery_low_top30 | +5,581.59 | +5,286.42 | +10,868.01 | 1.010868 | +1.09% |
| P006 | reversal20_negative_control | -4,420.29 | -25,744.10 | -30,164.39 | 0.969836 | -3.02% |
| P007 | random_top30_seed20260101 | -14,073.10 | +14,274.78 | +201.68 | 1.000202 | +0.02% |
| **合计** | 7 账户 | **-38,234.21** | **+29,633.77** | **-8,600.44** | 总权益 6,991,399.56 | **-0.123%** |

- 正收益账户 5 个：P005(+1.09%) > P004(+0.83%) > P001(+0.73%) > P003(+0.34%) > P007(+0.02%)
- 负收益账户 2 个：P006(-3.02%，25 日反转负对照组，跌幅最大)、P002(-0.84%)
- 组合两日累计收益率 -0.12286%（资金加权，vs 初始 7,000,000.00）

### 二、是否跑赢中证500：没有

| 口径 | 收益 |
|---|---|
| 组合两日累计（绝对） | **-0.1229%** |
| 中证500 匹配区间累计（衍生基准 v2） | **+2.5369%**（1.004216 × 1.021064） |
| 差额（算术） | 约 **-2.66 个百分点** |
| 参考：等权市场 B001 衍生累计 | +0.5853% |

单日 2026-12-31 口径（官方 READY 字段）：

| 指标 | 数值 |
|---|---|
| 组合当日绝对收益 | +0.4257% |
| 中证500 匹配区间收益 | +2.1064% |
| 等权市场收益 | +1.9393% |
| 算术超额 | **-1.6808%** |
| 几何相对 | **-1.6461%** |
| 当日费用 | 佣金/过户费/印花税/滑点 均为 0.00 |

即：7 个账户全部跑输中证500（当日最大账户 P001 也仅 +1.8003%，仍低于 2.1064%）。

### 三、必须说明的口径与数据质量告警

1. **账务核验未通过**：`get_account_summary` 返回「独立账务核验：ERROR（errors=11, warnings=2）」，其中 `publishable_absolute=True` 但 **`excess_publishable=False`** —— 绝对收益可用，「超额」结论在治理层面暂不可发布，上表的超额对比属派生计算，仅供参考。
2. **日盈亏口径不一致**：`get_account_daily_pnl` 在 12-31 显示账户表合计 29,633.77 元 vs nav_history 核对 70,091.30 元（差 -40,457.53 元，`matches=false`）；12-30 显示 29,633.77 vs -38,234.21（差 +67,867.98）。12-30 的 accounts-table 分账户值疑似与 12-31 重复（快照未刷新）。**本回答的两日结果统一采用 nav_history 逐日序列（自身完全自洽：12-30 -38,234.21 + 12-31 +29,633.77 = -8,600.44 = 总权益 - 初始资本）。**
3. **基准被重述**：中证500/等权基准使用 derived benchmark v2（`quantlab.paper_benchmark.v2`），原始 `nav_history` 的 2026-12-30 首日 benchmark_nav=1.000000 是占位行（`stored_placeholder=true`），已由本地标准化数据重算，原始账本未改写。故中证500 两日为 +2.5369%，而非原始存储的 +2.1064%。
4. **样本极短**：仅有 2 个交易日（各账户 `n_points=2`），任何超额/跑赢结论均无统计意义，只能视为 paper 账本上线首两日的观察值。
5. P006 为负对照（reversal20_negative_control），其大幅回撤符合设计预期，但仅 2 天不足以做任何因子判定。

### 引用
- `get_account_summary` (tool_call_id `tc_685d31934d2d44`, as_of 2026-12-31) — 7 个 PAPER 账户合计日盈亏 29,633.77 元、权益 6,991,399.56 / 初始 7,000,000.00、核验 ERROR；route `/paper`
- `get_account_daily_pnl` (tool_call_id `tc_dd9413dfe8fd44`, date 2026-12-31) — 逐账户日盈亏与 nav_history 序列、reconciliation `matches=false`；route `/paper`
- `get_account_daily_pnl` (tool_call_id `tc_65a716a82bf647`, date 2026-12-30) — 12-30 逐账户日盈亏（nav_history 口径）
- `get_benchmark_check` (tool_call_id `tc_b074de239d1640`, date 2026-12-31) — 衍生基准 v2：中证500 匹配区间 READY、绝对 0.4257%、算术超额 -1.6808%、几何 -1.6461%
- `get_account_performance` B002 (tool_call_id `tc_b3651d07573a42`)、B001 (tool_call_id `tc_2b4cc2d4c73f47`), range ALL — benchmark_v2 重述说明、累计收益与 n_points=2
- data_mode=FORWARD_PAPER，data_version=`dv_3d1780008440`，as_of=2026-12-31

如需要，我可以进一步拉取 12-31 的持仓与 PnL 归因（`get_account_positions` / `get_account_attribution`），定位跑输主要是行业/市值暴露还是选股贡献。

Tools used: `get_account_performance`, `get_account_performance`, `get_account_daily_pnl`, `get_benchmark_check`, `get_account_daily_pnl`, `get_account_summary`

## q5_unattended_automation — 当前系统是否已经实现无人值守自动运行？

- status: `READY` · elapsed: 21.66s · tool calls: 4 · session: `ses_6ef0447574814460`

## 结论：**尚未实现真正的无人值守自动运行**

调度器处于 **`NOT_INSTALLED`（未安装、未启用）** 状态，近期的每日流水线都是**人工/命令行触发**执行的。系统目前具备"可无人值守运行"的**能力与配置**，但**缺少已安装并启用的定时器**作为自动触发源。

---

### 一、调度器证据（决定性）

| 项目 | 值 | 来源 |
|---|---|---|
| `scheduler_installed` | **false** | get_daily_operations / tc_7fdd163fce404c |
| `scheduler_enabled` | **false** | get_daily_operations / tc_7fdd163fce404c |
| `scheduler_state` | **NOT_INSTALLED** | get_daily_operations / tc_7fdd163fce404c |
| 自动化调度器已安装 | **False** | get_pipeline_status / tc_5a4f96ae0a8641 |
| 计划触发时点（仅配置） | `16:30, 17:00, 17:30, 18:00, 19:00, 20:00` (CST) | get_daily_operations / tc_7fdd163fce404c |
| 最近一次运行触发源 | **`cli_daily_run`** | get_daily_operations / tc_7fdd163fce404c |
| 心跳 `trigger` | **`cli_daily_run`**，`auto_update=false` | get_daily_operations / tc_7fdd163fce404c |

系统自身的说明很明确：*"configuration does not imply installation; launchd timer is installed/enabled only via explicit owner-authorized `quantlab ops scheduler install`"* —— 即上述 6 个时间点只是**配置**，并不代表已安装 launchd 定时器。要启用自动触发，必须由所有者显式授权执行 scheduler install。

### 二、运行清单：全部为推断，无记录型清单

get_run_manifests（tc_66128ac219654d）：`recorded_count = 0`，`inferred_count = 5`。最近 5 条全部 `inferred: true`，且 `code_version` 多为 `UNKNOWN`；其中日跑清单的 `trigger` 标为 `daily_pipeline`（属历史推断字段），而心跳中的真实 `trigger` 为 `cli_daily_run`。这进一步说明：**没有可验证的自动化触发留痕**。

### 三、最近运行情况（非自动，但功能链已跑通）

| run_id | 交易日 | 状态 | 时长 (s) | 重试 | 备注 |
|---|---|---|---|---|---|
| `day_forward_paper_20261231` | 2026-12-31 | COMPLETED_WITH_WARNINGS / UI DEGRADED | 40.28 | 22 | 17/17 步完成（第3步 SKIPPED_DATA_PRESENT，第4步 DEGRADED，13/14 SKIPPED_NOT_REBALANCE_DAY） |
| `day_forward_paper_20261230` | 2026-12-30 | COMPLETED_WITH_WARNINGS | 58.80 | 24 | 16/17 步 |
| `day_forward_paper_20261229` | 2026-12-29 | COMPLETED | 2.66 | 18 | 17/17 步 |

数据侧：`data_readiness = READY`，data_version `dv_3d1780008440`，最新交易日 2026-12-31，数据更新时间 2026-12-31T10:31:49+00:00；最近备份 `backup_20261231T103355Z_after_1231_real_run`（integrity_ok = true，共 5 份）。

### 四、即使装上调度器，也存在需要先解决的阻塞项

独立对账 `reconciliation_result` 状态为 **ERROR**（日期 2026-12-31）：

- 9 项结果 **0 通过 / 9 失败**，11 个 error、2 个 warning；
- 错误码分布：`BENCHMARK_STORED_MISMATCH` = 7，`BENCHMARK_NAV_VS_DERIVED` = 2，`DAILY_PNL_ROLLFORWARD` = 2；
- **accounting errors = 0**，`accounting_ok = true`，`publishable_absolute = true`；
- **`benchmark_restatement_ok = false`，`excess_publishable = false`**（超额收益不可发布）。

即：绝对口径的会计恒等式已通过（仅涉及 2 个基准账户 B001/B002，7 个纸面账户 P001–P007 账务干净），但 **基准净值/基准 NAV 的重述一致性问题未通过**，涉及 B001/B002 的 `nav_history.nav` 与 `daily_pnl` 滚转，以及 P 系列账户的 `benchmark_nav`。附带的 2 条 WARNING 是历史基准占位行（2026-12-30 基准 NAV 原始行 = 1.0），原行不可变、权威历史已按本地数据重算。

### 五、结论与建议

1. **当前答案：否。** 无已安装定时器、无自动触发记录，全部日跑由 `cli_daily_run` 手动触发。**若今天不运行，明天的日跑不会自动发生**（`next_planned_time = 2027-01-01T16:30:00+08:00` 仅为配置时间）。
2. 若要实现真正的无人值守，需依次：(a) 所有者授权安装并启用 launchd 定时器（`quantlab ops scheduler install`）；(b) 修复基准重述不一致（B001/B002 NAV 与 daily_pnl 滚转、P 系列 benchmark_nav），使 `benchmark_restatement_ok = true` 后再发布超额类指标；(c) 为运行清单补齐可验证的 code_version/execution_model_version 溯源（当前 recorded_count = 0，版本字段多为 UNKNOWN），否则自动化审计链不完整。
3. 当前可继续按"手动每日触发 + 完成后人工核对"的方式运行，该模式下链路（17 步、冻结/评估观测、备份、就绪检查）是通的。

*证据来源：get_daily_operations (tc_7fdd163fce404c)、get_pipeline_status (tc_5a4f96ae0a8641)、get_system_health (tc_731c86fc1a4644)、get_run_manifests (tc_66128ac219654d)；data_mode=FORWARD_PAPER，data_version=dv_3d1780008440，as_of=2026-12-31；路由 /operations?tab=overview、/operations、/health。注：FORWARD_PAPER 为前瞻纸面模式，非真实资金账户。*

Tools used: `get_run_manifests`, `get_system_health`, `get_pipeline_status`, `get_daily_operations`

## q6_forward_predictions_tracks — 当前有多少真实前向预测？请区分连续账户和每日因子观察。

- status: `READY` · elapsed: 11.54s · tool calls: 3 · session: `ses_6aa75c6ca3f64257`

# 真实前向预测计数（区分两条轨道）

**数据口径**：`data_mode=FORWARD_PAPER`，`data_version=dv_3d1780008440`，`as_of=2026-12-31`（最新完整交易日）。两条前向轨道**各自独立计数、永不合并**（`merged_counts=false`）。

---

## 一、连续纸面账户前向台账（`forward.sqlite`，legacy forward observation）

来源：`get_forward_summary` / `get_forward_quality` / `get_forward_observations`（tool_call_id `tc_cf0f31b2bd3c4b`、`tc_9da0a7888e594c`、`tc_62bae750c3e94f`）

| 指标 | 数值 |
|---|---|
| 冻结观测（frozen） | 18 |
| — 其中 **TRUE_PROSPECTIVE（真实前向）** | **9** |
| — 其中 BACKFILLED（回填，非真实前向） | 9 |
| 已评估（EVALUATED） | 14 |
| 部分评估（PARTIALLY_EVALUATED） | 4 |
| 待评估 / 漏评 / 失败 | 0 / 0 / 0 |
| **有效已实现收益条数** | **6**（全部来自 TRUE_PROSPECTIVE） |
| 证明等级分布 | LEGACY_V1: 9、LEGACY_V2: 9（`proof_level=null`，无出版确认） |
| 最新信号日 | 2026-12-29（目标执行日 2026-12-30，`data_cutoff=2026-12-29`） |

**按 provenance 拆分（关键：真实前向的收益证据只有 6 条）**
- TRUE_PROSPECTIVE：冻结 9 / 已评估 6 / 部分评估 3 / 有效已实现收益 6
- BACKFILLED：冻结 9 / 已评估 8 / 部分评估 1 / **有效已实现收益 0**

**2026-12-29 批次真实前向观测（9 个策略，proof_grade=LEGACY_V2，已实现收益）**：
- `csi500_index`（`538618823a9f00ce`）+0.1374%
- `ivol_proxy_top30`（`4f4a7a6b70249e84`）−0.6726%
- `low_amount_top30`（`fe9e5f0d3476543a`）−1.1590%
- `low_volatility_top30`（`4a38f522f92760f4`）+0.3122%
- `max_lottery_low_top30`（`d67d1a045c68a45c`）+0.2208%
- `random_top30_seed20260101`（`d6ab9bfe9e484874`）−1.7372%
- 部分评估（缺 1 只行情，待数据到达后自动重试）：`min_float_market_cap_top30`（`fb394f67dcb0b831`）、`reversal20_negative_control`（`dc05190a2e139d7c`）、`theoretical_ew_market`（`581ef2076ad3a827`）→ `realized_return=null`

⚠️ 注意：该台账共有 9 条历史 `INSUFFICIENT_DATA` 评估记录（`get_forward_quality`：`{"status":"INSUFFICIENT_DATA","n":9}`），按规则被保留但**排除在有效已实现收益之外**。

---

## 二、每日因子观察 V3（`daily_observation/daily.sqlite`）

| 指标 | 数值 |
|---|---|
| 冻结观测（frozen） | 18 |
| — **全部为 TRUE_PROSPECTIVE（真实前向）** | **18** |
| 已评估（EVALUATED） | 9 |
| 待评估（PENDING） | 9 |
| 有效已实现收益条数 | 9 |
| 证明等级 | PERSISTENCE_CONFIRMED_V3（18 条） |
| 最新信号日 | 2026-12-31（目标执行日 2027-01-04，待评估） |
| 每日策略数 | 9（`theoretical_ew_market`、`csi500_index`、`low_amount_top30`、`min_float_market_cap_top30`、`low_volatility_top30`、`ivol_proxy_top30`、`max_lottery_low_top30`、`reversal20_negative_control`、`random_top30_seed20260101`） |
| 覆盖股票数 | 2026-12-31：5027；2026-12-30：5028 |

**定性说明**：每日因子观察是冻结的**全合格横截面**（用于 Rank IC / 衰减研究），**不是纸面账户订单，也从不构成纸面持仓**（`get_forward_summary` note）。

---

## 三、结论（不合并口径）

1. **连续纸面账户轨道的真实前向预测 = 9 条**（另有 9 条 BACKFILLED 回填记录，不构成真实前向证据）。其中当前能产出有效已实现收益的是 **6 条**，3 条因单只标的缺行情处于部分评估。
2. **每日因子观察 V3 轨道的真实前向观测 = 18 条**（2 个信号日 × 9 策略），已评估 9、最新 2026-12-31 的 9 条待 2027-01-04 评估。
3. 按系统规则，**这两组数不得相加**：18 + 9 = 27 这种合并是无效的——两者模型独立、证据等级不同（`LEGACY_V2` vs `PERSISTENCE_CONFIRMED_V3`），且每日观察不产生纸面订单/持仓。
4. 重要保留项：`get_forward_quality` 显示 `confirmations=[]`，legacy 观测的 `proof_level` 为 null；**单独的 `frozen_at` 时间戳不等于前瞻性证明**，证明等级须由出版确认推导。因此上述“真实前向”是**观测台账的 provenance 计数（TRUE_PROSPECTIVE）**，而非已通过出版确认的结论性证据。

**引用**：`get_forward_summary`（tc_cf0f31b2bd3c4b）、`get_forward_quality`（tc_9da0a7888e594c）、`get_forward_observations`（tc_62bae750c3e94f）；路由 `/forward`、`/forward?tab=observations`；data_version `dv_3d1780008440`，as_of `2026-12-31`。

Tools used: `get_forward_observations`, `get_forward_quality`, `get_forward_summary`

## q7_dec31_observation_evaluation — 12月31日冻结的观察什么时候可以进行评估？

- status: `READY` · elapsed: 27.08s · tool calls: 5 · session: `ses_b004a39c970b404b`

## 结论：**2026-12-31 冻结的那组观察是"每日因子观察 V3"轨道，评估目标日是 2027-01-04；要等 2027-01-04（目标执行日）的行情数据入库并跑完当日流水线后才能评估，当前是 PENDING，还不能评估。**

### 1. 12月31日冻结的是哪一组观察

|项目|值|
|---|---|
|轨道|`DAILY_FACTOR_OBSERVATION_V3`（daily.sqlite，独立于纸面账户台账）|
|signal_date / data_cutoff|2026-12-31|
|target_execution_date|**2027-01-04**|
|冻结数量|9 条策略（frozen 9），provenance 全部 TRUE_PROSPECTIVE，proof_grade `PERSISTENCE_CONFIRMED_V3`|
|当前状态|evaluated 0 / pending 9 / missed 0；`evaluated_at = null`|
|data_version|dv_3d1780008440（n_symbols 5027）|

9 条策略：`theoretical_ew_market`、`csi500_index`、`low_amount_top30`、`min_float_market_cap_top30`、`low_volatility_top30`、`ivol_proxy_top30`、`max_lottery_low_top30`、`reversal20_negative_control`、`random_top30_seed20260101`。
（证据：`get_forward_summary` tc_52cf2ed7f88442、`get_forward_quality` tc_4900fd3db5e545、`get_forward_observations` tc_4a9f95f674a54a）

补充：另一条轨道"连续纸面账户前向台账"（forward.sqlite）**没有** 12-31 冻结的观测，其最新批次是 signal_date 2026-12-29 / target 2026-12-30（9 条 TRUE_PROSPECTIVE：6 条 EVALUATED、3 条 PARTIALLY_EVALUATED，为缺 1 个标的报价自动重试中，ids `fb394f67dcb0b831`、`dc05190a2e139d7c`、`581ef2076ad3a827`）。两条轨道计数永不合并。

### 2. 为什么是 2027-01-04 之后

- 评估需要"目标执行日"的已实现价格/收益数据。T 日冻结、T+1 目标执行的机制可从前一批验证：2026-12-30 冻结（target 2026-12-31）的 9 条已在 **2026-12-31T10:32:32Z** 评估完成（data_version `dv_5d0a2d11d41b`）。
- 因此 12-31 冻结批次的评估窗口开启时点 = 2027-01-04 收盘数据入库之后。按当前运维节奏，当日流水线运行时段为 CST 16:30 / 17:00 / 17:30 / 18:00 / 19:00 / 20:00（`get_daily_operations` tc_4f763bb8e6ff4e）。
- 2027-01-01 至 2027-01-03 为休市/非交易日区间，期间不会产生该批次的已实现收益。

### 3. 必须提示的执行前提与风险

1. **调度器未安装**：`scheduler_installed=false`、`scheduler_state=NOT_INSTALLED`（配置中的时间表不代表已安装）。最新一次运行 `day_forward_paper_20261231` 是 `cli_daily_run` 手动触发（`last_trigger_source=cli_daily_run`）。所以 2027-01-04 的评估**不会自动发生**，需要显式执行一次当日日常运行（`next_planned_time` 显示为 2027-01-01T16:30:00+08:00，但无 timer 保障）。
2. **2026-12-31 对账为 ERROR**：`reconciliation_result.status=ERROR`，9/9 结果 FAIL，11 个 error、2 个 warning：`BENCHMARK_NAV_VS_DERIVED=2`、`BENCHMARK_STORED_MISMATCH=7`、`DAILY_PNL_ROLLFORWARD=2`（如 B001/B002 的 daily_pnl 与 nav 口径不一致，P001 等 benchmark_nav 存储不匹配）。其中 `accounting_ok=true`、`publishable_absolute=true`，但 `benchmark_restatement_ok=false`、`excess_publishable=false`。影响的是**绝对口径 vs 超额/基准口径的可发布性**，做基准相对分析前应先看该错误是否修复。
3. **口径性质**：该批为 TRUE_PROSPECTIVE（真前向），不是回填；但每日因子观察是冻结的合格全截面，用于 Rank IC / 衰减研究，**不是纸面委托、也不构成纸面持仓**，其评估不依赖纸面账户对账。
4. **当前最新完整交易日**：2026-12-31（`latest_complete_trading_day`，`latest_stock_date=2026-12-31`，`latest_index_date=2026-12-31`，data_updated_at 2026-12-31T10:31:49+00:00）。

### 4. 一句话时间线

|时点|事件|
|---|---|
|2026-12-31|9 条策略观察冻结（TRUE_PROSPECTIVE，PENDING）|
|2027-01-04|目标执行日；当日数据入库并运行流水线后可评估（转 EVALUATED / 若个别标的缺价则 PARTIALLY_EVALUATED 并自动重试）|
|前置条件|需手动触发当日日常运行（调度器 NOT_INSTALLED）；如需超额口径结论，需先处理 12-31 的 11 个基准重述类对账错误|

证据引用：`get_forward_summary`(tc_52cf2ed7f88442)、`get_forward_observations`(tc_4a9f95f674a54a)、`get_forward_quality`(tc_4900fd3db5e545)、`get_pipeline_status`(tc_f0a85a10946a40)、`get_daily_operations`(tc_4f763bb8e6ff4e)；data_mode=FORWARD_PAPER，data_version=dv_3d1780008440，as_of=2026-12-31。

Tools used: `get_daily_operations`, `get_pipeline_status`, `get_forward_quality`, `get_forward_observations`, `get_forward_summary`

## q8_data_trust_issues — 当前还有哪些影响研究可信度的数据问题？

- status: `READY` · elapsed: 23.65s · tool calls: 5 · session: `ses_a8652378fcc34ef2`

# 当前影响研究可信度的数据问题清单

**数据环境**：`data_mode=FORWARD_PAPER`，`data_version=dv_3d1780008440`，`as_of=2026-12-31`，最新完整交易日 `2026-12-31`。
**证据来源**：`get_data_quality`(tc_a57fea6f77b04a)、`get_data_integrity`(tc_26192cf2b2ca40)、`get_forward_quality`(tc_67ad02a5810e44)、`get_execution_parity`(tc_beb92a6860c844)、`get_forward_summary`(tc_82f2988e121941)。

---

## 一、仓库层：缺口与校验失败（最高优先级的结构性限制）

| 项目 | 数值 | 影响 |
|---|---|---|
| 已登记数据缺口 | **217 项** | 全部为已知/已文档化限制，但会系统性影响因子与成本建模 |
| 校验报告汇总 | **failed 6 / passed_with_warnings 7** | 存在 6 份失败校验，警告数量级为 440 / 85 / 80（最近 5 份报告，其余被截断） |
| 就绪状态 | `READY`（assessed at `2026-12-31T10:33:50Z`，发布截止 `2026-12-31T21:00:00+08:00`） | READY 只表示"必需标的在表"，不等于数据无偏 |

已暴露的关键缺口（原文摘要，非推测）：

- **复权因子**：`adj_factor_unavailable` —— [REDACTED_SYMBOL] 无 hfq 因子表，无因子事件入库。
- **ETF 复权口径不一致**：`etf_multiplicative_factor_unavailable` —— A股用乘法后复权因子，ETF（如 [REDACTED_SYMBOL]）只能拿到累计现金分红（`etf_dividends`），`fund_etf_hist_em(adjust='hfq')` 实测为**加法**口径（3.453+0.600=4.053），因此 ETF 与股票不可用同一复权处理。
- **退市名单覆盖不全**：`exchange_coverage` —— 仅 SSE + SZSE，**北交所（BSE）无退市名单接口**；存活者偏差无法在 BJ 市场消除。
- **ETF 行情/分红**：`sina_ignores_date_range`（忽略日期区间，全历史返回，标准化层再切片）；`ex_date_convention`（逐次分红由累计值差分推导，0 值占位行被丢弃，ETF **未计红利税**）。

`data_quality_flags` 还明确：

- ST 状态历史**仅深交所有**，沪市/北交所未知，且**从不写成当前状态** → ST 过滤类因子在 SH/BJ 存在标签缺失。
- 流通股本官方历史**部分缺失**，退市 SH/SZ 用腾讯换手率反推的估算值覆盖，**非官方数据** → 市值/换手/流动性因子含估算成分。
- **涨跌停价、集合竞价成交量、校准冲击成本均不可得**（模型缺口）→ 任何回测的可成交性假设偏乐观，滑点/冲击建模不完整。
- **2016–2025 历史为探索性（EXPLORATORY）**，非真正样本外。

---

## 二、当日（2026-12-31）流水线异常：标的缺失但状态未知

- 流水线 `day_forward_paper_20261231` 状态：`COMPLETED_WITH_WARNINGS`，`step4_anomaly_count = 1`。
- 异常内容：**3 只近期有成交的标的在 2026-12-31 缺失**（`[REDACTED_SYMBOL]`、`[REDACTED_SYMBOL]`、`[REDACTED_SYMBOL]`），就绪报告将其标为 isolated non-trading candidates，**状态未知且未编造**。
- 覆盖面：`stock_bars` 应有 5584、实收 5577，覆盖率 `0.999462`；另有停牌 8、退市 341、新上市 11，重复行 0、无效行 0。
- 后续影响：`step12 daily_observation` 中 2026-12-31 截面 `n_symbols = 5027`，而 2026-12-30 为 `5028` → **相邻两日可投资域大小不一致**，Rank IC / 分位数组合的横截面口径存在 1 个标的的抖动；缺失标的真实状态（停牌/退市/数据缺口）无法判定，若后续补数据会构成口径漂移。

---

## 三、基准口径：历史占位行仍在账本里，需用派生视图

- `benchmark_derived_view_used = RESTATED_DERIVED_BENCHMARK_VIEW`，计算版本 `quantlab.paper_benchmark.v2`，状态 `READY`。
- 重述原因：`ORIGINAL_STORED_NAV_PLACEHOLDER` —— 旧账本首日 `benchmark_nav=1.000000` 写于匹配区间解析器之前；**原始账本不可改写**（`original_paper_db_modified = false`）。
- 受影响的 **4 条占位行**（stored vs derived 已出现可见偏差）：

| 账户 | 交易日 | 原始存储 NAV | 派生 NAV |
|---|---|---|---|
| B001 | 2026-12-31 | 1.019393 | 1.005853 |
| B001 | 2026-12-30 | 1.000000 | 0.986717 |
| B002 | 2026-12-31 | 1.021064 | 1.025369 |
| B002 | 2026-12-30 | 1.000000 | 1.004216 |

**风险点**：任何直接读取 `nav_history` 里 `benchmark_nav` 的旧报表/脚本会得到与派生 v2 不一致的超额收益结论（B001 首日差异约 1.3pp 量级）。请统一走派生 v2 视图，且不要把历史占位行当作业绩证据。

---

## 四、前向证据量与证明等级不足（对"策略是否真的有效"最致命）

两条轨道**严禁合并计数**（`merged_counts=false`，`independent_models=true`）：

**轨道 1 — 连续纸面账户前向台账 `forward.sqlite`**（proof_grade=`LEGACY_V2`）

- 冻结 18 条：`TRUE_PROSPECTIVE` 9 / `BACKFILLED` 9；证明等级计数 `LEGACY_V1: 9`、`LEGACY_V2: 9`（**proof_level = null**）。
- **9 条 BACKFILLED 永远不是真正的前瞻证据**，其有效已实现收益为 0。
- 真正前瞻 9 条中：评估 6、部分评估 3，**有效已实现收益仅 6 条**。
- 台账保留 **9 条 `INSUFFICIENT_DATA` 评估记录**，已从有效收益统计中剔除（这是正确的，但说明早期评估口径不可用）。
- `confirmations = []` —— **没有任何发布确认记录**，而证明等级应由发布确认推导，"仅凭 `frozen_at` 不构成前瞻证明"。
- 最新信号日 `2026-12-29`，数据截止 `2026-12-29`，`data_version = null`（该轨道**未绑定数据版本**，可追溯性弱于轨道 2）。

**轨道 2 — 每日因子观察 V3 `daily.sqlite`**（proof_grade=`PERSISTENCE_CONFIRMED_V3`，18 条全为 TRUE_PROSPECTIVE）

- 冻结 18、已评估 9、**待评估 9**（含 2026-12-31 信号，目标执行日 `2027-01-04`）。
- 该轨道 `data_version = dv_3d1780008440,dv_5d0a2d11d41b` —— **跨两个数据版本**，2026-12-30 批次用的是 `dv_5d0a2d11d41b`，2026-12-31 批次用的是 `dv_3d1780008440`，跨日比较需注意版本切换。
- 该轨道是"冻结的合格全截面"，用于 Rank IC / 衰减研究，**不是纸面订单、不代表持仓、也不构成策略收益验证**。

**结论**：目前可用于"策略有效"结论的样本量级为个位数（6 条有效已实现收益），且其中一半台账记录是回填的。任何统计显著性、IC 稳定性、分组单调性结论在当前样本下都不成立。

---

## 五、执行一致性只有 PARTIAL（回测可信度的引擎层基础）

- `overall_status = PARTIAL`，`all_passed = false`。
- `scope_warning`：60 日修复后 **L1–L10 通过**；**250 日仅覆盖独立参考 L1–L5，修复后完整回放未重跑**；**旧版（legacy）引擎对比不构成完整 L1–L10 对等性**。
- `raw_artifacts_available = false` —— 数值转录自 `docs/EXECUTION_PARITY.md`，原始临时结果 JSON 未提交，**可复核性受限**；且**绝不能解释为前瞻验证**。

含义：长窗口回测（250 日级别）与 legacy 引擎产出的历史研究结论，其执行层对等性未被完整验证，跨引擎/跨窗口比较结果需打折扣。

---

## 六、可信度问题优先级汇总

| 级别 | 问题 | 直接受损的研究结论 |
|---|---|---|
| P0 | 前向有效样本仅 6 条 + 9 条回填 + `confirmations=[]` | 任何"策略最优/多空有效"的结论 |
| P0 | 执行一致性 PARTIAL（250d 未重跑、legacy 非全量对等、原始产物未提交） | 长窗口回测与跨引擎复现 |
| P1 | 涨跌停价 / 竞价量 / 校准冲击成本缺失 | 可成交性、换手、容量、净收益估计 |
| P1 | ST 仅 SZSE；流通股本含腾讯估算值 | ST 过滤因子、市值/流动性因子 |
| P1 | 基准 4 条占位行（B001/B002，12-30/12-31） | 超额收益、跟踪误差、信息比率 |
| P1 | 北交所退市名单缺失 | 全市场选股的存活者偏差 |
| P2 | 2026-12-31 三标的缺失（[REDACTED_SYMBOL]/[REDACTED_SYMBOL]/[REDACTED_SYMBOL]），截面 5027 vs 5028 | Rank IC / 分位数分组的横截面口径连续性 |
| P2 | ETF 加法复权口径 + 分红差分推导 + 未计红利税 | 含 ETF 的调整后价格与收益 |
| P2 | [REDACTED_SYMBOL] 无复权因子；ETF 行情忽略日期区间 | 个别标的复权、切片边界 |
| P2 | 轨道 2 跨 `dv_3d1780008440` / `dv_5d0a2d11d41b` 两个数据版本；轨道 1 `data_version=null` | 跨日/跨批次的严格可比性 |
| P3 | 6 份 failed 校验报告（明细被截断） | 需进一步逐份调阅确认具体失败项 |

---

## 七、诚实的信息缺口（本次未取到）

- 6 份 `failed` 校验报告的**具体失败项与失败时间**未在返回中展开（`validation_reports` 列表被截断至 5 条，`gaps_sample` 截断至 5 条），无法逐条命名失败原因；如需精确定位请拉取完整校验明细。
- 217 项缺口的**按数据集分布**未返回，无法判断缺口在 `adj_factors` / `etf_*` / `delistings` 中的权重。
- 上述所有"缺失"项均为工具明确标注的缺失/未知，本回答未以 0 或估计值替代。

---

**使用建议**：在当前状态下，研究结论应表述为"探索性 + 小样本前瞻初值"，禁止作为真实样本外验证；超额收益类指标必须使用派生 v2 基准视图（`RESTATED_DERIVED_BENCHMARK_VIEW`）并声明 4 条历史占位行；涉及 ETF、北交所、ST、流通股本、执行成本的研究需在结论中显式列出对应缺口。

*引用：`get_data_quality` tc_a57fea6f77b04a / `get_data_integrity` tc_26192cf2b2ca40 / `get_forward_quality` tc_67ad02a5810e44 / `get_execution_parity` tc_beb92a6860c844 / `get_forward_summary` tc_82f2988e121941；`data_mode=FORWARD_PAPER`，`data_version=dv_3d1780008440`，`as_of=2026-12-31`；关键 id：流水线 `day_forward_paper_20261231`、账户 `B001`/`B002`、artifacts `FORWARD_PAPER:60d:1e7cf905bccddd41b40629e8`、路由 `/data-center?tab=quality`、`/operations?tab=health`、`/forward`、`/operations`。*

Tools used: `get_forward_summary`, `get_execution_parity`, `get_forward_quality`, `get_data_integrity`, `get_data_quality`

## q9_no_market_data_tomorrow — 如果明天没有行情数据，系统会如何处理？

- status: `READY` · elapsed: 26.09s · tool calls: 5 · session: `ses_eae2ed9612a1430b`

## 结论先说：明天（2027-01-01）系统**不会**需要行情数据——按交易日历它不是交易日，且自动调度器当前根本未安装

依据本地数据（`data_mode=FORWARD_PAPER`, `data_version=dv_3d1780008440`, `as_of=2026-12-31`）：

| 事实 | 证据 |
|---|---|
| 2026-12-31 是 2026 年最后一个交易日，2027 年首个交易日为 **2027-01-04** | `get_data_quality` / tc_3ad3ba25f9d14c，calendar 段：`last_trading_day_2026=2026-12-31`, `first_trading_day_2027=2027-01-04`, `cross_year_continuous=true` |
| 交易日历含 9040 个日期、覆盖至 2027-12-31，且**不联网抓取、不编造日期** | 同上：`n_dates=9040`, `min_date=1990-12-19`, `max_date=2027-12-31`, 备注 "performs no network fetch and invents no dates" |
| 2026-12-31 的每日预测目标执行日已推到 **2027-01-04**（跨节假日） | `get_data_quality` / tc_3ad3ba25f9d14c，`pipeline_checks.step12.daily_observation.target_execution_date=2027-01-04` |
| 自动调度器状态 `NOT_INSTALLED`，`installed=False`、`enabled=False` | `get_daily_operations` / tc_fe1782aa374e4c；`get_pipeline_status` / tc_b83c85237ea943；`get_system_health` / tc_79c96083f57448 |
| 名义"下一计划时间"是 `2027-01-01T16:30:00+08:00`，主要时点 16:30/17:00/17:30/18:00/19:00/20:00 CST | `get_daily_operations` / tc_fe1782aa374e4c；`get_pipeline_status` / tc_b83c85237ea943 的 protected_lists |

也就是说：明天即便到达 16:30，也**不会**有自动任务被拉起——`scheduler_note` 明确说明"配置不代表安装，launchd 定时器只有在 owner 显式授权 `quantlab ops scheduler install` 后才生效"。所以"明天没有行情"这个情形在当前环境下不会触发任何数据门禁。

---

## 如果真的在"无数据/数据未就绪"的日子手动触发流水线，系统行为如何

系统有一个 17 步的每日流水线（`day_forward_paper_20261231`，`n_steps_completed=17 / 17`，`get_daily_operations` / tc_fe1782aa374e4c）。最接近"数据不齐"的真实样例是 **2026-12-30 的运行**（`get_pipeline_status` / tc_a979bc51c12646），可以据此推断处理逻辑：

| 环节 | 无数据/待更新时的表现 | 证据 |
|---|---|---|
| Step 1 Calendar Check | 先查日历，判定是否为交易日；非交易日不要求数据 | 2026-12-31 运行 Step1 `COMPLETED`（tc_79c96083f57448 steps 摘要） |
| Step 2 Data Availability | 数据未到 → `NEEDS_UPDATE`（UI 显示 `WAITING`），**不伪造就绪** | 20261230 运行：Step2 `status=NEEDS_UPDATE`, `ui_status=WAITING`（tc_a979bc51c12646） |
| Step 3 Incremental Update | 改为尝试增量补齐；补齐不全则降级为 `COMPLETED_WITH_WARNINGS` | 20261230 运行：Step3 `ui_status=DEGRADED`, `COMPLETED_WITH_WARNINGS` |
| 整条流水线 | 不中断、不抛异常，最终状态 `COMPLETED_WITH_WARNINGS`（UI `DEGRADED`），`error=null`、`blocked_reason=null`、`blocked_accounts=[]` | tc_a979bc51c12646；tc_79c96083f57448 |
| 就绪评估 | 逐数据集报告 `coverage_ratio`、`missing_symbols_sample`，缺失状态写明"status not fabricated" | 2026-12-31：`stock_bars coverage_ratio=0.999462`, 5577/5584，缺失样本 `["[REDACTED_SYMBOL]","[REDACTED_SYMBOL]","[REDACTED_SYMBOL]"]`，reason 明确 "status not fabricated"（tc_3ad3ba25f9d14c） |
| 发布截止时间 | `publication_cutoff_cst=2026-12-31T21:00:00+08:00`，超过截止仍未就绪会体现在 readiness 评估中 | tc_3ad3ba25f9d14c |
| 缺口记录 | 所有数据缺口进入 gap 台账（当前 `gaps_total=217`），而不是静默跳过 | tc_3ad3ba25f9d14c（`quality.gaps_summary.n_gaps=217`） |
| 异常不压制 | 校验/对账错误一律显式暴露 | 2026-12-31 对账 `status=ERROR`，11 error / 2 warning，9/9 结果 FAIL（tc_fe1782aa374e4c） |

补充：非调仓日的调仓相关步骤会自动跳过而非报错（2026-12-31 `step13_status=SKIPPED_NOT_REBALANCE_DAY`、`step14_status=SKIPPED_NOT_REBALANCE_DAY`，tc_79c96083f57448 / tc_3ad3ba25f9d14c）。

---

## 需要如实说明的能力边界

- 以上是**观测到的现有行为**，不是文档化的"无行情应急协议"。工具结果中**没有**一份明确写"若某交易日完全无任何行情数据则流水线处于 X 状态"的条款；我能提供的最强证据是 2026-12-30 的 `NEEDS_UPDATE → 增量补齐 → DEGRADED/COMPLETED_WITH_WARNINGS` 路径以及 readiness 报告中"不编造状态/不编造日期"的声明。
- 没有证据表明系统会**暂停纸面账户**或**冲销/回滚**已有记录；相反，说明提到历史行不可变（"original rows immutable"），基准类污染行以 `BENCHMARK_PRIOR_PLACEHOLDER` warning 形式保留。
- 当前实际的"未就绪"隐患不是明天缺数据，而是 **2026-12-31 对账 ERROR**：`accounting_ok=true`、`publishable_absolute=true`，但 `benchmark_restatement_ok=false`、`excess_publishable=false`（11 个基准重述错误 + 2 个 `DAILY_PNL_ROLLFORWARD`），详见 tc_fe1782aa374e4c。这会影响超额收益类指标的可发布性，与"有没有行情数据"是两件独立的事。
- 另需注意：最近一次运行的 `last_trigger_source=cli_daily_run`（手动 CLI 触发），`heartbeat.age_seconds=20074.5`，调度器未安装，所以"系统自动处理明天"在当前状态下前提就不成立。

### 引用汇总
`get_daily_operations` / `tc_fe1782aa374e4c`、`get_pipeline_status` / `tc_b83c85237ea943`（最新运行）、`get_pipeline_status` / `tc_a979bc51c12646`（2026-12-30 运行）、`get_data_quality` / `tc_3ad3ba25f9d14c`、`get_system_health` / `tc_79c96083f57448`；`data_mode=FORWARD_PAPER`，`data_version=dv_3d1780008440`，`as_of=2026-12-31`，routes：`/operations`、`/operations?tab=overview`、`/data-center?tab=quality`、`/health`。

Tools used: `get_system_health`, `get_pipeline_status`, `get_data_quality`, `get_daily_operations`, `get_pipeline_status`

## q10_restart_or_manual_intervention — 当前系统有哪些组件需要重启或人工干预？

- status: `READY` · elapsed: 25.69s · tool calls: 5 · session: `ses_903bd05bf73c421c`

## 结论速览

截至数据快照 **as_of=2026-12-31（data_mode=FORWARD_PAPER，data_version=dv_3d1780008440）**：**没有正在运行或需要重启的进程或任务**，但存在 **3 项需要人工处理或决定的事项**，它们都属于“配置与数据一致性问题”，不属于“服务宕机”类型。

| 项 | 状态 | 是否需要人工干预 | 证据 |
|---|---|---|---|
| 每日流水线 | `day_forward_paper_20261231` = `COMPLETED_WITH_WARNINGS`（ui_status `DEGRADED`），17/17 步完成、retry=22、`last_failure=None`、`next_retry=None` | ❌ 无需重启（已正常结束，无失败重试挂起） | tc_17c59e73a9f443 |
| 调度器 | `NOT_INSTALLED`（installed=false / enabled=false）；最近一次触发来源 = `cli_daily_run` | ✅ **需要**：要自动化须显式由 owner 授权安装（系统提示 configuration ≠ installation） | tc_273cb8ad663548 / tc_a36cf340e00d4d |
| 独立对账 | `ERROR`：9/9 FAIL，11 error + 2 warning；其中会计错误 0、基准重述错误 11 | ✅ **需要**：基准相关口径错误未消除 | tc_273cb8ad663548 / tc_f638978c8d2742 |
| 每日备份 | 最新 `backup_20261231T103355Z_after_1231_real_run`，`integrity_ok=true`，共 5 份；但 `last_daily_backup=null` | ⚠️ **建议核查**：日常备份计划未登记 | tc_273cb8ad663548 |
| 任务中心 | 0 个任务（无 queued/running/stuck） | ❌ 无需取消 | tc_deab8b605b7641 |
| 数据就绪 | `READY`，latest_stock_date = latest_index_date = 2026-12-31 | ❌ | tc_273cb8ad663548 |

---

## 1. 不需要重启的部分

- **流水线**：`day_forward_paper_20261231`（2026-12-31，FORWARD_PAPER）状态 `COMPLETED_WITH_WARNINGS`，17 步中 15 步 `COMPLETED`、步骤 3 为 `SKIPPED_DATA_PRESENT`、步骤 13/14 为 `SKIPPED_NOT_REBALANCE_DAY`；仅步骤 4 `Data Quality Audit` 为 `COMPLETED_WITH_WARNINGS`。`error_code=None`、`blocked_reason=None`、`blocked_accounts=[]`，重试计数 22 但没有待重试任务（tc_17c59e73a9f443）。
- **任务中心无卡死作业**：`get_job_status` 返回 `total=0`、`items=[]`（tc_deab8b605b7641），因此无 Research/Backtest job 需要 `cancel_research_job`。
- 系统健康总体评级 `HEALTHY`，心跳存在（`age_seconds≈20074`，`pid=81740`，`trigger=cli_daily_run`）——心跳时间戳与 as_of 日一致，不构成异常（tc_273cb8ad663548）。

## 2. 需要人工干预的部分

### (A) 自动化调度未安装（唯一“运维部署”类缺口）
- `scheduler_state = NOT_INSTALLED`，配置的运行时刻为 CST `16:30 / 17:00 / 17:30 / 18:00 / 19:00 / 20:00`，但这些时刻只是配置，**并不代表系统已经实际安装调度器（installed=False）**（tc_273cb8ad663548）。
- 运维面板给出的下一计划时间 `2027-01-01T16:30:00+08:00`，但 2027-01-01 当日数据尚未结算（`data_expected_date=2026-12-31`），是否交易日由流水线步骤 1 `Calendar Check` 判定。
- 当前所有日更实际上靠人工 CLI 触发（`last_trigger_source=cli_daily_run`）。**人工动作**：如要无人值守，需由 owner 显式执行调度器安装（`quantlab ops scheduler install`）；在未安装前，每个交易日需要人工触发日更。

### (B) 独立对账 ERROR —— 全部来自基准(B001/B002)口径，不涉及绝对值会计恒等式
- 结果：`n_results=9, n_pass=0, n_fail=9, n_errors=11, n_warnings=2`；`accounting_ok=true`、`publishable_absolute=true`，但 `benchmark_restatement_ok=false`、`excess_publishable=false`（tc_273cb8ad663548）。
- 错误码分布：`BENCHMARK_STORED_MISMATCH=7`、`BENCHMARK_NAV_VS_DERIVED=2`、`DAILY_PNL_ROLLFORWARD=2`。
  - 例：B001 `nav_history.daily_pnl` 期望 32676.22 / 实际 19393.22；B001 `nav_history.nav` 期望 1.005853 / 实际 1.019393；B002 同类（期望 16848.31 / 实际 21064.31；nav 期望 1.025369 / 实际 1.021064）；P001 `nav_history.benchmark_nav` 期望 1.025369 / 实际 1.021064。
  - 告警：`BENCHMARK_PRIOR_PLACEHOLDER` —— 2026-12-30 历史净值含原始占位值 `1.0`（B001 权威值 0.986717、B002 1.004216），原始行按设计不可变、不用于复合基准。
- 与衍生基准 v2 交叉验证（tc_f638978c8d2742）：中证500 匹配区间 `READY`，收益 0.0210643，衍生净值 **1.025369**（原始存储 1.021064，占位标记 True）；等权市场衍生净值 **1.005853**（原始存储 1.019393）；账户聚合绝对收益 0.0042566、算术超额 −0.0168077、几何相对 −0.0164609。
- **影响**：绝对收益可以用于发布（`publishable_absolute=true`），**超额收益类陈述目前不可发布**（`excess_publishable=false`）。
- **人工动作**：这是数据口径处理，并不表示服务需要重启；需要确认是否对 B001/B002 及相关账户的基准列执行受控的重述或回溯流程。系统明确说明原始账本不可变，因此要么走官方重述通道，要么继续以衍生 v2 为准、不要引用存储列的基准或超额值。

### (C) 备份：完整性正常，但“每日备份”未登记
- `latest_backup_id=backup_20261231T103355Z_after_1231_real_run`（创建于 2026-12-31T10:33:55Z，紧随 12-31 实际运行之后），`integrity_ok=true`，`n_backups=5`；但 `last_daily_backup=null`（tc_273cb8ad663548）。
- **人工动作**：确认每日备份是否由调度器承担（与 (A) 相关，因为调度未安装）；补齐备份登记，或确认这一状态符合预期。

---

## 3. 建议处理顺序

1. 决定是否安装调度器（(A)）；这是唯一能让后续日更自动化的动作，也是最可能解释 (C) 的原因。
2. 对 B001/B002 基准列口径错误建立受控重述或说明（(B)），在此之前**不要对外引用 2026-12-31 的超额收益**。
3. 核查 `last_daily_backup=null`（(C)）。
4. 无需重启任何服务或取消任何作业（任务中心 0 个任务）。

## 4. 数据来源与局限

- 证据工具：`get_system_health` (tc_17c59e73a9f443)、`get_daily_operations` (tc_273cb8ad663548)、`get_pipeline_status` (tc_a36cf340e00d4d)、`get_job_status` (tc_deab8b605b7641)、`get_benchmark_check` (tc_f638978c8d2742)，均为只读；`data_mode=FORWARD_PAPER`，`data_version=dv_3d1780008440`，`as_of=2026-12-31`。
- **局限**：`get_system_health` 与 `get_pipeline_status` 返回体超上下文预算被截断（非关键列表省略），本次依据其摘要、`data_scalars` 与 `protected_lists`；`get_runtime_identity` / `get_execution_parity` / `get_backup_status` 未在本轮调用，因此未核实进程级版本漂移（例如是否需要为代码版本变更做重启）。如需进一步确认“进程已加载版本 vs 源码 HEAD”，我可以再查 `get_runtime_identity`。
- 系统健康总体评级为 `HEALTHY`，与我上述三项“人工关注项”并不矛盾：这些属于策略与口径层面的发布可控性问题，不是服务可用性问题。

Tools used: `get_benchmark_check`, `get_job_status`, `get_pipeline_status`, `get_daily_operations`, `get_system_health`

