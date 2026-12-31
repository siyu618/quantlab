# Phase 8.3.1 — Real Web AI Assistant Acceptance (8 Questions)

- generated_at (UTC): 2026-12-31T06:17:35.091222Z
- runtime: `claude_code` (real local CLI via restricted tool gateway)
- data mode: FORWARD_PAPER (local production data read-only; temporary isolated assistant runtime; no production DB writes)
- all tool records and answers sanitized (paths/secrets scrubbed)

## q1_first_day_loss

**Question:** 2026年12月30日为什么亏了38234.21元？

- status: `READY` · elapsed: 24.04s · tool calls: 4

- timings: first_event_ms=138, first_visible_token_ms=16633, first_tool_ms=2558, end_to_end_ms=23739, rounds=3

**Tool calls:**

- `get_account_daily_pnl` (tc_aa30a740e0a547, OK, 14ms): 2026-12-30 账户日盈亏合计 -38,234.21 元（nav_history 核对 -38,234.21 元，差 0.00 元）。
- `get_account_attribution` (tc_2c1e0f31df1a4e, OK, 1832ms): 账户 P002 2026-12-30 归因：日盈亏 -16159.46，残差 -3.637978807091713e-12，核对通过=True。
- `get_account_attribution` (tc_e0238276ffab4f, OK, 1856ms): 账户 P001 2026-12-30 归因：日盈亏 -10558.23，残差 1.8189894035458565e-12，核对通过=True。
- `get_account_attribution` (tc_51a4d44470a946, OK, 1846ms): 账户 P007 2026-12-30 归因：日盈亏 -14073.1，残差 -7.275957614183426e-12，核对通过=True。

**Answer:**

## 2026-12-30 亏损 38,234.21 元归因

### 1. 事实核对
`get_account_daily_pnl`（tool_call_id `tc_aa30a740e0a547`，data_mode=FORWARD_PAPER，data_version=`dv_5d0a2d11d41b`，as_of=`2026-12-30`）显示：当日 7 个模拟盘账户（P001–P007）的盈亏合计 **-38,234.21 元**；`accounts` 表与 `nav_history` 的核对结果完全一致（差值 0.00 元，`matches: true`）。B001/B002 当日盈亏为 0.00。

| 账户 | 策略 | 当日盈亏(元) | 总权益(元) | NAV |
|---|---|---:|---:|---:|
| P002 | min_float_market_cap_top30 | **-16,159.46** | 983,840.54 | 0.983841 |
| P007 | random_top30_seed20260101 | **-14,073.10** | 985,926.90 | 0.985927 |
| P001 | low_amount_top30 | **-10,558.23** | 989,441.77 | 0.989442 |
| P006 | reversal20_negative_control | -4,420.29 | 995,579.71 | 0.995580 |
| P004 | ivol_proxy_top30 | -4,215.90 | 995,784.10 | 0.995784 |
| P003 | low_volatility_top30 | +5,611.18 | 1,005,611.18 | 1.005611 |
| P005 | max_lottery_low_top30 | +5,581.59 | 1,005,581.59 | 1.005582 |

亏损几乎全部来自 **P002、P007、P001 三个账户（合计 -40,790.79 元）**；P003（低波）与 P005 当日为正收益，部分抵消了亏损。

### 2. 结构与机制：这是“建仓首日、依赖盘中价格变动”的亏损
三个亏损最大账户的归因记录（`get_account_attribution`，`tc_2c1e0f31df1a4e` / `tc_e0238276ffab4f` / `tc_51a4d44470a946`）均为 `status = FIRST_DAY_OPEN_BUILD`、`first_day_open_build = true`，且 `gross_exposure_prev = 0`、`cash_weight_prev = 1`、`overnight_pnl_cny = 0`。也就是说，**当日开盘一次性建仓，前一日没有隔夜持仓**，全部盈亏都来自开盘至收盘的盘中价格变动与建仓成本：

$$PnL = \text{intraday\_market\_pnl} + \text{slippage} + \text{commission} + \text{transfer\_fee}\ (+\ \text{stamp\_duty/其他}=0)$$

| 账户 | 盘中市值盈亏 | 滑点 | 佣金+过户费 | 合计 | 残差 |
|---|---:|---:|---:|---:|---:|
| P001 | -9,756.47 | -494.91 | -306.85 | **-10,558.23** | 1.8e-12 |
| P002 | -15,376.74 | -483.29 | -299.43 | **-16,159.46** | -3.6e-12 |
| P007 | -13,276.12 | -492.18 | -304.80 | **-14,073.10** | -7.3e-12 |

- 三个账户的归因核对均通过（`matches_actual_daily_pnl = true`，残差量级 1e-12，属浮点噪声）。
- 交易成本为次要因素：P001 总执行成本为 801.76 元（占权益 0.08%），P002 为 782.72 元，P007 为 796.98 元；**真正的亏损来源是选股在盘中价格上的负向表现**。
- 对照基准：CSI500（000905）当日 open-to-close 为 **+0.4216%**，同期绝对收益为 P001 -1.0558%、P002 -1.6159%、P007 -1.4073%。归因把这两者拆成市场收益贡献（约 +4,005～+4,129 元）与选股贡献（-19,381.74 / -13,885.36 / -17,362.88 元）；它们只是解释性视角，**不计入日盈亏加总**（`not_added_to_daily_pnl = true`）。换言之，当天并非大盘下跌拖累所致，而是组合跑输基准所致。
- 个股层面（`top_detractors`）显示个股拖累较分散：P002 中，美硕科技 301295 的拖累最大，为 -2,835.17 元；其余较明显的是 *ST晶华 688130 为 -1,773.04 元、康力源 301287 为 -1,500.65 元。P001 中，ST金鸿顺 603922 的拖累为 -1,994.65 元、ST信通 600289 为 -1,731.39 元；P007 中，*ST三房 600370 的拖累为 -3,660.71 元、文科股份 002775 为 -1,853.15 元。并且三个账户均为当日新建小市值、低价或含 ST 标的的仓位，开盘即买入，当日即回落。

### 3. 结论
2026-12-30 的 -38,234.21 元并非来自隔夜跳空，也没有费用异常，而是**当日开盘建仓后，组合中的中小市值、ST 类标的在盘中普遍回落，跑输 CSI500（+0.42%）**。其中，P002 的“最小流通市值 top30”亏损最大，为 -16,159.46 元；P007 随机对照的亏损为 -14,073.10 元，P001 低价股的亏损为 -10,558.23 元。P007 一类随机组合同步大幅回撤，说明当日属于**小市值风格的整体负向 beta**，并非单一因子或单只个股的偶发事件。同日，低波（P003）与 MAX 低值（P005）反而小幅盈利，风格分化明显。

### 4. 证据与口径声明
- 工具：`get_account_daily_pnl`（tc_aa30a740e0a547）、`get_account_attribution`（tc_2c1e0f31df1a4e / P002、tc_e0238276ffab4f / P001、tc_51a4d44470a946 / P007）。
- `data_mode = FORWARD_PAPER`（前瞻模拟盘，非实盘资金），`data_version = dv_5d0a2d11d41b`，`as_of = 2026-12-30`，数据源 paper.sqlite（只读），路由 `/paper`、`/paper/accounts/P00x`。
- 归因 schema `quantlab.paper_attribution.v2`，`origin = DERIVED_V2_READ_ONLY`。
- **尚未取到**：P004、P006、P003、P005 的逐账户归因明细；这些账户当日盈亏已从日盈亏工具取到，但缺少成分拆解，因此无法用“—”以外的数字替代。
- 口径提示：行业归因使用**当前**行业分类（非 PIT）；基准区间为 open-to-close，因“index 000905 previous close missing for 2026-12-29”（`benchmark_reason`），标准日收益率为 null；基准相对分解为解释性视图，不可与日盈亏相加。

---

## q2_beat_csi500

**Question:** 哪些策略跑赢了中证500？

