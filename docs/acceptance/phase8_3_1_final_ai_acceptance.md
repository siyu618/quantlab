# Phase 8.3.1 — Real Web AI Assistant Acceptance (Final Review, 8 Questions)

- generated_at (UTC): 2026-12-31T08:57:59.239226Z
- runtime: `claude_code` (real local CLI via restricted tool gateway)
- data mode: FORWARD_PAPER (local production data read-only; temporary isolated assistant runtime; no production DB writes)
- all tool records and answers sanitized (paths/secrets scrubbed)

## f1_latest_complete_day

**Question:** 当前最新完整交易日是哪一天？2026-12-31 的数据是否已经就绪？

- status: `READY` · elapsed: 14.45s · tool calls: 2

- timings: first_event_ms=114, first_visible_token_ms=2088, first_tool_ms=3777, end_to_end_ms=14287, rounds=2

**Tool calls:**

- `get_data_coverage` (tc_d5ace38b9ae947, OK, 4771ms): 数据覆盖：data_version=dv_5d0a2d11d41b，最新股票日期 2026-12-30，最新指数日期 2026-12-30。
- `get_system_health` (tc_b6dff6de429149, OK, 3552ms): 系统健康总体状态：WAITING；运行态 {'pipeline_run_id': 'day_forward_paper_20261230', 'trading_date': '2026-12-30', 'started_at': '2026-12-29T14:27:12.944901Z', 'completed_at': '2026-12-30T23:54:59.547964Z', 'duration': 120466.603, 'status': 'COMPLETED_WITH_WARNINGS', 'step_status': {'1': 'COMPLETED', '2': 'NEEDS_UPDATE', '3': 'COMPLETED_WITH_WARNINGS', '4': 'COMPLETED_WITH_WARNINGS', '5': 'COMPLETED', '6': 'COMPLETED', '7': 'COMPLETED', '8': 'COMPLETED', '9': 'COMPLETED', '10': 'COMPLETED', '11': 'COMPLETED',

**Answer:**

## 结论

**当前最新完整交易日：2026-12-30**；**2026-12-31 的数据尚未就绪（WAITING_FOR_PROVIDER）**。

---

### 1. 最新完整交易日 = 2026-12-30

| 指标 | 值 |
|---|---|
| latest_trading_day | **2026-12-30** |
| latest_stock_date | 2026-12-30 |
| latest_index_date | 2026-12-30 |
| data_version | dv_5d0a2d11d41b |
| data_mode | FORWARD_PAPER |
| 查询时间 | 2026-12-31T16:41 CST（query_time） |

证据：`get_data_coverage`（tool_call_id `tc_d5ace38b9ae947`，as_of 2026-12-30，data_version `dv_5d0a2d11d41b`），route `/data-center`。

### 2. 2026-12-31 的状态：交易日已确认，但数据未发布

- **交易日历**：`trade_calendar` 中 `last_trading_day_2026 = 2026-12-31`（日历覆盖 1990-12-19 → 2027-12-31，无重复日期，issues 为空）。即 12-31 **是**交易日。
- **数据就绪度**：`get_system_health`（tool_call_id `tc_b6dff6de429149`，section=data，as_of 2026-12-30）显示 `data` 区状态为 **WAITING**：
  - expected_trading_date = **2026-12-31**，readiness_status = **WAITING_FOR_PROVIDER**
  - latest_stock_date / latest_index_date 仍为 2026-12-30，update_delay_days = 1
  - missing_count = 5580（stock_bars 5576、index_bars 4）
  - 说明：`WAITING_FOR_PROVIDER` 表示数据源尚未发布当日数据，**不代表失败**（readiness note_zh）。

### 3. 关于 2026-12-30 本身的完整性（重要提示）

2026-12-30 是“最新可得/已结算”交易日，但仓储就绪度为 **PARTIAL**，并非全数据集无瑕疵：

| 数据集 | 状态 | 明细 |
|---|---|---|
| stock_bars | READY | 5576/5584 收到，缺失 4 只（000679、000826、002620、300212，近期曾交易的孤立非交易/状态未知样本，未伪造状态）；停牌 8、退市 341、新上市 11；重复/无效 0 |
| index_bars | READY | 4/4（000300、000905、000852、932000） |
| corporate_actions | **PARTIAL** | 0/4：2026-12-30 除权除息的 4 只（000688、000833、600909、603100）**缺少复权因子 adj_factor** |
| trade_calendar | READY | 含 2026-12-30，前瞻至 2027-12-31 |

因此在 12-30 上做研究/回测时，涉及上述 4 只除权股的价格/收益计算需注意复权因子缺口且该 4 个缺失符号不能凭空补齐。

### 4. 运行态补充

`get_system_health` 中 run_state：`day_forward_paper_20261230`，trading_date 2026-12-30，status = **COMPLETED_WITH_WARNINGS**，17 步中 step 2 为 NEEDS_UPDATE，step 3/4 为 COMPLETED_WITH_WARNINGS，step 13/14 因**非调仓日**跳过，affected_accounts = ["B001"]；last_success = 2026-12-30，last_failure = null，next_retry = null。最新备份 `backup_20261230T235628Z_after_1230_real_run`，verification_ok = true。

---

**引用**：`get_data_coverage` / `tc_d5ace38b9ae947`；`get_system_health` / `tc_b6dff6de429149`；data_mode = FORWARD_PAPER；data_version = dv_5d0a2d11d41b；as_of = 2026-12-30；路线 `/data-center`、`/health`。注：FORWARD_PAPER 为本地前向模拟模式，非真实券商实盘数据；数据版本为本地只读仓储（REAL_WAREHOUSE_READ_ONLY）。

---

## f2_forward_performance

**Question:** 过去所有有效前向交易日中，七个模拟账户分别表现如何？请区分真实前向、历史回放和合成数据。

- status: `READY` · elapsed: 23.63s · tool calls: 6

- timings: first_event_ms=131, first_visible_token_ms=2725, first_tool_ms=3447, end_to_end_ms=23592, rounds=3

**Tool calls:**

- `get_account_summary` (tc_6c30cfb1250a4c, OK, 5644ms): 7 个 PAPER 账户在 2026-12-30 合计日盈亏 -38,234.21 元（权益 6,961,765.79 / 初始 7,000,000.00）。 费用合计：佣金 2,052.62、过户费 68.35、印花税 0.00、滑点 3,428.36。 订单状态：{'FILLED': 210}。 基准（open_to_close，READY）：中证500 0.4216%，等权市场 -1.3283%，组合绝对 -0.5462%，算术超额 -0.9678%，几何相对 -0.9637%。 独立账务核验：WARNING/level=WARNING（errors=0, warnings=9; publishable_absolute=True, excess_publishable=True）。
- `get_forward_summary` (tc_291e946a83d84d, OK, 161ms): 前向台账：预测 None，真实前瞻 None，回填 None，有效已实现收益 None，待评估 None。 每日因子观测：最新信号日 2026-12-30，观测 9。
- `get_forward_quality` (tc_78c0358f4f814f, OK, 161ms): 前向质量：观测组合 3 组，确认记录 []，评估状态 [{'status': 'INSUFFICIENT_DATA', 'n': 9}]；每日因子观测最新信号日 2026-12-30。
- `get_account_daily_pnl` (tc_63e2e807780648, OK, 21ms): 2026-12-30 账户日盈亏合计 -38,234.21 元（nav_history 核对 -38,234.21 元，差 0.00 元）。
- `get_account_performance` (tc_1fada3f17bfc45, OK, 22ms): 账户 P001 区间 all 表现：详细指标见数据。
- `get_account_performance` (tc_a8e9197bf29e49, OK, 21ms): 账户 P002 区间 all 表现：详细指标见数据。

**Answer:**

## 结论速览

截至最新完整交易日 **2026-12-30**（`data_mode=FORWARD_PAPER`，`data_version=dv_5d0a2d11d41b`），七个模拟账户在**有效前向交易日上仅有 1 天**数据（首日建仓日），**不具备统计意义上的“表现序列”**，只能报告首日单日盈亏。同时，前向台账中**真实前瞻观测的已实现收益为 0 条**（全部 `WAITING_FOR_EXIT`），9 条“回填/历史回放”记录与 9 条“真实前瞻”记录必须严格区分。

---

## 一、数据分层：真实前向 / 历史回放 / 合成

| 类别 | 来源 | 数量/状态 | 是否可用于绩效结论 |
|---|---|---|---|
| **真实前瞻（TRUE_PROSPECTIVE）** | `get_forward_quality` (tc_78c0358f4f814f)、`get_forward_summary` (tc_291e946a83d84d) | 9 条，生命周期 `WAITING_FOR_EXIT`，信号日 2026-12-30，目标执行日 2026-12-31 | **否** —— 无已实现收益 |
| **历史回放（BACKFILLED）** | 同上 | 9 条（8 `EVALUATED` + 1 `PARTIALLY_EVALUATED`），属回填性质 | **否** —— 台账明确将其排除出有效已实现收益 |
| **合成数据（SYNTHETIC / DEMO）** | 本轮工具返回 | 未见任何 SYNTHETIC/DEMO 来源记录（`inconclusive=0`, `invalid=0`） | 不适用 |

补充：`valid_evaluations = 0`、`valid_realized_returns = 0`，全部 9 条评估记录状态为 `INSUFFICIENT_DATA`（legacy，不足数据）。每日因子观测 9 条，最新信号日 2026-12-30，评估数 0。

> 结论：**当前不存在任何可确认的真实前瞻已实现收益**。以下账户层面的数字是 PAPER 账户的**单日真实盯市结果**，不是已验证的前向预测业绩。

---

## 二、七个模拟账户首日表现（2026-12-30，唯一前向交易日）

| 账户 | 策略 (strategy_id) | 日盈亏 (元) | 日收益率 | NAV | 权益 (元) | 初始资金 |
|---|---|---|---|---|---|---|
| P001 | low_amount_top30 | −10,558.23 | −1.0558% | 0.989442 | 989,441.77 | 1,000,000 |
| P002 | min_float_market_cap_top30 | −16,159.46 | −1.6159% | 0.983841 | 983,840.54 | 1,000,000 |
| P003 | low_volatility_top30 | +5,611.18 | +0.5611% | 1.005611 | 1,005,611.18 | 1,000,000 |
| P004 | ivol_proxy_top30 | −4,215.90 | −0.4216% | 0.995784 | 995,784.10 | 1,000,000 |
| P005 | max_lottery_low_top30 | +5,581.59 | +0.5582% | 1.005582 | 1,005,581.59 | 1,000,000 |
| P006 | reversal20_negative_control | −4,420.29 | −0.4420% | 0.995580 | 995,579.71 | 1,000,000 |
| P007 | random_top30_seed20260101 | −14,073.10 | −1.4073% | 0.985927 | 985,926.90 | 1,000,000 |
| **合计** | 7 个 PAPER 账户 | **−38,234.21** | **−0.5462%** | — | **6,961,765.79** | 7,000,000 |

来源：`get_account_daily_pnl` (tc_63e2e807780648)、`get_account_summary` (tc_6c30cfb1250a4c)。账务勾稽：accounts 表日盈亏合计 −38,234.21 与 nav_history 合计 −38,234.21，**差额 0.00 元（matches=true）**。七个账户 `inception_date` 与 `current_trading_date` 均为 2026-12-30，`n_points = 1`，因此累计收益 = 当日收益，**最大回撤显示 0.0（仅单日，无回撤意义）**。

---

## 三、基准与超额

- 组合绝对收益 **−0.5462%**；匹配区间基准（CSI500，首日 open_to_close）**+0.4216%**；算术超额 **−0.9678%**，几何相对 **−0.9637%**（`benchmark_view.label = RESTATED_DERIVED_BENCHMARK_VIEW`，`status = READY`）。
- 等权市场基准（B001）matched 收益 **−1.3283%**。即组合相对 CSI500 明显落后，但优于等权市场。
- 已取回的两只账户超额明细：P001 算术超额 **−1.4774%**（几何 −1.4711%，tc_1fada3f17bfc45）；P002 算术超额 **−2.0375%**（几何 −2.0289%，tc_a8e9197bf29e49）。P003–P007 的逐账户超额未在本次取回结果中返回，此处不作推算。

> 基准说明：库中原始 `nav_history.benchmark_nav = 1.0` 为占位值（`stored_benchmark_nav_is_placeholder=true`），超额基于从本地标准化数据重算的权威基准 NAV（CSI500 1.004216），数据层未改写原库。

---

## 四、成本结构（首日全部为买入建仓）

| 项目 | 数值 (元) |
|---|---|
| 成交笔数 | 210（买 210 / 卖 0） |
| 买入名义金额 | 6,841,860.56 |
| 佣金 | 2,052.62 |
| 过户费 | 68.35 |
| 印花税 | 0.00 |
| 显性费用合计 | 2,120.97 |
| 滑点成本 | 3,428.36 |
| **总执行成本** | **5,549.33** |
| 订单状态 | FILLED 210 / 210 |

- 剔除显性费用后日盈亏 −36,113.24（−0.5159%）；剔除全部执行成本后 −32,684.88（−0.4669%）。
- 执行审计：`lot_violations=0`、`fee_mismatch_count=0`、无负现金账户、重复幂等键 0。成交价为 **THEORETICAL_OPEN 模拟**（原始开盘价 + 约 5.01 bps 不利滑点，区间 4.35–6.67 bps），`fills_above_day_high=23` 属有效价高于开=高的情形（V2 模型口径）。**100% 成交率不代表真实市场可成交性。**

---

## 五、口径、限制与证据

1. **样本量不足**：仅有 1 个前向交易日、1 个建仓日，7 个账户的差异主要由当日建仓价格与行业暴露驱动，**不能推出任何策略优劣排序**，也不构成前向验证证据。
2. **真实前瞻尚未成熟**：9 条 TRUE_PROSPECTIVE 观测目标执行日为 2026-12-31（尚未结算），PROOF GRADE 均未确认（`confirmations=[]`），`proof_level=null`。
3. **历史回放不计入**：9 条 BACKFILLED 记录即使状态为 EVALUATED，也按台账规则排除在有效已实现收益之外；2016–2025 / 已加载 2026 的历史研究属**探索性（EXPLORATORY，非真实样本外）**。
4. **账务核验等级**：`get_account_summary` 的独立核验为 `WARNING`（errors=0, warnings=9；`publishable_absolute=true`, `excess_publishable=true`）——绝对收益与超额可发布，但存在 9 项告警，需结合执行审计说明阅读。
5. **未结算数据**：2026-12-31 的快照可能尚未生成/为空，本次全部结论以 2026-12-30 为 as_of。

**引用**：`get_account_summary` (tc_6c30cfb1250a4c, as_of 2026-12-30, route `/paper`)、`get_forward_summary` (tc_291e946a83d84d, route `/forward`)、`get_forward_quality` (tc_78c0358f4f814f)、`get_account_daily_pnl` (tc_63e2e807780648)、`get_account_performance` (tc_1fada3f17bfc45 / tc_a8e9197bf29e49, route `/paper/accounts/P001`、`/paper/accounts/P002`)；`data_version=dv_5d0a2d11d41b`。

---

## f3_beat_csi500

**Question:** 哪些策略跑赢了中证500？使用了什么基准收益区间？

- status: `READY` · elapsed: 18.81s · tool calls: 3

- timings: first_event_ms=182, first_visible_token_ms=3721, first_tool_ms=4296, end_to_end_ms=18545, rounds=3

**Tool calls:**

- `get_account_summary` (tc_7d7d9d23d6a841, OK, 5ms, cache_hit): 7 个 PAPER 账户在 2026-12-30 合计日盈亏 -38,234.21 元（权益 6,961,765.79 / 初始 7,000,000.00）。 费用合计：佣金 2,052.62、过户费 68.35、印花税 0.00、滑点 3,428.36。 订单状态：{'FILLED': 210}。 基准（open_to_close，READY）：中证500 0.4216%，等权市场 -1.3283%，7账户绝对 -0.5462%，算术超额 -0.9678%，几何相对 -0.9637%。 独立账务核验：WARNING/level=WARNING（errors=0, warnings=9; publishable_absolute=True, excess_publishable=True）。
- `get_system_health` (tc_7e07fa2b19e348, OK, 79ms): 系统健康总体状态：HEALTHY；运行态 {'pipeline_run_id': 'day_forward_paper_20261230', 'trading_date': '2026-12-30', 'started_at': '2026-12-29T14:27:12.944901Z', 'completed_at': '2026-12-30T23:54:59.547964Z', 'duration': 120466.603, 'status': 'COMPLETED_WITH_WARNINGS', 'step_status': {'1': 'COMPLETED', '2': 'NEEDS_UPDATE', '3': 'COMPLETED_WITH_WARNINGS', '4': 'COMPLETED_WITH_WARNINGS', '5': 'COMPLETED', '6': 'COMPLETED', '7': 'COMPLETED', '8': 'COMPLETED', '9': 'COMPLETED', '10': 'COMPLETED', '11': 'COMPLETED',
- `compare_accounts` (tc_cb1c6cd347d548, OK, 2ms, cache_hit): 账户对比：P003(low_volatility_top30) 累计 5,611.18；P005(max_lottery_low_top30) 累计 5,581.59；P004(ivol_proxy_top30) 累计 -4,215.90；P006(reversal20_negative_control) 累计 -4,420.29；P001(low_amount_top30) 累计 -10,558.23；P007(random_top30_seed20260101) 累计 -14,073.10；P002(min_float_market_cap_top30) 累计 -16,159.46；中证500 2026-12-30 匹配区间(open_to_close) 0.4216% / 标准前收到收 -0.0732%；跑赢中证500（算术超额>0）：P003, P005；跑输：P004, P006, P001, P007, P002。

**Answer:**

## 结论：仅 2 个策略跑赢中证500（按算术超额）

**数据来源**：`get_account_summary` (tc_7d7d9d23d6a841)、`compare_accounts` (tc_cb1c6cd347d548)、`get_system_health` (tc_7e07fa2b19e348)；`data_mode=FORWARD_PAPER`，`data_version=dv_5d0a2d11d41b`，`as_of=2026-12-30`。

### 基准收益区间（关键）

首个交易日（各账户 `inception_date=2026-12-30`）采用**匹配区间 open_to_close**，而非标准 close_to_close：

| 基准口径 | 区间 | 中证500 收益 |
|---|---|---|
| **匹配基准（用于超额，READY）** | **open_to_close** | **+0.4216%**（0.0042155） |
| 标准前收到收 | close_to_close | -0.0732%（-0.0007316） |

- 指数原始价（`index_bars`，000905）：open 6284.892、close 6311.386、prev_close 6316.007。
- 基准视图标签为 `RESTATED_DERIVED_BENCHMARK_VIEW`（schema `quantlab.paper_benchmark.v2`）；原始存储的 B002 基准 NAV=1.0 为占位值（`stored_benchmark_nav_is_placeholder=true`），超额改用重算后的 v2 派生视图（`authoritative_csi500_nav=1.004216`，来源 `recomputed_from_local_standardized_data`）。
- 同口径下等权市场基准为 **-1.3283%**（open_to_close）。

### 跑赢/跑输明细（2026-12-30，单日，初始本金各 100 万元）

| 账户 | 策略 | 当日盈亏(元) | 绝对收益 | 算术超额(vs CSI500 o2c) | 结论 |
|---|---|---|---|---|---|
| P003 | low_volatility_top30 | +5,611.18 | +0.5611% | **+0.1395%** | 跑赢 |
| P005 | max_lottery_low_top30 | +5,581.59 | +0.5582% | **+0.1366%** | 跑赢 |
| P004 | ivol_proxy_top30 | -4,215.90 | -0.4216% | -0.8432% | 跑输 |
| P006 | reversal20_negative_control | -4,420.29 | — | —（本回复未返回） | 跑输（工具判定） |
| P001 | low_amount_top30 | -10,558.23 | -1.0558% | -1.4774% | 跑输 |
| P007 | random_top30_seed20260101 | -14,073.10 | — | —（本回复未返回） | 跑输（工具判定） |
| P002 | min_float_market_cap_top30 | -16,159.46 | -1.6159% | -2.0375% | 跑输 |

- 7 账户合计：日盈亏 **-38,234.21 元**，权益 6,961,765.79 / 初始 7,000,000.00；合计绝对收益 **-0.5462%**，算术超额 **-0.9678%**，几何相对 **-0.9637%**。
- 工具明确判定："跑赢中证500（算术超额>0）：P003, P005；跑输：P004, P006, P001, P007, P002"。
- 两赢家仅以约 +0.14% 的微弱超额胜出，胜率 2/7。

### 重要限定与风险提示

1. **样本极短**：所有账户均为 2026-12-30 建仓首日，仅 1 个交易日、1 个独立观测日；前向观测尚处 `WAITING_FOR_EXIT`，`valid_realised_returns=0`（`get_system_health` tc_7e07fa2b19e348）。该结论不具备统计意义，不构成策略优劣判断。
2. **执行模型**：全部 210 笔为买入（0 卖出），成交均为 `THEORETICAL_OPEN` 模拟（原始开盘价 + 约 5 bps 不利滑点，成交对开盘均值 +5.01 bps）；"100% 成交"不代表真实可成交性。费用合计：佣金 2,052.62、过户费 68.35、印花税 0、滑点 3,428.36，总执行成本 5,549.33 元。
3. **账务核验**：`WARNING`（errors=0, warnings=9；`publishable_absolute=True`，`excess_publishable=True`）；`fill_vs_order_reference_bps` 含隔夜跳空、不可当作滑点使用。
4. **数据就绪**：`stock_bars`/`index_bars` READY；`corporate_actions` 为 PARTIAL（4 只除权股票缺复权因子：000688、000833、600909、603100），可能影响当日收益精度。
5. **口径差异提醒**：若误用标准 close_to_close（-0.0732%）作为基准，全部 7 个账户都会被判为"跑赢"；本平台超额口径为 open_to_close 匹配基准，请勿混用。

---

## f4_placeholder_nav

**Question:** 当前累计净值是否受到历史占位数据影响？请说明 stored 与 derived/authoritative 的区别。

- status: `READY` · elapsed: 35.88s · tool calls: 8

- timings: first_event_ms=102, first_visible_token_ms=27978, first_tool_ms=3676, end_to_end_ms=35715, rounds=4

**Tool calls:**

- `get_system_health` (tc_51d7f1443b734d, OK, 92ms, cache_hit): 系统健康总体状态：HEALTHY；运行态 {'pipeline_run_id': 'day_forward_paper_20261230', 'trading_date': '2026-12-30', 'started_at': '2026-12-29T14:27:12.944901Z', 'completed_at': '2026-12-30T23:54:59.547964Z', 'duration': 120466.603, 'status': 'COMPLETED_WITH_WARNINGS', 'step_status': {'1': 'COMPLETED', '2': 'NEEDS_UPDATE', '3': 'COMPLETED_WITH_WARNINGS', '4': 'COMPLETED_WITH_WARNINGS', '5': 'COMPLETED', '6': 'COMPLETED', '7': 'COMPLETED', '8': 'COMPLETED', '9': 'COMPLETED', '10': 'COMPLETED', '11': 'COMPLETED',
- `get_data_quality` (tc_a04394d6242943, OK, 1055ms): 数据质量：缺口总数 2063，验证状态 {'failed': 6, 'passed_with_warnings': 7}，最新流水线异常 2 项（4 recently-traded symbols absent on 2026-12-30 (isolated non-trading candidates reported by readiness READY; status unknown); corporate_actions readiness=PARTIAL (missing adj factors understate value)）。
- `get_account_summary` (tc_b59d5800740c4e, OK, 3800ms): 7 个 PAPER 账户在 2026-12-30 合计日盈亏 -38,234.21 元（权益 6,961,765.79 / 初始 7,000,000.00）。 费用合计：佣金 2,052.62、过户费 68.35、印花税 0.00、滑点 3,428.36。 订单状态：{'FILLED': 210}。 基准（open_to_close，READY）：中证500 0.4216%，等权市场 -1.3283%，7账户绝对 -0.5462%，算术超额 -0.9678%，几何相对 -0.9637%。 独立账务核验：WARNING/level=WARNING（errors=0, warnings=9; publishable_absolute=True, excess_publishable=True）。
- `search_memory` (tc_65f32e0fd2644f, OK, 50ms): 记忆检索返回 0 条（共 0）。
- `get_pipeline_status` (tc_459ab38d7bca4d, OK, 4131ms): 每日流水线最新运行：day_forward_paper_20261230 状态 COMPLETED_WITH_WARNINGS；自动化调度器已安装=False。
- `compare_accounts` (tc_fdaf2c77156048, OK, 39ms): 账户对比：P003(low_volatility_top30) 累计 5,611.18；P005(max_lottery_low_top30) 累计 5,581.59；B001(theoretical_ew_market) 累计 0.00；P004(ivol_proxy_top30) 累计 -4,215.90；P006(reversal20_negative_control) 累计 -4,420.29；P001(low_amount_top30) 累计 -10,558.23；P007(random_top30_seed20260101) 累计 -14,073.10；P002(min_float_market_cap_top30) 累计 -16,159.46；中证500 2026-12-30 匹配区间(open_to_close) 0.4216% / 标准前收到收 -0.0732%；跑赢中证500（算术超额>0）：P003, P005；跑输：P004, P006, P001, P007, P002。
- `get_account_performance` (tc_cf8ab4df36ec49, OK, 28ms): 账户 P001 区间 all 表现：详细指标见数据。
- `get_account_daily_pnl` (tc_b06122b5fae04a, OK, 29ms): 2026-12-30 账户日盈亏合计 -38,234.21 元（nav_history 核对 -38,234.21 元，差 0.00 元）。

**Answer:**

## 结论

**账户自身的累计净值不受历史占位数据影响**（原因：本数据集只有 1 个交易日的历史，`inception_date=2026-12-30`，`n_points=1`）。**受占位数据影响的是基准（benchmark）NAV 字段**——`paper.sqlite` 的 `nav_history` 中 `benchmark_nav=1.000000` 是占位值，系统在展示超额收益时使用的是重算的 derived/authoritative 视图，而不是 stored 值。

数据口径：`data_mode=FORWARD_PAPER`，`data_version=dv_5d0a2d11d41b`，`as_of=2026-12-30`。

---

## 1. 当前累计净值（7 个 PAPER 账户，as_of 2026-12-30）

所有账户 `is_first_day=true`、`inception_date=2026-12-30`、`drawdown=0.0`，即**累计净值 = 当日净值**，不存在"历史占位行累积"这一情形（`nav_history` 表中每个账户只有 1 行，共 9 行）。

| 账户 | 策略 | 累计净值 (nav) | 累计/当日 PnL (CNY) | 首日 |
|---|---|---|---|---|
| P001 | low_amount_top30 | 0.989442 | -10,558.23 | 是 |
| P002 | min_float_market_cap_top30 | 0.983841 | -16,159.46 | 是 |
| P003 | low_volatility_top30 | 1.005611 | +5,611.18 | 是 |
| P004 | ivol_proxy_top30 | 0.995784 | -4,215.90 | 是 |
| P005 | max_lottery_low_top30 | 1.005582 | +5,581.59 | 是 |
| P006 | reversal20_negative_control | 0.995580 | -4,420.29 | 是 |
| P007 | random_top30_seed20260101 | 0.985927 | -14,073.10 | 是 |
| 合计 | — | 权益 6,961,765.79 / 初始 7,000,000.00 | **-38,234.21** | — |

账务一致性（`get_account_daily_pnl`, tc_b06122b5fae04a）：`accounts` 表日盈亏合计 **-38,234.21** 与 `nav_history` 合计 **-38,234.21**，`diff_cny = 0.00`, `matches = true`。即账户净值序列本身是自洽的，没有把占位行计入。

---

## 2. stored vs derived/authoritative 的区别

| 维度 | **stored（原始入库值）** | **derived / authoritative（重算权威值）** |
|---|---|---|
| 定义 | `paper.sqlite` 中 `nav_history` / `accounts` 表里原样写入的字段 | 由本地标准化行情（`index_bars` / `stock_bars`）按**匹配区间**重算得出 |
| 当前取值 | `stored_benchmark_nav = 1.0`，`stored_benchmark_nav_is_placeholder = true`；基准账户 B001、B002 的 `nav = 1.0`（占位） | `authoritative_benchmark_nav = 1.004216`（中证500），`authoritative_equal_weight_nav = 0.986717`（等权市场） |
| 来源标注 | 写入时点的运行时字段 | `authoritative_source = "recomputed_from_local_standardized_data"`，`authoritative_status = "READY"` |
| 视图标签 | 原始视图（不覆盖） | `view_label = "RESTATED_DERIVED_BENCHMARK_VIEW"` |
| 是否改写库 | — | **不改写**：`original_paper_db_modified = false`，`restatement.note` 明确说明 "ORIGINAL nav_history benchmark_nav=1.000000 placeholder rows are preserved in the DB… The DB is never rewritten here." |
| 区间口径 | 占位值无区间含义 | 首日按 **open-to-close**（B002 匹配首日区间），此后 close-to-close（`benchmark_interval="open_to_close"`） |
| 用途 | **审计留痕**（溯源、不可变快照） | **对外展示与超额收益计算** |

### 为什么这个区分重要（量化影响）

2026-12-30 中证500：`open=6284.892, close=6311.386, prev_close=6316.007`，`return_open_to_close = +0.4216%`，`return_close_to_close = -0.0732%`。

- 若误用 stored 占位 `benchmark_nav=1.0`（隐含基准收益 0%），7 账户组合的算术超额会被算成 -0.5462%；
- 使用 authoritative 值：`benchmark_return = +0.4216%`，组合绝对收益 -0.5462%，**算术超额 = -0.9678%**，几何相对 = -0.9637%（`benchmark_view.aggregate`, tc_cf8ab4df36ec49 / tc_fdaf2c77156048）。

也就是说，占位值会让超额收益产生约 **+0.42 个百分点** 的高估（对等权基准 B001 更严重：authoritative 等权收益 -1.3283%，占位 0%，偏差约 0.79pp）。单个账户同理，例如 P001：stored 1.0 vs authoritative 1.004216，算术超额从 -1.0558% 变为 -1.4774%。

---

## 3. 需要关注的边界与限制

1. **历史长度 = 1 天**：所有 PAPER 账户 `inception_date=2026-12-30`、`n_points=1`，`get_account_performance(P001, range=all)` 的 `metrics={}`、`benchmark=null`。因此"累计净值"目前等同于首日净值，累计风险指标（年化、最大回撤、夏普）尚不可计算——这是数据不足，不是 0。
2. **B001 基准账户本身仍显示 nav=1.0**（`get_account_summary` tc_b59d5800740c4e：B001 `nav=1.0, daily_pnl=0.0`），同时流水线 run_state 标记 `affected_accounts=["B001"]`、`benchmark_return=-0.0132825`。即 stored 层的 B001/B002 仍是占位状态，只有 derived 视图可用——引用 B001/B002 的 stored NAV 时不可作为业绩。
3. **derived 视图是"重述"而非原始记录**：报告时必须标注 `RESTATED_DERIVED_BENCHMARK_VIEW`，不能伪装成入库原始值。
4. **估值相关的数据质量提示**（`get_data_quality` tc_a04394d6242943，`get_system_health` tc_51d7f1443b734d）：`corporate_actions` readiness = PARTIAL（2026-12-30 除权日 4 只分红股 000688/000833/600909/603100 缺 `adj_factor`），`stock_bars` READY（5576/5584，4 只近期活跃股当日缺 bar：000679/000826/002620/300212），流水线 `day_forward_paper_20261230` 状态 `COMPLETED_WITH_WARNINGS`（step2 `NEEDS_UPDATE`、step4 异常 2 项、step13/14 因非调仓日跳过）。这些是**估值与数据完备性**问题，不是占位数据问题，但对当日净值精度有轻微影响。
5. 执行侧：210 笔订单全部 `FILLED`，为 THEORETICAL_OPEN 模拟成交（开盘价 + 约 5bp 逆向滑点），100% 成交不代表真实可成交性；`execution_parity.overall_status=PARTIAL`。
6. 本数据集为 `FORWARD_PAPER`（前向模拟/纸上账户），非真实资金；研究侧 2016–2025 历史为探索性（exploratory），不构成样本外证据。

---

**引用清单**
- `get_account_summary` / tc_b59d5800740c4e（`paper.sqlite`, as_of 2026-12-30）
- `get_account_daily_pnl` / tc_b06122b5fae04a（对账 diff 0.00）
- `get_account_performance` / tc_cf8ab4df36ec49（P001，`RESTATED_DERIVED_BENCHMARK_VIEW`）
- `compare_accounts` / tc_fdaf2c77156048（8 账户对比）
- `get_data_quality` / tc_a04394d6242943、`get_system_health` / tc_51d7f1443b734d、`get_pipeline_status` / tc_459ab38d7bca4d（run_id `day_forward_paper_20261230`）
- `data_mode=FORWARD_PAPER`, `data_version=dv_5d0a2d11d41b`, `as_of=2026-12-30`

---

## f5_accounting

**Question:** 当前账户账务核验是否通过？存在哪些告警？能否发布超额收益？

- status: `READY` · elapsed: 32.25s · tool calls: 8

- timings: first_event_ms=104, first_visible_token_ms=21024, first_tool_ms=3160, end_to_end_ms=32082, rounds=5

**Tool calls:**

- `get_account_summary` (tc_88c8865746fa47, OK, 5228ms): 7 个 PAPER 账户在 2026-12-30 合计日盈亏 -38,234.21 元（权益 6,961,765.79 / 初始 7,000,000.00）。 费用合计：佣金 2,052.62、过户费 68.35、印花税 0.00、滑点 3,428.36。 订单状态：{'FILLED': 210}。 基准（open_to_close，READY）：中证500 0.4216%，等权市场 -1.3283%，7账户绝对 -0.5462%，算术超额 -0.9678%，几何相对 -0.9637%。 独立账务核验：WARNING/level=WARNING（errors=0, warnings=9; publishable_absolute=True, excess_publishable=True）。
- `get_account_risk` (tc_928fb9e3566c4c, OK, 9ms): 风险快照覆盖 9 个账户，风险告警 2 条。
- `get_forward_quality` (tc_1036eda3bd294b, OK, 145ms): 前向质量：观测组合 3 组，确认记录 []，评估状态 [{'status': 'INSUFFICIENT_DATA', 'n': 9}]；每日因子观测最新信号日 2026-12-30。
- `get_account_daily_pnl` (tc_8080766ffeed45, OK, 27ms): 2026-12-30 账户日盈亏合计 -38,234.21 元（nav_history 核对 -38,234.21 元，差 0.00 元）。
- `get_account_summary` (tc_1ccaf27acead4c, OK, 143ms): 7 个 PAPER 账户在 2026-12-30 合计日盈亏 -38,234.21 元（权益 6,961,765.79 / 初始 7,000,000.00）。 订单状态：{'FILLED': 210}。 基准（open_to_close，READY）：中证500 0.4216%，等权市场 -1.3283%，7账户绝对 -0.5462%，算术超额 -0.9678%，几何相对 -0.9637%。 独立账务核验：WARNING/level=WARNING（errors=0, warnings=9; publishable_absolute=True, excess_publishable=True）。
- `get_system_health` (tc_c7e64cdd693e45, OK, 100ms): 系统健康总体状态：HEALTHY；运行态 {'pipeline_run_id': 'day_forward_paper_20261230', 'trading_date': '2026-12-30', 'started_at': '2026-12-29T14:27:12.944901Z', 'completed_at': '2026-12-30T23:54:59.547964Z', 'duration': 120466.603, 'status': 'COMPLETED_WITH_WARNINGS', 'step_status': {'1': 'COMPLETED', '2': 'NEEDS_UPDATE', '3': 'COMPLETED_WITH_WARNINGS', '4': 'COMPLETED_WITH_WARNINGS', '5': 'COMPLETED', '6': 'COMPLETED', '7': 'COMPLETED', '8': 'COMPLETED', '9': 'COMPLETED', '10': 'COMPLETED', '11': 'COMPLETED',
- `get_forward_summary` (tc_537475e491104e, OK, 22ms): 前向台账：预测 None，真实前瞻 None，回填 None，有效已实现收益 None，待评估 None。 每日因子观测：最新信号日 2026-12-30，观测 9。
- `get_system_health` (tc_236b2de9c56944, OK, 89ms): 系统健康总体状态：HEALTHY；运行态 {'pipeline_run_id': 'day_forward_paper_20261230', 'trading_date': '2026-12-30', 'started_at': '2026-12-29T14:27:12.944901Z', 'completed_at': '2026-12-30T23:54:59.547964Z', 'duration': 120466.603, 'status': 'COMPLETED_WITH_WARNINGS', 'step_status': {'1': 'COMPLETED', '2': 'NEEDS_UPDATE', '3': 'COMPLETED_WITH_WARNINGS', '4': 'COMPLETED_WITH_WARNINGS', '5': 'COMPLETED', '6': 'COMPLETED', '7': 'COMPLETED', '8': 'COMPLETED', '9': 'COMPLETED', '10': 'COMPLETED', '11': 'COMPLETED',

**Answer:**

# 纸面账户账务核验与超额收益发布状态（as_of 2026-12-30）

**数据口径**：data_mode=FORWARD_PAPER（前瞻纸面/模拟，非真实资金、非样本外已实现业绩），data_version=`dv_5d0a2d11d41b`，as_of=2026-12-30。

## 1. 账务核验结论：**通过（WARNING 级），无 ERROR**

| 项目 | 结果 | 来源 |
|---|---|---|
| 核验级别 | `WARNING`（level=WARNING） | get_account_summary `tc_88c8865746fa47` |
| errors / warnings | **0 / 9** | 同上 |
| 账户数 / 合计日盈亏 | 7 个 PAPER 账户，日盈亏 **-38,234.21 元** | 同上 |
| 权益 vs 初始资金 | 6,961,765.79 / 7,000,000.00 | 同上 |
| 恒等式核对（accounts vs nav_history） | 差额 **0.00 元**（-38,234.21 = -38,234.21） | get_account_daily_pnl `tc_8080766ffeed45` |
| 现金/市值恒等、负现金检查 | `negative_cash_accounts`: 空；`min_available_cash_cny`=8,438.31 | get_account_summary `tc_1ccaf27acead4c` |
| 委托与成交 | 210 笔订单全部 FILLED，`duplicate_idempotency_keys`=0 | 同上 |
| 交易成本 | 佣金 2,052.62 / 过户费 68.35 / 印花税 0.00 / 滑点 3,428.36；显性费用合计 2,120.97，含滑点总执行成本 5,549.33 | `tc_88c8865746fa47` |
| 执行审计 | 手数违规 0、费用不匹配 0、买入印花税 0、成交价 vs 原始开盘均值 **+5.01 bps**（4.35–6.67） | `tc_1ccaf27acead4c` |
| 重复/未决项 | 重复订单 0、重复成交 0、重复台账键 0、重复 NAV 行 0、未结算 0、长停牌 0 | get_system_health `tc_236b2de9c56944` |

**核验性质说明**：9 条 WARNING 属于数据/基准口径层面的告警（非账务错误），核心账务恒等式全部 0 差额。

## 2. 存在的告警

**(a) 风险告警：2 条，均为 INFO 级**（get_account_risk `tc_928fb9e3566c4c`，覆盖 9 个账户）

| alert_id | 账户 | 规则 | 值 / 阈值 | 严重级别 | 处置 |
|---|---|---|---|---|---|
| `33899b209cdea562` | **B002** | cash_ratio_min | 0.000000 < 0.005 | INFO | recorded_alert_only_no_behaviour_change |
| `9b5220555df85931` | **B001** | cash_ratio_min | 0.000000 < 0.005 | INFO | recorded_alert_only_no_behaviour_change |

两只均为 **BENCHMARK_THEORETICAL 理论基准账户**（B001 等权市场、B002），仅记录不改变行为；**7 个 PAPER 账户 n_alerts 均为 0**。

**(b) 系统/管线的告警性状态**
- 管线 `day_forward_paper_20261230`（2026-12-30）状态 **COMPLETED_WITH_WARNINGS**，step 2 为 `NEEDS_UPDATE`，step 3/4 为 `COMPLETED_WITH_WARNINGS`；`affected_accounts`=[B001]；step 13/14 因非调仓日 SKIPPED（get_system_health `tc_c7e64cdd693e45`）。
- 数据就绪 **PARTIAL**：`corporate_actions` 覆盖率 0.0，除权日 2026-12-30 有 4 只分红股缺复权因子（`000688`, `000833`, `600909`, `603100`）；`stock_bars` READY 但缺 4 个标的（样本 `000679`），指数与交易日历 READY。
- 账户/纸面分区状态仍为 HEALTHY，`consecutive_success_days`=2，`consecutive_failures`=0，最近备份 `backup_20261230T235628Z_after_1230_real_run` 校验通过（hash_only_manifest）。

## 3. 超额收益能否发布：**技术上可发布（publishable），但展示时必须带足限定语，且不具备真实前瞻业绩说服力**

**工具判定**：`publishable_absolute=True`，`excess_publishable=True`（`tc_88c8865746fa47`）；基准状态 `benchmark_status=READY`，口径为 open-to-close。

| 指标 | 数值 | 来源 |
|---|---|---|
| 7 账户合计绝对收益 | **-0.5462%** | `tc_88c8865746fa47` |
| 中证500 匹配基准（open_to_close） | **+0.4216%** | 同上 |
| 等权市场基准（open_to_close） | **-1.3283%** | 同上 |
| 算术超额 | **-0.9678%** | 同上 |
| 几何相对 | **-0.9637%** | 同上 |
| 标准中证500 收盘对收盘 | -0.0732% | 同上 |

**发布前必须披露的四项限制：**

1. **样本仅 1 个交易日**：所有 7 个账户 `inception_date` 与 `inception_date=2026-12-30`、`is_first_day=true`，无任何历史净值序列，不可做统计显著性/年化判断（风险快照明确 `annualized_sharpe=null`、`rolling_vol_status=INSUFFICIENT_HISTORY`）。
2. **基准为重建视图**：`view_label=RESTATED_DERIVED_BENCHMARK_VIEW`，原存储的 B002/基准 NAV 是占位值（`stored_benchmark_nav_is_placeholder=true`，nav=1.0），超额由本地标准化数据重算；且中证500 首日匹配区间为 open-to-close，与收盘对收盘口径不可混用。
3. **前瞻台账尚无有效已实现收益**：get_forward_summary `tc_537475e491104e` 与 get_forward_quality `tc_1036eda3bd294b` 显示 — `valid_evaluations=0`、`valid_realized_returns=0`、`pending=9`、`legacy_insufficient_data_evaluations=9`，9 条评估记录状态为 `INSUFFICIENT_DATA`，`confirmations=[]`，proof grade 为空；组合分布：TRUE_PROSPECTIVE 9 条（WAITING_FOR_EXIT）、BACKFILLED 9 条（8 EVALUATED + 1 PARTIALLY_EVALUATED）。因此**不存在可用于业绩宣称的前瞻核验证据**。
4. **执行模型为理论价格**：全部为 `THEORETICAL_OPEN` 模拟（原始开盘价 + 约 5 bps 逆向滑点），`fills_above_day_high=23` 属有效价格在 open=high 的审计现象；`100% filled` 不代表真实市场可成交。

**结论**：账务核验 **通过（WARNING）**、超额字段 **标记为可发布**，但该日超额为 **负值（-0.9678% 算术）**，且建立在 T+1 单日、重建基准、零有效前瞻评估之上——建议仅以「首日模拟试运行、口径受限、不构成业绩结论」的形式在 /paper 页展示，**不得**作为策略收益或超额能力的证据发布。

---
证据引用：get_account_summary(`tc_88c8865746fa47`, `tc_1ccaf27acead4c`)、get_account_daily_pnl(`tc_8080766ffeed45`)、get_account_risk(`tc_928fb9e3566c4c`)、get_system_health(`tc_c7e64cdd693e45`, `tc_236b2de9c56944`)、get_forward_summary(`tc_537475e491104e`)、get_forward_quality(`tc_1036eda3bd294b`)；data_mode=FORWARD_PAPER，data_version=dv_5d0a2d11d41b，as_of=2026-12-30；涉及账户 P001–P007、B001、B002，管线 run_id=day_forward_paper_20261230。

---

## f6_replay_multiday

**Question:** V1 和 V2 多日重放是否存在经济结果差异？当前真实数据支持多少个交易日的重放？

- status: `READY` · elapsed: 45.85s · tool calls: 8

- timings: first_event_ms=132, first_visible_token_ms=40655, first_tool_ms=3831, end_to_end_ms=45785, rounds=5

**Tool calls:**

- `get_execution_replay` (tc_878662be13a24a, OK, 7621ms): V1/V2 固定订单重放 2026-12-30..2026-12-30（1 个交易日，7 个账户）：V2 成交 210 笔，期末权益 6,961,765.79，PnL -38,234.21；V2−V1 差异：现金 0.00、权益 0.00、commission 0.00、slippage 0.00、execution_notional -3428.36（仅口径差异）。
- `get_execution_parity` (tc_83c2d452fa684e, OK, 2ms): 执行一致性整体：PARTIAL（all_passed=False）；注意为 PARTIAL，legacy 引擎并非全量一致。
- `get_data_coverage` (tc_634069653d694d, OK, 3086ms): 数据覆盖：data_version=dv_5d0a2d11d41b，最新股票日期 2026-12-30，最新指数日期 2026-12-30。
- `get_data_quality` (tc_e7f71b7371854b, OK, 1418ms): 数据质量：缺口总数 2063，验证状态 {'failed': 6, 'passed_with_warnings': 7}，最新流水线异常 2 项（4 recently-traded symbols absent on 2026-12-30 (isolated non-trading candidates reported by readiness READY; status unknown); corporate_actions readiness=PARTIAL (missing adj factors understate value)）。
- `get_account_daily_pnl` (tc_7ca4ebdc6e7740, OK, 16ms): 2026-12-30 账户日盈亏合计 -10,558.23 元（nav_history 核对 -10,558.23 元，差 0.00 元）。
- `get_execution_replay` (tc_b5fb8c64a88b43, OK, 7484ms): V1/V2 固定订单重放 2026-12-01..2026-12-30（1 个交易日，7 个账户）：V2 成交 210 笔，期末权益 6,961,765.79，PnL -38,234.21；V2−V1 差异：现金 0.00、权益 0.00、commission 0.00、slippage 0.00、execution_notional -3428.36（仅口径差异）。
- `get_account_daily_pnl` (tc_9f9bc14bf0bc43, OK, 37ms): 2026-12-30 账户日盈亏合计 -10,558.23 元（nav_history 核对 -10,558.23 元，差 0.00 元）。
- `get_execution_replay` (tc_7dfd0fdf2ec44b, OK, 315ms): V1/V2 固定订单重放 2026-12-29..2026-12-29（1 个交易日，7 个账户）：V2 成交 0 笔，期末权益 7,000,000.00，PnL 0.00；V2−V1 差异：现金 0.00、权益 0.00、commission 0.00、slippage 0.00、execution_notional 0.00（仅口径差异）。

**Answer:**

## 结论

**1) 经济结果无差异。** 在唯一有冻结订单的交易日上，V1 与 V2 的现金、持仓市值、权益、当日盈亏、佣金、滑点、过户费、印花税、总执行成本**逐项完全一致**（差异均为 0.00）。唯一不一致的是 `execution_notional`（−3,428.36 元）和“成交价高于当日最高价”的计数（V1=23 笔，V2=0 笔），属**口径/记账基准差异**，不构成经济结果差异。

**2) 当前真实数据只支持 1 个交易日的有效重放（2026-12-30）。** 请求 2026-12-01 至 2026-12-30 的区间被裁剪为 `calendar: ["2026-12-30"]`；7 个账户的 `prior_states` 全部为 `status=INITIAL_CAPITAL / prior_date=null`，说明尚无可用的已校验前序 nav_history 链路，因此**多日连续重放（multi-day chain）目前不可用**。2026-12-29 单独重放为 0 笔成交、权益 7,000,000.00、PnL 0.00，无经济内容。

---

## 证据明细（data_mode=FORWARD_PAPER, data_version=dv_5d0a2d11d41b, as_of=2026-12-30）

### V1 vs V2 差异（窗口 2026-12-30..2026-12-30，7 个账户 P001–P007）
来源：`get_execution_replay`，tool_call_id `tc_878662be13a24a`

| 指标（V2 − V1） | 数值 |
|---|---|
| 成交笔数 | 0 |
| 成交总量 (total_quantity) | 0 |
| effective_notional | 0.00 |
| execution_notional | **−3,428.36** |
| commission | 0.00 |
| stamp_duty / transfer_fee | 0.00 / 0.00 |
| slippage_cost | 0.00 |
| impact_cost | 0.00 |
| total_execution_cost | 0.00 |
| cash_total | 0.00 |
| market_value_total | 0.00 |
| equity_total | 0.00 |
| pnl_total | 0.00 |
| nav_diff / daily_pnl_diff | 0.00 / 0.00 |
| n_above_day_high_execution | −23 |

绝对水平（两版本完全一致）：成交 210 笔，总量 2,054,155 股，effective_notional 6,841,860.56，佣金 2,052.62，过户费 68.35，滑点 3,428.36，total_execution_cost 5,549.33，现金 156,018.47，市值 6,805,747.32，**期末权益 6,961,765.79，PnL −38,234.21**。

口径解释（证据内数值自洽）：
- V1 `execution_notional` 6,841,860.56 = `effective_notional`；V2 `execution_notional` 6,838,432.20 = effective_notional − 3,428.36（即滑点成本从成交额中扣除计算的口径差）。
- 两版本的 `slippage_cost` 同为 3,428.36、`total_execution_cost` 同为 5,549.33，故资金与净值路径不受影响。
- V1 有 23 笔成交价高于当日最高价（`n_above_day_high_execution=23`），V2 为 0；这是价格约束校验的修正，未改变成交数量与金额。
- `order_outcome_differences` 为空（无订单层面结果差异），`v2_daily.reconciliation_all_pass=true`，`anomalies` 为空。

### 支持的重放天数
来源：`get_execution_replay`，tool_call_id `tc_b5fb8c64a88b43`（2026-12-01..2026-12-30）、`tc_7dfd0fdf2ec44b`（2026-12-29）

- 区间 2026-12-01..2026-12-30 实际返回 `calendar: ["2026-12-30"]`，`replay_class: FIXED_ORDERS`，仅 1 个交易日。
- 7 个账户（P001–P007）的 `prior_states` 均为 `INITIAL_CAPITAL`，`prior_date: null`，`pending_orders: []`，`corporate_actions_reflected_through: null` → 无前序已校验状态，无法串成多日链。
- 2026-12-29：`n_trades=0`，`cash_total=7,000,000.00`，`market_value_total=0.00`，`pnl_total=0.00`，差异全为 0。

---

## 必须声明的限制与风险

1. **重放类型受限**：仅支持 `FIXED_ORDERS`（冻结订单）重放；工具明确注明**全策略重放（full-strategy replay）为 UNSUPPORTED**。
2. **执行一致性为 PARTIAL**：`get_execution_parity`（tool_call_id `tc_83c2d452fa684e`）显示 `overall_status=PARTIAL`、`all_passed=false`；范围为“60 日修复后 L1–L10 PASS；250 日仅覆盖独立参考 L1–L5（未重跑修复后完整回放）；旧版引擎对比不构成完整 L1–L10 对等性”。
3. **数据就绪度 PARTIAL**：`get_data_coverage`（`tc_634069653d694d`）与 `get_data_quality`（`tc_e7f71b7371854b`）显示 2026-12-30 `overall_status=PARTIAL`，`corporate_actions` 缺 4 只除权分红股（000688、000833、600909、603100）的 `adj_factor`，`coverage_ratio=0.0`；`stock_bars` READY（覆盖 0.999283，缺失 000679、000826、002620、300212）。当日重放未标记异常，但除权因子缺失在涉及分红股时可能低估价值。
4. **重放非前瞻证据**：工具 note 明确 “Frozen-order replay from validated prior nav_history snapshot; no DB writes; synthetic/historical replay is NOT forward evidence.”
5. 校验存在历史失败记录（`validation_summary: failed=6, passed_with_warnings=7`）；缺口总数 2,063，属长期数据缺口，不直接改变本次结论。

**如需扩展重放天数**：需先补齐并校验 2026-12-29 及更早交易日的 `nav_history`/持仓/待成交订单快照链路（当前为 `INITIAL_CAPITAL` 起点），并解决 `corporate_actions` 缺少的复权因子；在完成前，多日重放的经济结论**不可外推**。

---

## f7_benchmark_missing

**Question:** 如果基准数据缺失，哪些分析仍然可信？哪些结果不能发布？

- status: `READY` · elapsed: 27.43s · tool calls: 6

- timings: first_event_ms=132, first_visible_token_ms=19907, first_tool_ms=4179, end_to_end_ms=27143, rounds=3

**Tool calls:**

- `get_data_quality` (tc_90375ad5ded847, OK, 1443ms): 数据质量：缺口总数 2063，验证状态 {'failed': 6, 'passed_with_warnings': 7}，最新流水线异常 2 项（4 recently-traded symbols absent on 2026-12-30 (isolated non-trading candidates reported by readiness READY; status unknown); corporate_actions readiness=PARTIAL (missing adj factors understate value)）。
- `get_data_coverage` (tc_54a8f2017a7140, OK, 3320ms): 数据覆盖：data_version=dv_5d0a2d11d41b，最新股票日期 2026-12-30，最新指数日期 2026-12-30。
- `get_execution_parity` (tc_613c3e7f08ef4f, OK, 6ms): 执行一致性整体：PARTIAL（all_passed=False）；注意为 PARTIAL，legacy 引擎并非全量一致。
- `get_forward_quality` (tc_8d7fa945ab0a4b, OK, 18ms): 前向质量：观测组合 3 组，确认记录 []，评估状态 [{'status': 'INSUFFICIENT_DATA', 'n': 9}]；每日因子观测最新信号日 2026-12-30。
- `get_forward_summary` (tc_ce1ea228ca6549, OK, 16ms): 前向台账：预测 None，真实前瞻 None，回填 None，有效已实现收益 None，待评估 None。 每日因子观测：最新信号日 2026-12-30，观测 9。
- `get_system_health` (tc_b8301ab5ee2b4c, OK, 99ms): 系统健康总体状态：HEALTHY；运行态 {'pipeline_run_id': 'day_forward_paper_20261230', 'trading_date': '2026-12-30', 'started_at': '2026-12-29T14:27:12.944901Z', 'completed_at': '2026-12-30T23:54:59.547964Z', 'duration': 120466.603, 'status': 'COMPLETED_WITH_WARNINGS', 'step_status': {'1': 'COMPLETED', '2': 'NEEDS_UPDATE', '3': 'COMPLETED_WITH_WARNINGS', '4': 'COMPLETED_WITH_WARNINGS', '5': 'COMPLETED', '6': 'COMPLETED', '7': 'COMPLETED', '8': 'COMPLETED', '9': 'COMPLETED', '10': 'COMPLETED', '11': 'COMPLETED',

**Answer:**

## 结论概要

**先纠正前提**：截至 `as_of=2026-12-30`（`data_version=dv_5d0a2d11d41b`，`data_mode=FORWARD_PAPER`），**基准数据并没有缺失** —— `index_bars` 就绪状态为 `READY`，`coverage_ratio=1.0`，`expected_symbols=4 / received_symbols=4`，`required_symbols=["000300","000905","000852","932000"]`，`missing_symbols_count=0`（tc_90375ad5ded847 / tc_54a8f2017a7140）。

但同日流水线确实记录过基准迟到：`day_forward_paper_20261230`（`run_status=COMPLETED_WITH_WARNINGS`）的 step2 原因写明 `stale=['index_bars']`、`index_bars: STALE`，直到 `2026-12-30T23:54:10Z` 才入库。**所以「基准缺失窗口」是真实存在的风险场景，下面的分层适用**。当前真正的缺口在别处：`corporate_actions` 为 `PARTIAL`（000688 / 000833 / 600909 / 603100 除权日缺 `adj_factor`，step5 对账户应用数 `=0`）。

---

## 一、基准缺失时**仍然可信**的分析（基准无关）

| 类别 | 说明 | 依据 |
|---|---|---|
| 数据就绪/覆盖/日历 | 只看 `stock_bars` / `trade_calendar`，不依赖指数 | `stock_bars` READY（5576/5584，0.999283）；日历 9040 个交易日、2027-12-31 至、无重复（tc_54a8f2017a7140） |
| 横截面因子统计 | Rank IC 均值/IR/HAC t、分层单调性、覆盖度属「收益与因子」内部关系，不需基准 | 方法论；注意 2016–2025 全部为**探索性** |
| 组合绝对表现 | NAV、区间收益、年化波动、最大回撤（前提是复权因子完整） | tc_613c3e7f08ef4f 指出执行层仅 60d 修复后 L1–L10 PASS |
| 费用与执行核算 | 手续费、滑点、订单/成交对账、拒单、现金-市值恒等式、重复单检测 | `reconciliation_anomalies=0`, `duplicate_orders=0`, `duplicate_trades=0`（tc_b8301ab5ee2b4c） |
| 纯成本/纯选股归因片段 | 费用、滑点项不依赖基准（**市场/残差项不可用**） | 工具能力边界 |
| 仓位与可行性诊断 | 权重、集中度、换手、停牌/退市标记 | `suspended_symbols_count=8`, `delisted_symbols_count=341` |
| 运维健康 | 流水线步级状态、备份校验、作业中心 | 备份 `backup_20261230T235628Z_after_1230_real_run`，`verified=true`（hash_only） |

**方法学要求**：基准缺失时，上述结果中凡带「相对」字样的字段必须输出为 **`—`（null）**，严禁回填 0 或用股票等权替代基准并仍称「相对基准」。

---

## 二、**不能发布**的结果

### 1. 直接依赖基准（缺失即禁发）
- 超额收益（excess return）、信息比率、跟踪误差、相对净值曲线、跑赢/跑输基准的频率
- **市场 beta、市场归因项、牛熊分区间表现**、对基准的择时/择 beta 结论
- 任何“相对 CSI500/CSI300/中证1000/国证2000”的结论（本平台基准恰为 000300 / 000905 / 000852 / 932000）

### 2. 即使基准完好，**当前也禁发**（更硬的阻塞）
| 禁发内容 | 原因（来自工具结果） |
|---|---|
| 前向/真实前瞻业绩 | `valid_realized_returns=0`、`valid_evaluations=0`；评估记录 9 条全部 `INSUFFICIENT_DATA`（tc_8d7fa945ab0a4b / tc_ce1ea228ca6549） |
| 把回填观测当样本外 | 18 条观测中 9 条 `BACKFILLED`、9 条 `TRUE_PROSPECTIVE`；`confirmations=[]`，无 proof grade 确认 → 不得称「已确认前瞻」 |
| 除权日 4 只股票的收益/估值 | 000688 / 000833 / 600909 / 603100 缺 `adj_factor`，官方口径明确「missing adj factors understate value」 |
| 引擎一致性/复现性断言 | `get_execution_parity` 整体 `PARTIAL`、`all_passed=false`；250 日仅覆盖 L1–L5，旧引擎对比**不构成**完整 L1–L10 对等 |
| 研究结论的「历史研究」定位 | 数据质量标记：2016–2025 历史均为**探索性**，不是真样本外 |
| 含 ST 当前状态、涨跌停价、集合竞价量、校准冲击成本的结果 | 明确为模型缺口：ST 仅深市有历史、涨跌停/竞价量/冲击成本不可得 |
| 单日净值若依赖分红入账 | `corporate_actions` `PARTIAL`、`step5_corporate_actions_applied_accounts=0` → 当日账户未计入分红调整 |
| 明细缺口全域可用性 | 缺口总记录 `2063` 条；验证仅 6 failed / 7 passed_with_warnings（tc_90375ad5ded847） |

---

## 三、发布前的判定清单（建议固化为发布闸门）

1. **基准闸门**：`index_bars.readiness_status == READY` 且 `missing_symbols_count == 0` → 否则所有相对指标渲染为 `—`，报告标题去掉「超额/Alpha」。
2. **复权闸门**：`corporate_actions == READY` → 当前为 `PARTIAL`，含 4 只除权票的任何结论须加免责标注或剔除。
3. **前瞻闸门**：`valid_realized_returns > 0` 且 `confirmations` 非空 → 当前为 0 / 空，禁止任何「前瞻验证成功」表述。
4. **一致性闸门**：`execution_parity.all_passed == true` → 当前 `PARTIAL`，只能发布「60 日修复后 L1–L10 PASS、250 日仅 L1–L5」的范围限定表述。
5. **定位闸门**：任何 2016–2025 结论强制标注 EXPLORATORY。

## 四、签发标注（引证）

- 数据版本：`dv_5d0a2d11d41b`；`as_of=2026-12-30`；`data_mode=FORWARD_PAPER`；流水线 `day_forward_paper_20261230`
- 证据：`get_data_quality` / `tc_90375ad5ded847`；`get_data_coverage` / `tc_54a8f2017a7140`；`get_execution_parity` / `tc_613c3e7f08ef4f`；`get_forward_quality` / `tc_8d7fa945ab0a4b`；`get_forward_summary` / `tc_ce1ea228ca6549`；`get_system_health(section=forward)` / `tc_b8301ab5ee2b4c`；验证批次 `val_20261229T094327Z_ca146d`、`val_20261229T080913Z_a09dae`
- 路由：`/data-center?tab=quality`、`/data-center`、`/operations`、`/forward`、`/health`
- **诚实缺口**：本次未取 `get_account_performance` / `get_account_attribution` 的账户级明细，故上述禁发清单是按工具能力与就绪状态推导的**规则层判定**，未针对某一具体账户的基准对比字段做实测核对；如需逐字段核对，请指定 account_id 与日期。

---

## f8_long_term

**Question:** 现有样本是否足以判断策略长期有效？

- status: `READY` · elapsed: 14.91s · tool calls: 3

- timings: first_event_ms=137, first_visible_token_ms=2712, first_tool_ms=3407, end_to_end_ms=14341, rounds=2

**Tool calls:**

- `get_forward_summary` (tc_b5f276322f3a45, OK, 15ms): 前向台账：预测 None，真实前瞻 None，回填 None，有效已实现收益 None，待评估 None。 每日因子观测：最新信号日 2026-12-30，观测 9。
- `get_forward_quality` (tc_7c1a3cd67ada4a, OK, 14ms): 前向质量：观测组合 3 组，确认记录 []，评估状态 [{'status': 'INSUFFICIENT_DATA', 'n': 9}]；每日因子观测最新信号日 2026-12-30。
- `get_forward_observations` (tc_852493c8feb345, OK, 10ms): 返回 18 条前向观测（共 18），provenance 分布 {'BACKFILLED': 9, 'TRUE_PROSPECTIVE': 9}

**Answer:**

## 结论：**不足以判断**（现有样本的有效前向证据接近于零）

直接结论：当前前向台账里**没有任何一条已实现收益可用于验证策略长期有效性**——有效已实现收益记录数 = 0，独立观测日 = 1。据此判断"策略长期有效"在统计上不成立；任何结论此刻都应写成 **inconclusive / 待样本累积**。

---

### 1. 样本账本现状（证据）

| 指标 | 数值 | 来源 |
|---|---|---|
| 前向观测总数 | 18 | `get_forward_observations` / `get_forward_summary` |
| TRUE_PROSPECTIVE（真前瞻） | 9 | t¹ |
| BACKFILLED（回填） | 9 | t¹ |
| 有效已实现收益记录数 | **0** | t¹ |
| 有效评估次数（valid_evaluations） | **0** | t¹ |
| 独立观测日（independent_observation_days） | **1** | t¹ |
| 独立目标日（independent_target_days） | **1** | t¹ |
| 评估状态分布 | INSUFFICIENT_DATA × 9 | t² |
| 发布确认记录（confirmations） | **[] 空** | t² |
| 每日因子观测数 / 已评估数 | 9 / **0**；最新信号日 2026-12-30 | t¹、t² |

> t¹ = `get_forward_summary` tool_call_id `tc_b5f276322f3a45`
> t² = `get_forward_quality` tool_call_id `tc_7c1a3cd67ada4a`
> 观测明细 = `get_forward_observations` tool_call_id `tc_852493c8feb345`
> data_mode = FORWARD_PAPER；data_version = `dv_5d0a2d11d41b`；as_of = 2026-12-30

### 2. 为什么样本不足——三个独立的结构性缺口

**(a) 真前瞻观测全部"未平仓"，尚无一条结算。**
9 条 TRUE_PROSPECTIVE 观测（signal_date 2026-12-29，target_execution_date 2026-12-30）生命周期状态全部为 `WAITING_FOR_EXIT`，`realized_return = null`，`evaluation_status = WAITING_FOR_EXIT`，`insufficient_reason` 明确为 "exit execution time 2026-12-31T01:30:00Z is in the future"。也就是说这批信号在 as_of 2026-12-30 时点**连第一天收益都尚未实现**。
示例观测 id：`538618823a9f00ce`（csi500_index）、`4a38f522f92760f4`（low_volatility_top30）、`fb394f67dcb0b831`（min_float_market_cap_top30）。

**(b) 已有评估记录的 9 条全部是回填、且被质量审计判定为无效。**
9 条 BACKFILLED 观测（示例 `af1146d3d4afc1a5`，signal_date 2026-12-28，`proof_grade = LEGACY_V1`，`persistence_confirmed_at = null`）虽标记 `EVALUATED`，但 `realized_return = null`，评估状态为 `INSUFFICIENT_DATA`。`get_forward_quality` 的 caveats 明确：*"Legacy BACKFILLED/INSUFFICIENT_DATA evaluation records are excluded from valid realised returns."* 因此这 9 条**不能**计入有效性证据；它们本质上处于 2016–2025 已加载历史的研究区间，属于**探索性（exploratory）而非真正的样本外**。

**(c) 单一信号日无法形成任何统计检验。**
9 条真前瞻记录覆盖 9 个策略（csi500_index、ivol_proxy_top30、low_amount_top30、low_volatility_top30、max_lottery_low_top30、min_float_market_cap_top30、random_top30_seed20260101、reversal20_negative_control、theoretical_ew_market），但都来自**同一天**（latest_day.n_strategies = 9，独立观测日 = 1，独立目标日 = 1）。这 9 条是**横截面平行度**，不是纵向时间序列样本，相互高度相关，无法用于估计 IC 的 HAC t 值、收益显著性、回撤分布或换手成本敏感性。

**此外**：所有真前瞻观测 `proof_grade = LEGACY_V2`、`persistence_confirmed_at = null`，confirmations 为空，说明**尚不具备"发布确认"级别的前瞻性证明等级**（Bare frozen_at is not prospective proof）。这是第二个独立的"证据等级不够"的问题，不只是"样本量不够"。

### 3. 那么还需要什么才算"够"

在补齐之前，不要把 `theoretical_ew_market`、`reversal20_negative_control`、`random_top30_seed20260101` 等对照组的对比解读为策略结论——它们在 1 个观测日内没有信息量。

要回答"长期是否有效"，至少需要：
1. **时间维度**：多个独立目标日（不是同一天的 9 个策略），覆盖足够长的连续样本以估计收益均值/IC 及其标准误、并覆盖至少一轮完整的市场状态切换；
2. **结算完成**：观测退出执行时间到期后 `realized_return` 落库、`lifecycle_status` 从 `WAITING_FOR_EXIT` 转为 `EVALUATED`；
3. **证据等级**：前瞻观测具备 publication confirmation（当前 confirmations = []，全部 LEGACY_V1/V2）；
4. **成本与执行**：需基于已实现收益并计入手续费/滑点（当前有效已实现记录为 0，无从评估）；
5. **对照组显著性**：低波等策略相对 random / reversal20 负对照、相对 `theoretical_ew_market` 市场的超额需在足够多用上显著。

### 4. 建议的下一步（不涉及任何执行）

- **不要**在此阶段对策略下支持/否证结论，也不要发起面向"验证长期有效"的新回测——历史区间的探索性回测不能替代前向样本。
- 等信号日 2026-12-31 的目标执行日结算后，重新查询 `get_forward_observations` / `get_forward_quality`，观察 `WAITING_FOR_EXIT` → `EVALUATED` 的转化是否按期发生（当前每日观测 `n_evaluations = 0`、`schedule = DAILY_INDEPENDENT_OF_REBALANCE`）。
- 若需继续，建议先确认前向采集链路（`get_system_health` forward 分区）与评估作业是否按日正常推进，而不是扩样本做回测。

**一句话总结**：现有前向样本 = 9 条未结算真前瞻观测 + 9 条被排除的无效回填记录，独立观测日仅 1 天，有效已实现收益 0 条，发布确认为空 —— 这是"样本尚未开始积累"的状态，而非"样本不足但略有方向"的状态，因此**完全不足以判断策略是否长期有效**。

---