- status: `READY` · elapsed: 40.86s · tool calls: 7

- timings: first_event_ms=191, first_visible_token_ms=24923, first_tool_ms=4485, end_to_end_ms=40628, rounds=5

**Tool calls:**

- `get_system_health` (tc_d30640c4dcba46, OK, 161ms): 系统健康总体状态：HEALTHY；运行态 {'pipeline_run_id': 'day_forward_paper_20261230', 'trading_date': '2026-12-30', 'started_at': '2026-12-29T14:27:12.944901Z', 'completed_at': '2026-12-30T23:54:59.547964Z', 'duration': 120466.603, 'status': 'COMPLETED_WITH_WARNINGS', 'step_status': {'1': 'COMPLETED', '2': 'NEEDS_UPDATE', '3': 'COMPLETED_WITH_WARNINGS', '4': 'COMPLETED_WITH_WARNINGS', '5': 'COMPLETED', '6': 'COMPLETED', '7': 'COMPLETED', '8': 'COMPLETED', '9': 'COMPLETED', '10': 'COMPLETED', '11': 'COMPLETED',
- `get_forward_summary` (tc_64ce2860953743, OK, 94ms): 前向台账：预测 None，真实前瞻 None，回填 None，有效已实现收益 None，待评估 None。 每日因子观测：最新信号日 2026-12-30，观测 9。
- `search_memory` (tc_84f3d41284c343, OK, 57ms): 记忆检索返回 0 条（共 0）。
- `compare_accounts` (tc_1f233c48b60f4e, OK, 3768ms): 账户对比：B001(theoretical_ew_market) 累计 0.00；B002(csi500_index) 累计 0.00；中证500 2026-12-30 匹配区间(open_to_close) 0.4216% / 标准前收到收 -0.0732%
- `get_account_performance` (tc_ac26f87726b841, OK, 3913ms): 账户 B001 区间 60d 表现：详细指标见数据。
- `compare_accounts` (tc_7d39e1f6d3b44b, OK, 35ms): 账户对比：P005(max_lottery_low_top30) 累计 5,581.59；P006(reversal20_negative_control) 累计 -4,420.29；P007(random_top30_seed20260101) 累计 -14,073.10；中证500 2026-12-30 匹配区间(open_to_close) 0.4216% / 标准前收到收 -0.0732%；跑赢中证500（算术超额>0）：P005；跑输：P006, P007。
- `compare_accounts` (tc_2db102b1c46841, OK, 201ms): 账户对比：P006(reversal20_negative_control) 累计 -4,420.29；P007(random_top30_seed20260101) 累计 -14,073.10；中证500 2026-12-30 匹配区间(open_to_close) 0.4216% / 标准前收到收 -0.0732%；跑赢中证500（算术超额>0）：无；跑输：P006, P007。

**Answer:**

# 哪些策略跑赢了中证500？(2026-12-30)

**结论：在 2026-12-30 这一个交易日，7 个纸面策略账户中只有 2 个跑赢中证500 —— `low_volatility_top30`(P003) 和 `max_lottery_low_top30`(P005)，且超额幅度都很小（约 +0.13~0.14 个百分点）。**

⚠️ **重要前提**：全部 7 个账户的 `inception_date` 均为 **2026-12-30**，`is_first_day = true`，即当前只有 **1 个交易日**的净值序列（`get_account_performance(B001)` 返回 `n_points = 1`）。前向台账也显示有效已实现收益为 **0**（`valid_realized_returns: 0`，全部 9 条观测状态为 `WAITING_FOR_EXIT`）。因此下表是**单日快照**，不构成对策略有效性的统计判断，年化 Sharpe / 显著性指标尚不可用。

## 基准口径（关键）

| 项目 | 数值 |
|---|---|
| 中证500 匹配区间 (open→close) — 用于本次超额计算 | **+0.4216%** |
| 中证500 标准 前收到收 (close→close) | **-0.0732%** |
| 中证500 指数点位 (000905) | open 6284.892 / close 6311.386 / prev_close 6316.007 |
| 中证300 / 中证2000 (open→close) | +1.2421% / -1.9952% |
| B001 等权市场理论基准 (open→close) | -1.3283% |

账户均为当日建仓，故系统采用 **open→close** 作为首个持仓区间的匹配基准（`RESTATED_DERIVED_BENCHMARK_VIEW`，不再使用库内 nav=1 的占位 benchmark 行）。

## 各策略单日表现（vs 中证500 匹配区间）

| 账户 | 策略 | 当日收益 | 算术超额 | 几何相对 | 当日 PnL (CNY) | 期末权益 (CNY) | 是否跑赢 |
|---|---|---|---|---|---|---|---|
| P003 | low_volatility_top30 | +0.5611% | **+0.1395%** | +0.1390% | +5,611.18 | 1,005,611.18 | ✅ |
| P005 | max_lottery_low_top30 | +0.5582% | **+0.1366%** | +0.1361% | +5,581.59 | 1,005,581.59 | ✅ |
| P004 | ivol_proxy_top30 | -0.4216% | -0.8432% | -0.8396% | -4,215.90 | 995,784.10 | ❌ |
| P006 | reversal20_negative_control | -0.4420% | -0.8636% | -0.8599% | -4,420.29 | 995,579.71 | ❌ |
| P001 | low_amount_top30 | -1.0558% | -1.4774% | -1.4711% | -10,558.23 | 989,441.77 | ❌ |
| P007 | random_top30_seed20260101 | −1.4073%¹ | —² | —² | -14,073.10 | —¹ | ❌ |
| P002 | min_float_market_cap_top30 | -1.6159% | -2.0375% | -2.0289% | -16,159.46 | 983,840.54 | ❌ |

¹ P007 明细字段在 `compare_accounts` 返回中被截断，仅有摘要累计 PnL `-14,073.10`（初始 100 万），日收益为按此推算的约数，请以 `/paper` 页面为准。
² P007 的算术/几何超额未在已返回数据中出现，记为“—”；由上可知其显著跑输同口径基准。

**口径稳健性**：若改用标准前收到收（-0.0732%）作为基准，跑赢的仍是 P003 与 P005，其余 5 个仍然跑输——"跑赢名单"不变，但超额幅度明显不同。这提醒我们首日区间对齐方式对结论量级影响很大。

## 组合层面与成本

- 7 个纸面账户合计：初始资金 7,000,000.00，期末权益 **6,961,765.79**，当日 PnL **-38,234.21**，整体绝对收益 **-0.5462%**，算术超额 **-0.9678%**（几何 -0.9637%）——**组合整体跑输中证500**。
- 交易成本（当日，7 个纸面账户 210 笔全部为买入）：成交额 6,841,860.56 CNY，佣金 2,052.62、过户费 68.35、滑点成本 3,428.36、印花税 0，总成本 **2,120.97 CNY**（单账户约 293–307 CNY）。买侧成本对首日收益的拖累约为每账户 3 个基点。
- B001（等权市场理论基准账户）权益 1,000,000.00，当日收益 0.00%，其匹配基准 EW_MARKET 为 -1.3283%。

## 证据与数据可靠性

- 调用：`compare_accounts`（`tc_1f233c48b60f4e`, `tc_7d39e1f6d3b44b`, `tc_2db102b1c46841`）、`get_account_performance(B001, 60d)`（`tc_ac26f87726b841`）、`get_forward_summary`（`tc_64ce2860953743`）、`get_system_health(account)`（`tc_d30640c4dcba46`）、`search_memory`（`tc_84f3d41284c343`，返回 0 条，无相关历史研究结论）。
- `data_mode = FORWARD_PAPER`，`data_version = dv_5d0a2d11d41b`，`as_of = 2026-12-30`（最新完整交易日；2026-12-31 尚未结算）。
- 前向台账（`get_forward_summary`）：`true_prospective = 9`、`backfilled = 9`、`valid_evaluations = 0`、`legacy_insufficient_data_evaluations = 9`、`independent_observation_days = 1`；`annualized_metrics_available = false`。
- 健康度：`overall_state = HEALTHY`，9 个账户对账无异常（`reconciliation_anomalies = 0`）；流水线 `day_forward_paper_20261230` 状态 `COMPLETED_WITH_WARNINGS`，受影响账户 B001；数据就绪 `overall_status = PARTIAL`（`corporate_actions` 缺 4 只除权股票复权因子：000688 / 000833 / 600909 / 603100），可能对当日复权净值有轻微影响。

## 建议

1 天 1 个观测不足以判断"跑赢"。要得到有意义的答案，需要等前向观测成熟（当前全部 `WAITING_FOR_EXIT`，样本量不足时系统拒绝输出年化 Sharpe）。如需，我可以基于 `low_volatility_top30` / `max_lottery_low_top30` 与 `ivol_proxy_top30` 生成一份受控回测计划（2016–2025 历史研究，明确标注为 EXPLORATORY 非样本外），供你审批后再执行。

---

## q3_excluding_costs

**Question:** 如果不计交易成本，当天收益是多少？

- status: `READY` · elapsed: 11.69s · tool calls: 2

- timings: first_event_ms=188, first_visible_token_ms=2295, first_tool_ms=3507, end_to_end_ms=11555, rounds=2

**Tool calls:**

- `get_account_summary` (tc_1541b524bdaa42, OK, 1379ms): 7 个 PAPER 账户在 2026-12-30 合计日盈亏 -38,234.21 元（权益 6,961,765.79 / 初始 7,000,000.00）。 费用合计：佣金 2,052.62、过户费 68.35、印花税 0.00、滑点 3,428.36。 订单状态：{'FILLED': 210}。 基准（open_to_close，READY）：中证500 0.4216%，等权市场 -1.3283%，7账户绝对 -0.5462%，算术超额 -0.9678%，几何相对 -0.9637%。 独立账务核验：PASS（errors=0, warnings=9）。
- `get_account_daily_pnl` (tc_3967227838bf4a, OK, 21ms): 2026-12-30 账户日盈亏合计 -38,234.21 元（nav_history 核对 -38,234.21 元，差 0.00 元）。

**Answer:**

## 2026-12-30（最新完整交易日）不含交易成本的当日收益

口径说明：这 7 个 PAPER 账户在 2026-12-30 全部为**建仓首日**（`inception_date=2026-12-30`，210 笔买入成交、0 笔卖出），因此当日收益为“开盘买入 → 收盘”的 open-to-close 口径。

| 口径 | 当日盈亏（元） | 相对 7,000,000 初始资金收益率 |
|---|---|---|
| 实际（含全部成本） | **-38,234.21** | -0.5462% |
| 不计显式费用（佣金 2,052.62 + 过户费 68.35 + 印花税 0.00，滑点仍隐含在成交价中） | **-36,113.24** | -0.5159% |
| **不计全部交易成本（假设按原始开盘价零成本成交，加回滑点 3,428.36）** | **-32,684.88** | **-0.4669%** |

- 合计执行成本 **5,549.33 元** = 显式费用 2,120.97 + 滑点 3,428.36（impact 成本 0）。
- 口径差异提示：滑点已一次性体现在有效成交价中，不作为现金另行扣减，因此“加回滑点”属于反事实假设（按原始开盘价成交），两种口径都已披露，以避免重复计算。
- 即便剔除全部成本，7 个策略组合当日仍为**亏损**，超额表现并列参考如下：绝对收益 -0.5462%，匹配基准（中证500 open-to-close）+0.4216%，等权市场 -1.3283%，算术超额 -0.9678%，几何相对 -0.9637%（基准状态 READY）。

分账户日盈亏（含成本，供参考）：

| 账户 | 策略 | 当日盈亏（元） | 当日收益率 |
|---|---|---|---|
| P001 | low_amount_top30 | -10,558.23 | -1.0558% |
| P002 | min_float_market_cap_top30 | -16,159.46 | -1.6159% |
| P003 | low_volatility_top30 | +5,611.18 | +0.5611% |
| P004 | ivol_proxy_top30 | -4,215.90 | -0.4216% |
| P005 | max_lottery_low_top30 | +5,581.59 | +0.5582% |
| P006 | reversal20_negative_control | -4,420.29 | -0.4420% |
| P007 | random_top30_seed20260101 | -14,073.10 | -1.4073% |

**重要限制**：本日成交为 `THEORETICAL_OPEN` 理论模拟（基准开盘价加不利滑点），100% 成交并不意味着真实市场可成交；成交审计显示 210 笔中 23 笔有效成交价高于当日最高价（其中 22 笔因 open=high，另有 1 笔 301322 情况），因此“不计成本”的反事实结果仅用于成本归因，不代表可实现业绩。

证据来源：`get_account_summary`（tool_call_id `tc_1541b524bdaa42`，字段 `no_cost_analysis` / `fee_summary` / `benchmark`）、`get_account_daily_pnl`（tool_call_id `tc_3967227838bf4a`，nav_history 与 accounts 对账差额 0.00 元）；data_mode=FORWARD_PAPER，data_version=dv_5d0a2d11d41b，as_of=2026-12-30，route=/paper。

---

## q4_top_loss_stocks

**Question:** 哪些股票贡献了最多亏损？

- status: `READY` · elapsed: 43.81s · tool calls: 11

- timings: first_event_ms=222, first_visible_token_ms=2564, first_tool_ms=3139, end_to_end_ms=43645, rounds=6

**Tool calls:**

- `get_account_summary` (tc_49114877473649, OK, 120ms): 7 个 PAPER 账户在 2026-12-30 合计日盈亏 -38,234.21 元（权益 6,961,765.79 / 初始 7,000,000.00）。 费用合计：佣金 2,052.62、过户费 68.35、印花税 0.00、滑点 3,428.36。 订单状态：{'FILLED': 210}。 基准（open_to_close，READY）：中证500 0.4216%，等权市场 -1.3283%，7账户绝对 -0.5462%，算术超额 -0.9678%，几何相对 -0.9637%。 独立账务核验：PASS（errors=0, warnings=9）。
- `get_account_positions` (tc_631c3dbc79cf47, OK, 24ms): 账户 P001 返回 30 条持仓（显示上限 40，共 30 条），市值合计 979,452.53。
- `get_account_positions` (tc_5049f53cdc1a44, OK, 18ms): 账户 P002 返回 30 条持仓（显示上限 40，共 30 条），市值合计 950,064.16。
- `get_account_positions` (tc_3ae597dc3a8e4d, OK, 21ms): 账户 P003 返回 30 条持仓（显示上限 40，共 30 条），市值合计 990,745.00。
- `get_account_attribution` (tc_99b55185661844, OK, 2469ms): 账户 P001 2026-12-30 归因：日盈亏 -10558.23，残差 1.8189894035458565e-12，核对通过=True。
- `get_account_attribution` (tc_4b189da5dd2d4f, OK, 2481ms): 账户 P002 2026-12-30 归因：日盈亏 -16159.46，残差 -3.637978807091713e-12，核对通过=True。
- `get_account_attribution` (tc_9f3a076484d745, OK, 1832ms): 账户 P003 2026-12-30 归因：日盈亏 5611.18，残差 -5.4569682106375694e-12，核对通过=True。
- `get_account_attribution` (tc_d910568bc37d47, OK, 3088ms): 账户 P004 2026-12-30 归因：日盈亏 -4215.9，残差 -3.637978807091713e-12，核对通过=True。
- `get_account_attribution` (tc_c1d0616bb1bd40, OK, 3089ms): 账户 P005 2026-12-30 归因：日盈亏 5581.59，残差 -4.547473508864641e-12，核对通过=True。
- `get_account_attribution` (tc_0fe0050c409340, OK, 3089ms): 账户 P006 2026-12-30 归因：日盈亏 -4420.29，残差 1.3642420526593924e-11，核对通过=True。
- `get_account_attribution` (tc_72ea73d4015f49, OK, 718ms): 账户 P007 2026-12-30 归因：日盈亏 -14073.1，残差 -7.275957614183426e-12，核对通过=True。

**Answer:**

# 2026-12-30 亏损贡献最大的个股

**数据来源**：`get_account_summary`（tc_49114877473649）+ `get_account_attribution` × 7 个账户（P001–P007，tool_call_id 见下表）
**data_mode** = `FORWARD_PAPER`｜**data_version** = `dv_5d0a2d11d41b`｜**as_of** = `2026-12-30`

## 一、背景：当日为首日开盘建仓（FIRST_DAY_OPEN_BUILD）

7 个 PAPER 账户当日合计盈亏 **-38,234.21 元**（权益 6,961,765.79 / 初始 7,000,000.00），全部持仓 `entry_date=2026-12-30`、`holding_days=0`，因此归因中 **overnight_pnl = 0**，亏损 = 当日开盘至收盘的日内价格损失 + 执行成本，不是隔夜或连续持仓亏损。

| 账户 | 策略 | 当日盈亏(元) | 个股选择贡献(元) | 费用+滑点(元) |
|---|---|---:|---:|---:|
| P002 | min_float_market_cap_top30 | -16,159.46 | -19,381.74 | -782.72 |
| P007 | — | -14,073.10 | -17,362.88 | -796.98 |
| P001 | low_amount_top30 | -10,558.23 | -13,885.36 | -801.76 |
| P006 | — | -4,420.29 | -7,617.48 | -773.47 |
| P004 | — | -4,215.90 | -7,574.39 | -803.67 |
| P003 | — | +5,611.18 | +2,231.51 | -796.82 |
| P005 | — | +5,581.59 | +2,215.79 | -793.91 |
| **合计** | | **-38,234.21** | | **-5,549.33**(含滑点) |

（7 个账户逐个归因核对均为 `matches_actual_daily_pnl = true`，残差均为 1e-12 量级）

## 二、单只股票亏损排行榜（跨账户，按总贡献额排序）

| 排名 | 代码 | 名称 | 账户 | 总贡献(元) | 归属行业 |
|---:|---|---|---|---:|---|
| 1 | 600370 | *ST三房 | P007 | **-3,660.71** | 化学原料和化学制品 |
| 2 | 603398 | ST沐邦 | P006 | **-2,836.52** | 电气机械和器材 |
| 3 | 301295 | 美硕科技 | P002 | **-2,835.17** | 电气机械和器材 |
| 4 | 300949 | 奥雅股份 | P006 | -2,555.63 | 专业技术服务 |
| 5 | 600715 | 文投控股 | P006 | -2,510.83 | 广播、电视、电影 |
| 6 | 301259 | 艾布鲁 | P006 | -2,315.01 | 生态保护和环境治理 |
| 7 | 002242 | 九阳股份 | P006 | -2,184.68 | 电气机械和器材 |
| 8 | 603922 | ST金鸿顺 | P001 | -1,994.65 | 汽车制造 |
| 9 | 002775 | 文科股份 | P007 | -1,853.15 | 土木工程建筑 |
| 10 | 688130 | *ST晶华 | P002 | -1,773.04 | 软件和信息技术服务 |
| 11 | 600289 | ST信通 | P001 | -1,731.39 | 软件和信息技术服务 |
| 12 | 301287 | 康力源 | P002 | -1,500.65 | 文教工美体育娱乐用品 |
| 13 | 301539 | 宏鑫科技 | P007 | -1,498.82 | 汽车制造 |
| 14 | 688613 | 奥精医疗 | P002 | -1,481.57 | 专用设备制造 |
| 15 | 600965 | *ST福成 | P001 | -1,475.83 | 农副食品加工 |
| 16 | 300507 | 苏奥传感 | P007 | -1,454.63 | 汽车制造 |
| 17 | 600080 | ST金花 | P001 | -1,365.70 | 医药制造 |
| 18 | 301418 | 协昌科技 | P002 | -1,365.53 | 电气机械和器材 |
| 19 | 600802 | 福建水泥 | P007 | -1,322.35 | 非金属矿物制品 |
| 20 | 600107 | *ST尔雅 | P001 | -1,259.09 | 纺织服装服饰 |

## 三、关键观察

1. **亏损高度集中在 5 个账户的少数持股**。P006 单账户前 5 只拖累股合计约 **-12,402.67 元**，占该账户当日亏损(-4,420.29)的 2.8 倍——即这 5 只的亏损被同账户其他持仓（如 *ST航图 +8,306.71、*ST国中 +6,933.84、天普股份 +5,987.89）大幅对冲。
2. **ST/风险警示股是亏损重灾区**。前 20 名中 *ST/ST 标的有 600370、603398、603922、688130、600289、600965、600080、600107 等 8 只；P001 的拖累股几乎全为 ST 系（ST金鸿顺、ST信通、*ST福成、ST金花、*ST尔雅）。
3. **行业层面**主因集中在电气机械（ST沐邦、美硕科技、协昌科技、九阳股份）、汽车制造（ST金鸿顺、宏鑫科技、苏奥传感）与软件/传媒。
4. **亏损并非主要来自交易成本**：全部执行成本（佣金 2,052.62 + 过户费 68.35 + 滑点 3,428.36 = 5,549.33 元）仅占当日亏损的约 14.5%，主体是日内价格损失（P001 日内市值损益 -9,756.47，P007 -13,276.12，P002 -15,376.74）。
5. **两个账户反而是盈利的**（P003、P005 分别 +5,611.18、+5,581.59），其拖累股幅度很小（P003 最大拖累东方财富仅 -188.00），说明亏损并非全市场普遍性 beta 下跌——基准中证500 当日 open_to_close 为 +0.42%，等权市场 -1.33%，7 账户绝对收益 -0.55%。

## 四、数据局限（必须说明）

- `get_account_attribution` 的 `per_symbol` 与 `top_detractors` 列表被**截断为每次最多 10 条 / 前 5 只**（`_lists_truncated_to: 10`），每个账户 30 只持仓中的其余 20 只个股贡献**未能取到**。因此上表是"各账户已披露的前 5 大拖累股的跨账户合并排序"，**不是**全量 210 个持仓的完整排名，也无法给出同一只股票跨账户合并后的总额（除个别重叠却未同现的标的无法确认）。
- 上述"总贡献"为**单账户内**的 `total_contribution_cny`（含 price_pnl + fees + slippage），未跨账户加总同一 symbol。
- 行业聚合使用**当前行业分类（非 PIT）**，工具已声明该 caveat。
- 所有成交为 `THEORETICAL_OPEN` 模拟（参考开盘价 + 不利滑点），100% 成交不代表真实市场可成交；执行审计提示 23 笔成交价高于当日最高价（V2 模型下为 open=high 情形的有效价）。
- 当日为首日建仓，`overnight_pnl=0`，因此该排名反映的是**单日开盘至收盘**的选股结果，样本仅 n=1 天，不具备统计显著性，不能据此判断策略选股能力。

---

## q5_23_above_high

**Question:** 为什么有23笔成交价格超过当日最高价？

- status: `READY` · elapsed: 18.82s · tool calls: 3

- timings: first_event_ms=161, first_visible_token_ms=12257, first_tool_ms=4735, end_to_end_ms=18691, rounds=2

**Tool calls:**

- `get_execution_parity` (tc_f8ebbfeaf0ce47, OK, 2ms): 执行一致性整体：PARTIAL（all_passed=False）；注意为 PARTIAL，legacy 引擎并非全量一致。
- `get_account_summary` (tc_b27f9050e21449, OK, 2379ms): 7 个 PAPER 账户在 2026-12-30 合计日盈亏 -38,234.21 元（权益 6,961,765.79 / 初始 7,000,000.00）。 费用合计：佣金 2,052.62、过户费 68.35、印花税 0.00、滑点 3,428.36。 订单状态：{'FILLED': 210}。 基准（open_to_close，READY）：中证500 0.4216%，等权市场 -1.3283%，7账户绝对 -0.5462%，算术超额 -0.9678%，几何相对 -0.9637%。 独立账务核验：PASS（errors=0, warnings=9）。
- `get_order_details` (tc_0b5b5bf6033747, OK, 134ms): 返回 50 条订单（共 210），状态分布 {'FILLED': 50}。 执行审计：成交 210 笔，费用不匹配 0，手数违规 0，高于当日最高价 23。

**Answer:**

## 结论

这 23 笔不是"数据错误/脏数据"导致的越过最高价，而是**执行模型 v2 的副作用**：成交价是"参考开盘价 + 不利滑点"的**有效成交价（effective price）**，而当日最高价只是**事后审计参照**，从不用于截断成交价。当某只标的当日 **开盘价 = 当日最高价（open = high）** 时，在开盘价上加滑点必然把有效成交价推到最高价之上。

## 证据

**1. 审计计数（210 笔成交中 23 笔）**

| 检查项 | 值 |
|---|---|
| 订单数 / 状态 | 210 / 全部 FILLED |
| 买单 / 卖单 | 210 / 0 |
| 抽查 K 线数 bars_checked | 210 |
| fills_above_day_high | **23** |
| fills_below_day_low | 0 |
| 手数违规 | 0 |
| 费用不匹配 | 0 |
| 最高价之上的超出幅度（样本） | 约 5 bps |

来源：`get_account_summary` (tc_b27f9050e21449)、`get_order_details` (tc_0b5b5bf6033747)，data_mode=FORWARD_PAPER，data_version=dv_5d0a2d11d41b，as_of=2026-12-30。

**2. 归因说明（最关键）**

`execution_model_v2.note` 原文：

> "V2 reference/execution price = raw open; effective price includes adverse slippage/impact once; **the 23 fills above day high are effective prices when open=high (22/23) plus one 301322 case**; execution_price above high = 0 in V2 replay."

即：
- **22 / 23 笔**：当日 open = high，有效成交价 = open × (1 + 滑点) → 超过 high；
- **1 / 23 笔**：标的中残差案例（模型说明指出为 301322），未被该二分类规则覆盖；
- `high_low_usage: "post_trade_audit_only"` —— 最高/最低价仅用于成交后的合理性审计，**不参与撮合、不设价格上限封顶**。

**3. 五个抽样样本（均落在 5 bps 上浮附近）**

| order_id | 标的 | 成交价 | 当日 high | bps_above_high |
|---|---|---|---|---|
| ord_0b2e1aeb987ea0fe | 600965 | 1.6008 | 1.6000 | 5.00 |
| ord_2221f684dba98109 | 688184 | 8.6043 | 8.6000 | 5.00 |
| ord_64b92e291b791528 | 600107 | 3.8019 | 3.8000 | 5.00 |
| ord_68dd8ab98460bcbf | 600289 | 4.7024 | 4.7000 | 5.11 |
| ord_28171b89fb8c0b09 | 301519 | 8.8444 | 8.8400 | 4.98 |

这正是"open=high + 约 5bps 滑点"的数学结果，属量级一致的滑点常数，不是价格错乱。

**4. 订单级细节一致**

订单表显示 broker_model=`THEORETICAL_OPEN`、order_type=`MARKET_OPEN`、target_execution_time=2026-12-30T01:30:00Z（开盘集合竞价时点），fill_price = reference_price 加/减滑点后的有效价。例：ord_fc7d4e3d255ebd67（P007，688237）reference 54.42 → fill 55.0275（+112.6 bps）；ord_562a949345214159（P007，688152）reference 39.55 → fill 38.5993（−240.4 bps，有利方向）。整体 fill_vs_reference_bps 区间 −1150.00 / +571.38，均值 −80.92 bps。

**5. 模型固有告警（caveats）**

- 全部成交均为 THEORETICAL_OPEN 模拟（开盘参考价 + 不利滑点），100% 成交率**不代表真实市场可成交**；
- 未建模集合竞价成交量、排队、参与率、校准冲击成本；历史涨跌停价与开盘集合竞价量属于数据缺口；
- 涨跌停状态数据集**未覆盖 2026-12-30**，停牌/ST 三态限制适用（ST 沪市/北交所未知）；
- 执行一致性整体状态 **PARTIAL**（all_passed=False），legacy 引擎对比不构成完整 L1–L10 一致性：`get_execution_parity` (tc_f8ebbfeaf0ce47)。

## 定性判断与建议

- 这 23 笔**不构成风控事件**：它是"open=high 日 + 固定不利滑点"的机械产物，幅度量级（几 bps）远大于滑点模型本身的标称值，且 `execution_price`（原始开盘价）超过 high 的笔数为 **0**（V2 重放）。
- 但需牢记这是**审计视角**的绕过：因为 high/low 只做事后检查、不做撮合约束，所以任何"开盘价 + 滑点"越过 high/low 都会被记为异常。真实的"可成交但越过最高价"在实盘不可能。
- 若要消除噪声，建议方向（需你批准的研究/配置改动）：在审计中新增"是否 open=high 且仅滑点越界"的子类标签，把 22 笔机械类与 1 笔 301322 残差分开；并对 301322 单笔单独排查（其不在 open=high 规则内，值得定位其开盘价 vs 最高价的原始值）。
- 以上结论基于只读快照，未做任何回测或作业执行。

## 引用

- `get_account_summary` / `tc_b27f9050e21449` — execution_audit、fee_summary、execution_model_v2（data_mode=FORWARD_PAPER，data_version=dv_5d0a2d11d41b，as_of=2026-12-30，route=/paper）
- `get_order_details` / `tc_0b5b5bf6033747` — 210 订单审计与抽样样本（route=/paper?tab=orders）
- `get_execution_parity` / `tc_f8ebbfeaf0ce47` — 执行一致性 PARTIAL，legacy 非完整 L1–L10（route=/operations，source=docs/EXECUTION_PARITY.md）

---

## q6_accounting_anomaly

**Question:** 当前模拟账户是否存在账务异常？

- status: `READY` · elapsed: 22.53s · tool calls: 5

- timings: first_event_ms=155, first_visible_token_ms=6444, first_tool_ms=3405, end_to_end_ms=22063, rounds=3

**Tool calls:**

- `get_account_summary` (tc_64883004d1484c, OK, 254ms): 7 个 PAPER 账户在 2026-12-30 合计日盈亏 -38,234.21 元（权益 6,961,765.79 / 初始 7,000,000.00）。 费用合计：佣金 2,052.62、过户费 68.35、印花税 0.00、滑点 3,428.36。 订单状态：{'FILLED': 210}。 基准（open_to_close，READY）：中证500 0.4216%，等权市场 -1.3283%，7账户绝对 -0.5462%，算术超额 -0.9678%，几何相对 -0.9637%。 独立账务核验：PASS（errors=0, warnings=9）。
- `get_system_health` (tc_7c4338931ad945, OK, 186ms): 系统健康总体状态：HEALTHY；运行态 {'pipeline_run_id': 'day_forward_paper_20261230', 'trading_date': '2026-12-30', 'started_at': '2026-12-29T14:27:12.944901Z', 'completed_at': '2026-12-30T23:54:59.547964Z', 'duration': 120466.603, 'status': 'COMPLETED_WITH_WARNINGS', 'step_status': {'1': 'COMPLETED', '2': 'NEEDS_UPDATE', '3': 'COMPLETED_WITH_WARNINGS', '4': 'COMPLETED_WITH_WARNINGS', '5': 'COMPLETED', '6': 'COMPLETED', '7': 'COMPLETED', '8': 'COMPLETED', '9': 'COMPLETED', '10': 'COMPLETED', '11': 'COMPLETED',
- `get_rejected_orders` (tc_e5363b1c765348, OK, 106ms): 未发现被拒绝、递延或取消的订单。
- `get_account_daily_pnl` (tc_2b82f1b96dd143, OK, 14ms): 2026-12-30 账户日盈亏合计 -38,234.21 元（nav_history 核对 -38,234.21 元，差 0.00 元）。
- `get_account_risk` (tc_3a79c01f0d044a, OK, 4ms): 风险快照覆盖 9 个账户，风险告警 2 条。

**Answer:**

## 结论：未发现账务异常（账本自洽），但有若干“需关注/数据缺口”项

**评估日期 as_of = 2026-12-30（最新完整交易日），data_mode = FORWARD_PAPER，data_version = dv_5d0a2d11d41b**

---

### 1. 核心核验：全部通过

| 核验项 | 结果 | 证据 |
|---|---|---|
| 独立账务核验（account summary） | **PASS**（errors=0, warnings=9） | `get_account_summary` tc_64883004d1484c |
| 账户合计日盈亏 vs nav_history 核对 | **-38,234.21 元 vs -38,234.21 元，差异 0.00** | `get_account_daily_pnl` tc_2b82f1b96dd143 |
| 现金 + 市值 = 权益（P001 示例） | 9,989.24 + 979,452.53 = 989,441.77 ✅ | `get_account_summary` tc_64883004d1484c |
| 负现金账户 | 无（最小可用现金 8,438.31 元） | 同上 |
| 重复订单 / 重复成交（幂等键冲突） | 0 / 0 | 同上 |
| 未清算挂账（unsettled）、对账异常 | 0 / 0 | `get_system_health` tc_7c4338931ad945 |
| 被拒绝/递延/取消订单 | 0 笔 | `get_rejected_orders` tc_e5363b1c765348 |
| 冻结现金 / 未结现金 | 全部为 0 | `get_account_summary` tc_64883004d1484c |
| 账户健康状态 | HEALTHY（account / account_reconciliation 均 HEALTHY） | `get_system_health` tc_7c4338931ad945 |

**7 个 PAPER 账户首日（全部 inception_date = 2026-12-30）**：

| 账户 | 策略 | 日盈亏(元) | 权益(元) | NAV |
|---|---|---|---|---|
| P001 | low_amount_top30 | -10,558.23 | 989,441.77 | 0.989442 |
| P002 | min_float_market_cap_top30 | -16,159.46 | 983,840.54 | 0.983841 |
| P003 | low_volatility_top30 | +5,611.18 | 1,005,611.18 | 1.005611 |
| P004 | ivol_proxy_top30 | -4,215.90 | 995,784.10 | 0.995784 |
| P005 | max_lottery_low_top30 | +5,581.59 | 1,005,581.59 | 1.005582 |
| P006 | reversal20_negative_control | -4,420.29 | 995,579.71 | 0.995580 |
| P007 | random_top30_seed20260101 | -14,073.10 | 985,926.90 | 0.985927 |
| **合计** | — | **-38,234.21** | **6,961,765.79** |（初始 7,000,000.00）|

（来源：`get_account_daily_pnl` tc_2b82f1b96dd143；`get_account_summary` tc_64883004d1484c）

**交易与费用一致性**：订单状态 210 笔全部 FILLED，成交 210 笔全部为买入（首日建仓，卖出 0/印花税 0 属预期）；佣金 2,052.62、过户费 68.35、滑点 3,428.36；审计项 `lot_violations=0`、`fee_mismatch_count=0`、`stamp_duty_on_buy_count=0`；按账户费用汇总（P001~P007）与总费用加总一致。

---

### 2. 需要关注但不属于账务异常的项目

| 项目 | 事实 | 判断 |
|---|---|---|
| 风险告警 2 条 | 均为 **INFO 级** `cash_ratio_min`（cash_ratio=0 < 0.005），账户为基准账户 **B001 / B002**，`action_taken=recorded_alert_only_no_behaviour_change`，alert_id `33899b209cdea562`、`9b5220555df85931`；**7 个 PAPER 账户告警数均为 0** | 理论基准账户无现金是设计使然，不构成模拟仓账务异常 |
| legacy 口径下 23 笔“成交价高于当日最高价” | 执行模型 v2 说明：effective price = raw open + 单次逆向滑点，23 笔中 22 笔为 open=high 情形，另 1 笔（样本 `ord_0b2e1aeb987ea0fe`，600965，fill 1.6008 vs high 1.600，+5.0 bps），`execution_price above high = 0`（V2 重放） | 展示口径问题，已披露，非账务错账 |
| P001 `stored_benchmark_nav = 1.0` 为占位值 | 首日 `is_first_day=true`，实际超额使用 `RESTATED_DERIVED_BENCHMARK_VIEW`（benchmark_interval=open_to_close，CSI500 open-to-close +0.4216%） | 已用重述视图替代，超额口径 READY |
| 管道状态 | `day_forward_paper_20261230` = **COMPLETED_WITH_WARNINGS**，step 2 `NEEDS_UPDATE`，affected_accounts=["B001"]，blocked_accounts=[]，last_failure=null | 影响非 PAPER 账户，未阻断记账 |
| 数据缺口 | `corporate_actions` = **PARTIAL**：除权日 2026-12-30 有 4 只分红股缺 adj_factor（000688、000833、600909、603100）；stock_bars 缺 4 只（含 000679），覆盖 5576/5584 | 影响复权因子/回测口径，**当日市值用原始价估值，未造成权益错账**；建议后续补数 |
| 样本量 | 全部账户仅 1 个交易日历史，`rolling_vol_20d_annualized = null`（INSUFFICIENT_HISTORY），最大回撤 0 | 统计指标尚不可评估，非异常 |

---

### 3. 残留不确定性（诚实声明）

- `get_account_summary` 摘要为“errors=0, **warnings=9**”，但返回体中未展开这 9 条 warning 的逐条明细（返回内容被截断），因此**未逐条核实 warning 内容**；从已获取的 execution_audit / rejected_orders / risk 明细看，warnings 更可能来自提示性检查而非错账。如需，可按账户展开核验。
- 全部成交均为 `THEORETICAL_OPEN` 模拟撮合（参考开盘价 + 逆向滑点），**100% 成交率不代表真实市场可成交性**；这是模拟账户的既定模型假设，不是账务错误。
- 本结论仅覆盖 2026-12-30（首个建仓日），尚无次日结算、T+1 卖出与换仓后的跨日对账样本。

**综合判定：当前模拟账户账本自洽、无账务异常；建议优先处理 `corporate_actions` 复权因子缺失与 step 2 `NEEDS_UPDATE` 的运行态告警。**

---

## q7_price_vs_costs

**Question:** 首日亏损有多少来自市场价格变化，有多少来自费用？

- status: `READY` · elapsed: 63.33s · tool calls: 9

- timings: first_event_ms=130, first_visible_token_ms=56469, first_tool_ms=10999, end_to_end_ms=62937, rounds=5

**Tool calls:**

- `get_account_daily_pnl` (tc_833f472e95284c, OK, 54ms): 2026-12-30 账户日盈亏合计 -38,234.21 元（nav_history 核对 -38,234.21 元，差 0.00 元）。
- `get_account_summary` (tc_f5eca2262c654d, OK, 1389ms): 7 个 PAPER 账户在 2026-12-30 合计日盈亏 -38,234.21 元（权益 6,961,765.79 / 初始 7,000,000.00）。 费用合计：佣金 2,052.62、过户费 68.35、印花税 0.00、滑点 3,428.36。 订单状态：{'FILLED': 210}。 基准（open_to_close，READY）：中证500 0.4216%，等权市场 -1.3283%，7账户绝对 -0.5462%，算术超额 -0.9678%，几何相对 -0.9637%。 独立账务核验：PASS（errors=0, warnings=9）。
- `get_account_attribution` (tc_138608b324184a, OK, 1293ms): 账户 P002 2026-12-30 归因：日盈亏 -16159.46，残差 -3.637978807091713e-12，核对通过=True。
- `get_account_attribution` (tc_aee05d906cfc44, OK, 1293ms): 账户 P003 2026-12-30 归因：日盈亏 5611.18，残差 -5.4569682106375694e-12，核对通过=True。
- `get_account_attribution` (tc_283c64efe08c40, OK, 2689ms): 账户 P001 2026-12-30 归因：日盈亏 -10558.23，残差 1.8189894035458565e-12，核对通过=True。
- `get_account_attribution` (tc_95ff72380b4d4d, OK, 2648ms): 账户 P004 2026-12-30 归因：日盈亏 -4215.9，残差 -3.637978807091713e-12，核对通过=True。
- `get_account_attribution` (tc_23fb49ea7dff4d, OK, 2688ms): 账户 P005 2026-12-30 归因：日盈亏 5581.59，残差 -4.547473508864641e-12，核对通过=True。
- `get_account_attribution` (tc_cc094f899d0b4a, OK, 1204ms): 账户 P006 2026-12-30 归因：日盈亏 -4420.29，残差 1.3642420526593924e-11，核对通过=True。
- `get_account_attribution` (tc_7b5242e626d640, OK, 1202ms): 账户 P007 2026-12-30 归因：日盈亏 -14073.1，残差 -7.275957614183426e-12，核对通过=True。

**Answer:**

## 结论速览：首日亏损拆解（FORWARD_PAPER，as_of=2026-12-30）

7 个 PAPER 账户（P001–P007）全部为**首日建仓日**（`FIRST_DAY_OPEN_BUILD`，inception=2026-12-30），当日合计：**−38,234.21 元**，权益 6,961,765.79 / 初始 7,000,000.00。按可加性归因口径（`actual_daily_pnl = overnight + intraday_market + slippage + impact + commission + stamp_duty + transfer_fee + …`，隔夜与市场冲击均为 0）：

| 亏损来源 | 金额（CNY） | 占当日亏损 | 说明 |
|---|---:|---:|---|
| 市场价格变化（盘中，毛口径） | **−32,684.88** | 85.5% | `intraday_market_pnl`，全部为当日开盘建仓后的价格波动 |
| 交易成本合计 | **−5,549.33** | 14.5% | 显性费用 + 滑点 |
| — 其中：显性费用 | −2,120.97 | 5.5% | 佣金 2,052.62 + 过户费 68.35 + 印花税 0.00（当日无卖出） |
| — 其中：滑点 | −3,428.36 | 9.0% | 嵌入成交价，单独列示、不重复扣减；市场冲击 0 |
| **合计（核对一致）** | **−38,234.21** | 100% | 与 nav_history / accounts 完全对账（diff = 0.00） |

> 占比为我基于工具返回金额计算的算术比例；金额本身均来自工具结果。

## 分账户明细（2026-12-30）

| 账户 | 策略 | 日盈亏 | 价格变化(毛) | 显性费用 | 滑点 | 成本合计 | 成本/权益 |
|---|---|---:|---:|---:|---:|---:|---:|
| P001 | low_amount_top30 | −10,558.23 | −9,756.47 | −306.85 | −494.91 | −801.76 | 0.080% |
| P002 | min_float_market_cap_top30 | −16,159.46 | −15,376.74 | −299.43 | −483.29 | −782.72 | 0.078% |
| P003 | low_volatility_top30 | +5,611.18 | +6,408.00 | −305.30 | −491.52 | −796.82 | 0.080% |
| P004 | ivol_proxy_top30 | −4,215.90 | −3,412.23 | −307.26 | −496.41 | −803.67 | 0.080% |
| P005 | max_lottery_low_top30 | +5,581.59 | +6,375.50 | −304.06 | −489.85 | −793.91 | 0.079% |
| P006 | reversal20_negative_control | −4,420.29 | −3,646.82 | −293.27 | −480.20 | −773.47 | 0.077% |
| P007 | random_top30_seed20260101 | −14,073.10 | −13,276.12 | −304.80 | −492.18 | −796.98 | 0.080% |
| **合计** | | **−38,234.21** | **−32,684.88** | **−2,120.97** | **−3,428.36** | **−5,549.33** | |

各账户归因残差均在 1e−12 元量级，`matches_actual_daily_pnl = true`。

## 解读要点

1. **亏损主体是价格，不是费用**：费用结构固定（210 笔全部为买入，每账户 30 笔、30–50 只持仓的开盘建仓），成本合计仅占令日亏损的 14.5%；真正的亏损来自建仓后个股相对市场的选股表现。
2. **成本中滑点多于显性费用**：滑点 3,428.36 是佣金+过户费 2,120.97 的 1.6 倍，且全部集中在首日一次性建仓（当日 turnover ≈ 684 万买入名义），单边买入无印花税。滑点已嵌入成交价，**不可与佣金重复相加**（两者在账务上各计一次）。
3. **基准相对视角（不可加，仅作解释）**：7 账户合计绝对收益 −0.5462%，中证500（000905）开盘→收盘 +0.4216%、等权市场 −1.3283%，算术超额 −0.9678%。归因中“市场贡献 / 选股贡献”（合计 +28,689.67 / −61,374.55 元）是基准相对的解释性视图，**不与日盈亏相加**。
4. **执行与数据口径提醒**：
   - 所有成交为 `THEORETICAL_OPEN` 理论开盘模拟 + 逆向滑点，100% 成交不代表真实可成交性；执行审计显示 23 笔有效成交价高于当日最高价（多为 open=high），`execution_model_v2` 已按原始开盘价+滑点单次计入。
   - 行业聚合使用当前行业分类（非 PIT）。
   - **数据一致性提示**：本轮另有一批 `get_account_daily_pnl / get_account_summary` 返回了另一套账户记录（`paper_cn_alpha_500_001`，2 个交易日，费用 1,824.36），与 7 账户口径（P001–P007）及其 7 份归因、账务核验（PASS，errors=0）不一致。本答复以可被 7 个独立归因交叉验证的 P001–P007 口径为准；该冲突记录建议在数据质量页进一步核查。

## 证据引用

- `get_account_summary`（tool_call_id=tc_f5eca2262c654d）— 7 账户权益/费用/滑点/基准/核验，`paper.sqlite`，route `/paper`
- `get_account_daily_pnl`（tool_call_id=tc_833f472e95284c）— 各账户日盈亏及 nav_history 对账（diff 0.00）
- `get_account_attribution`（tool_call_id=tc_283c64efe08c40 / tc_138608b324184a / tc_aee05d906cfc44 / tc_95ff72380b4d4d / tc_23fb49ea7dff4d / tc_cc094f899d0b4a / tc_7b5242e626d640）— P001–P007 归因组件与残差核对，schema `quantlab.paper_attribution.v2`
- data_mode=FORWARD_PAPER（模拟盘），data_version=dv_5d0a2d11d41b，as_of=2026-12-30，latest_complete_trading_day=2026-12-30

---

## q8_low_vol_proof

**Question:** 当前数据是否足以证明低波动率策略有效？

- status: `READY` · elapsed: 27.66s · tool calls: 10

- timings: first_event_ms=166, first_visible_token_ms=1938, first_tool_ms=2696, end_to_end_ms=27346, rounds=5

**Tool calls:**

- `get_forward_summary` (tc_a374455ecd9744, OK, 4ms): 前向台账：预测 None，真实前瞻 None，回填 None，有效已实现收益 None，待评估 None。 每日因子观测：最新信号日 2026-12-30，观测 9。
- `get_forward_quality` (tc_7c2e7a07b06a4f, OK, 3ms): 前向质量：观测组合 3 组，确认记录 []，评估状态 [{'status': 'INSUFFICIENT_DATA', 'n': 9}]；每日因子观测最新信号日 2026-12-30。
- `search_research` (tc_cf5195a455bb4c, OK, 106ms): 检索到 0 项研究（共 0），相关实验 0 个。
- `list_factors` (tc_34a6c9b92c9746, OK, 146ms): 返回 3 个因子（共 3）。
- `search_memory` (tc_dae7427616354b, OK, 46ms): 记忆检索返回 0 条（共 0）。
- `find_related_research` (tc_ba557abe4cf241, OK, 151ms): 与 '低波动率策略 low volatility anomaly' 相关：研究 0、假设 0、缺口 0、记忆 0、论文 0。
- `quantlab_tool_requests` (tc_8c9f5969f8644e, ERROR, 0ms): unknown tool 'quantlab_tool_requests'; only whitelisted QuantLab tools are available
- `get_factor_metrics` (tc_0f452efd6a7649, OK, 6ms): 因子 volatility_20 指标已读取（探索性 2016-2025 历史已查看）。
- `get_forward_observations` (tc_0c2f7c6493b34d, OK, 6ms): 返回 18 条前向观测（共 18），provenance 分布 {'BACKFILLED': 9, 'TRUE_PROSPECTIVE': 9}
- `get_data_quality` (tc_6082fb3518f947, OK, 954ms): 数据质量：缺口总数 2063，验证状态 {'failed': 6, 'passed_with_warnings': 7}，最新流水线异常 2 项（4 recently-traded symbols absent on 2026-12-30 (isolated non-trading candidates reported by readiness READY; status unknown); corporate_actions readiness=PARTIAL (missing adj factors understate value)）。

**Answer:**

## 结论：目前不足以证明低波动率策略有效

**现有数据只支持"值得继续前瞻验证"的假设性结论，不支持"已被证实"。** 核心短板在**前瞻（真实样本外）证据几乎为零**，而历史回测证据虽方向一致，但仍属探索性且存在若干重要瑕疵。

---

### 一、前瞻台账：尚无任何有效已实现收益（最关键缺口）

| 指标 | 数值 | 来源 |
|---|---|---|
| 预测总数 / 真实前瞻 | 18 / 9 | `get_forward_summary` tc_a374455ecd9744 |
| 回填（BACKFILLED） | 9 | 同上 |
| 有效评估数 | **0** | 同上 |
| 有效已实现收益数 | **0** | 同上 |
| 评估记录数（均为旧版 INSUFFICIENT_DATA） | 9 | 同上 |
| 独立观测日 / 独立目标日 | **1 / 1** | 同上 |
| 确认记录（confirmations） | **[]（空）** | `get_forward_quality` tc_7c2e7a07b06a4f |

- 9 条 `TRUE_PROSPECTIVE` 观测（信号日 2026-12-29，含低波策略 `low_volatility_top30`，例如 observation_id `4a38f522f92760f4`）全部为 `WAITING_FOR_EXIT`，`realized_return = null`，未通过原因明确为"exit execution time 2026-12-31T01:30:00Z is in the future"（`get_forward_observations` tc_0c2f7c6493b34d）。
- 9 条"已评估（EVALUATED）"记录全部是 `BACKFILLED`（`is_true_prospective = false`，proof_grade `LEGACY_V1`），按质量审计规则**不计入有效已实现收益**（`get_forward_quality` 的 caveats）。
- 每日因子观测仅 9 条、最新信号日 2026-12-30（目标执行日 2026-12-31），`n_evaluations = 0`。

> 换言之，前瞻台账中**没有任何一个已经到期、可用的收盘收益样本**来衡量低波策略的前瞻表现。

### 二、探索性历史回测：方向一致，但只是"探索性"

以 `volatility_20`（20日波动率，方向 lower_is_better）为代表（`get_factor_metrics` tc_0f452efd6a7649，生命周期 `RESEARCHED_EXPLORATORY`，note 明确标注"exploratory stored research metrics; not true out-of-sample"）：

| 指标 | 数值 | 解读 |
|---|---|---|
| 5日 Rank IC 均值 | -0.0595 | 高波动 → 未来收益较低，方向符合低波异象 |
| HAC t / p | -7.61 / 2.8e-14 | 统计上显著 |
| BH q 值（5日） | 9.8e-14 | 多重检验校正后仍显著 |
| IC 标准差 / ICIR(5日) | 0.174 / **-0.342** | ICIR 偏弱，信号噪声大 |
| 年度 Rank IC（2016–2025） | 每年均为负（-0.036 ~ -0.080） | 符号一致性 1.0 |
| 分位组5日收益单调性 | **0.25** | 单调性差：五分组收益 0.20%/0.288%/0.277%/0.227%/0.024% |
| top−bottom 5日均收益差 | **-0.177%** | 价差很小 |
| 周换手率（头/底十分位） | 40.3% / 40.2% | 换手偏高 |
| 估算往返成本 | **272.4 bps** | 成本 > 价差，极其敏感于成本假设 |
| 偏差审计总体 | **WARNING**（data_snooping: WARNING） | 数据窥探风险 |

需要注意：
1. **2016–2025 历史已被前期查看**，全部研究均为探索性（非真正样本外）——`get_data_quality` tc_6082fb3518f947 的 `data_quality_flags` 第一项即为此。
2. **无相关研究记录**：`search_research`（tc_cf5195a455bb4c）、`search_memory`（tc_dae7427616354b）、`find_related_research`（tc_ba557abe4cf241）均返回 0 条，说明历史上尚未有专门针对低波/低波异象的正式研究结论或假设记录。
3. 结构上：收益差（约 -0.18%/5日）远小于估算成本（272 bps），且分组单调性仅 0.25；`volatility_20` 还明显暴露于成交额（`amount_mean_20` 相关 0.44）和价格水平（`log_price` 相关 0.25），其效果可能并非纯粹的"低波"效应。

### 三、数据质量：PARTIAL，存在已知缺口

`get_data_quality`（tc_6082fb3518f947，data_version `dv_5d0a2d11d41b`，as_of 2026-12-30）：
- 就绪度总体 **PARTIAL**：`corporate_actions` 为 PARTIAL（4 只除权股票 000688、000833、600909、603100 缺复权因子），`stock_bars` 有 4 只近期有成交的股票在 2026-12-30 缺失（覆盖 5576/5584），流水线 `day_forward_paper_20261230` 为 COMPLETED_WITH_WARNINGS；验证报告 `failed: 6, passed_with_warnings: 7`；缺口 2063 条。
- 这些不会推翻方向性结论，但在做成本调整后的精细核算时会带来偏差。

### 四、要让结论成立，还缺什么

1. **前瞻样本成熟**：等待 2026-12-31 之后 `low_volatility_top30` 等 `WAITING_FOR_EXIT` 观测完成退出评估，积累**多个独立目标日**的有效已实现收益（目前为 0 个有效样本、仅 1 个独立观测日）。
2. **补齐确认记录**：`confirmations` 为空，proof_grade 仍为 LEGACY_V2/V1，尚无前瞻确证。
3. **成本调整后的正式检验**：在 272 bps 往返成本、40% 周换手假设下重新评估；同时做因子中性化/控制（成交额、价格等）以排除伪低波效应。
4. 若需要一个受控的、带成本模型和对照组的正式回测/研究计划，我可以直接提交一个需您审批的计划（不会自动执行、不会影响 paper 账户与已冻结预测）。

**一句话回答：现有数据（前瞻有效已实现收益 0 条、独立观测仅 1 天、确认记录为空）不足以证明低波动率策略有效；探索性回测指标方向一致但 ICIR 偏弱、分组单调性差、成本远高于价差，且带数据窥探 WARNING——它只能作为待前瞻验证的候选假设。**

*证据来源：`get_forward_summary` tc_a374455ecd9744、`get_forward_quality` tc_7c2e7a07b06a4f、`get_forward_observations` tc_0c2f7c6493b34d、`get_factor_metrics` tc_0f452efd6a7649、`get_data_quality` tc_6082fb3518f947、`list_factors` tc_34a6c9b92c9746、`search_research` tc_cf5195a455bb4c、`search_memory` tc_dae7427616354b、`find_related_research` tc_ba557abe4cf241；data_mode=FORWARD_PAPER，data_version=dv_5d0a2d11d41b，as_of=2026-12-30。*

---
