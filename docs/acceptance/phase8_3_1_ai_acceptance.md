# Phase 8.3.1 — Real Web AI Assistant Acceptance (8 Questions)

- generated_at (UTC): 2026-12-31T07:37:30.702701Z
- runtime: `claude_code` (real local CLI via restricted tool gateway)
- data mode: FORWARD_PAPER (local production data read-only; temporary isolated assistant runtime; no production DB writes)
- all tool records and answers sanitized (paths/secrets scrubbed)

## q1_first_day_loss

**Question:** 2026年12月30日为什么亏了38234.21元？

- status: `READY` · elapsed: 53.72s · tool calls: 9

- timings: first_event_ms=168, first_visible_token_ms=43415, first_tool_ms=3964, end_to_end_ms=53420, rounds=5

**Tool calls:**

- `get_account_summary` (tc_501907dfe70c48, OK, 2984ms): 7 个 PAPER 账户在 2026-12-30 合计日盈亏 -38,234.21 元（权益 6,961,765.79 / 初始 7,000,000.00）。 费用合计：佣金 2,052.62、过户费 68.35、印花税 0.00、滑点 3,428.36。 订单状态：{'FILLED': 210}。 基准（open_to_close，READY）：中证500 0.4216%，等权市场 -1.3283%，7账户绝对 -0.5462%，算术超额 -0.9678%，几何相对 -0.9637%。 独立账务核验：PASS（errors=0, warnings=9）。
- `get_account_daily_pnl` (tc_bc731fe6271f4b, OK, 52ms): 2026-12-30 账户日盈亏合计 -38,234.21 元（nav_history 核对 -38,234.21 元，差 0.00 元）。
- `get_account_attribution` (tc_e70a87bcbd1941, OK, 2772ms): 账户 P001 2026-12-30 归因：日盈亏 -10558.23，残差 1.8189894035458565e-12，核对通过=True。
- `get_account_attribution` (tc_0270c23ae96c4c, OK, 2751ms): 账户 P002 2026-12-30 归因：日盈亏 -16159.46，残差 -3.637978807091713e-12，核对通过=True。
- `get_account_attribution` (tc_edd3331eff5f4c, OK, 2738ms): 账户 P007 2026-12-30 归因：日盈亏 -14073.1，残差 -7.275957614183426e-12，核对通过=True。
- `get_account_attribution` (tc_7196d19546384a, OK, 2825ms): 账户 P004 2026-12-30 归因：日盈亏 -4215.9，残差 -3.637978807091713e-12，核对通过=True。
- `get_account_attribution` (tc_a5fc8a9af84749, OK, 2823ms): 账户 P006 2026-12-30 归因：日盈亏 -4420.29，残差 1.3642420526593924e-11，核对通过=True。
- `get_account_attribution` (tc_e6a7dd71c53747, OK, 2824ms): 账户 P003 2026-12-30 归因：日盈亏 5611.18，残差 -5.4569682106375694e-12，核对通过=True。
- `get_account_attribution` (tc_371ca5e51d6945, OK, 665ms): 账户 P005 2026-12-30 归因：日盈亏 5581.59，残差 -4.547473508864641e-12，核对通过=True。

**Answer:**

# 2026-12-30 亏损 38,234.21 元 —— 归因结论

**一句话：这一天是 7 个 PAPER 账户的"首日开盘建仓日"（全部 210 笔均为买入、0 笔卖出、0 隔夜仓），建仓后市场（尤其小盘/等权口径）全天走弱，形成 -32,684.88 元的盘中价格损失，再叠加 5,549.33 元交易成本，合计 -38,234.21 元。**

数据口径：`data_mode=FORWARD_PAPER`，`data_version=dv_5d0a2d11d41b`，`as_of=2026-12-30`。证据来自 `get_account_summary`（tc_501907dfe70c48）、`get_account_daily_pnl`（tc_bc731fe6271f4b）及 7 个账户的 `get_account_attribution`。

---

## 1. 账务核对（先确认真伪）

| 项目 | 金额（元） |
|---|---|
| 7 个 PAPER 账户日盈亏合计 | **-38,234.21** |
| nav_history 核对值（差额） | -38,234.21（差 0.00，`matches=true`） |
| 期末权益 / 初始资金 | 6,961,765.79 / 7,000,000.00 |
| 订单状态 | 210 笔全部 FILLED（买 210 / 卖 0） |
| 独立账务核验 | PASS（errors=0, warnings=9） |

> 余额可追溯至 `nav_history`，与 `audit` 表完全对齐（tc_bc731fe6271f4b，reconciliation.diff_cny = 0.0）。

---

## 2. 分账户归因表（每个账户残差≈1e-12，恒等式全部通过）

| 账户 | 策略 | 日盈亏 | 盘中市值损益 | 证券选择 | 市场贡献 | 佣金+过户费 | 滑点 | 状态 |
|---|---|---|---|---|---|---|---|---|
| P001 | low_amount_top30 | **-10,558.23** | -9,756.47 | -13,928.57 | +4,172.10 | -306.85 | -494.91 | FIRST_DAY_OPEN_BUILD |
| P002 | min_float_market_cap_top30 | **-16,159.46** | -15,376.74 | -19,448.60 | +4,071.86 | -299.43 | -483.29 | FIRST_DAY_OPEN_BUILD |
| P003 | low_volatility_top30 | **+5,611.18** | +6,408.00 | +2,256.45 | +4,151.55 | -305.30 | -491.52 | FIRST_DAY_OPEN_BUILD |
| P004 | ivol_proxy_top30 | **-4,215.90** | -3,412.23 | -7,590.87 | +4,178.64 | -307.26 | -496.41 | FIRST_DAY_OPEN_BUILD |
| P005 | max_lottery_low_top30 | **+5,581.59** | +6,375.50 | +2,240.60 | +4,134.90 | -304.06 | -489.85 | FIRST_DAY_OPEN_BUILD |
| P006 | reversal20_negative_control | **-4,420.29** | -3,646.82 | -7,634.87 | +3,988.05 | -293.27 | -480.20 | FIRST_DAY_OPEN_BUILD |
| P007 | random_top30_seed20260101 | **-14,073.10** | -13,276.12 | -17,420.92 | +4,144.80 | -304.80 | -492.18 | FIRST_DAY_OPEN_BUILD |
| **合计** | | **-38,234.21** | **-32,684.88** | **-61,526.78** | **+28,841.90** | **-2,120.97** | **-3,428.36** | |

恒等式（工具口径）：`日盈亏 = 隔夜 + 盘中市值 + 滑点 + 冲击 + 佣金 + 印花税 + 过户费 + 分红送转 + 退市 + 残差`

- 隔夜 = 0（首日建仓，无隔夜仓，`overnight_pnl_cny = 0.0`）
- 印花税 / 冲击 = 0（当日无卖出，无冲击成本）
- 合计：-32,684.88 - 3,428.36 - 2,120.97 = **-38,234.21**，分文不差（对应 `no_cost_analysis` 中 `pnl_excluding_all_execution_costs = -32,684.88`）

---

## 3. 亏损的三个来源（按重要性排序）

### ① 证券选择：-61,526.78 元（主因，占毛利损失绝大部分）
首日在开盘价即满仓买入 30 只标的，随后当日 open→close 走弱。分解上，"市场贡献 +28,841.90"与"证券选择 -61,526.78"相加即盘中市值损益 -32,684.88。这属于**选股方向在当天与市场脱节**，而非单纯 beta。

### ② 交易执行成本：-5,549.33 元（占总亏损约 14.5%）
| 成本项 | 金额（元） |
|---|---|
| 滑点（已内含于成交价，非现金重复扣减） | 3,428.36 |
| 佣金 | 2,052.62 |
| 过户费 | 68.35 |
| 印花税 | 0.00（无卖出） |
| 合计（显性 2,120.97 + 滑点 3,428.36） | **5,549.33** |

建仓名义额 6,841,860.56 元，成交价相对开盘价的不利滑点均值约 +5 bps（`fill_vs_open_bps mean 5.01`），属于模型内设定的执行摩擦。

### ③ 市场环境：小盘/等权市场普跌，加剧小市值账户拖累
| 指数（2026-12-30） | 开→收 | 收→收 |
|---|---|---|
| 中证500 | +0.4216% | -0.0732% |
| 中证300 | +1.2421% | +0.9845% |
| 中证2000 | -1.9952% | -2.3612% |
| 等权市场（B001 匹配口径） | -1.3283% | -1.6686% |

组合绝对收益 -0.5462%（7 账户合计），匹配基准（中证500 开→收 +0.4216%）下算术超额 **-0.9678%**、几何相对 -0.9637%。但相对**等权市场 -1.3283%**，组合实际是**超额 +0.78 个百分点**（-0.5462% 与 -1.3283% 之差，由工具数据直接计算）。即：策略并非比市场差，而是生在一个"大盘蓝筹涨、小微盘跌"的分化日。

---

## 4. 账户层面的结构差异

- **最大拖累**：P002（min_float_market_cap_top30）**-16,159.46**、P007（随机对照）**-14,073.10**、P001（low_amount）**-10,558.23**。三者合计 -40,790.79，已超过全部亏损的 100%（其余账户有正贡献对冲）。
- **唯一两个正收益账户**：P003（low_volatility）**+5,611.18**、P005（max_lottery_low）**+5,581.59** —— 持仓集中于银行、电力、公用事业等防御型权重，与当日大盘/蓝筹相对强的风格一致（P003 行业贡献 J66 货币金融 +4,566.56，P005 主要在 J66/J68/C25 等）。
- **个股级极端项**（当日拖累 / 贡献最大）：
  - 拖累：P007 的 600370 \*ST三房 **-3,660.71**、P006 的 603398 ST沐邦 -2,836.52 与 300949 奥雅股份 -2,555.63、P002 的 301295 美硕科技 -2,835.17、P001 的 603922 ST金鸿顺 -1,994.65、600289 ST信通 -1,731.39。
  - 贡献：P006 与 P002 共同持有的 688066 \*ST航图 **+8,306.71**、P006 的 600187 \*ST国中 +6,933.84、605255 天普股份 +5,987.89、P001 的 603429 \*ST集友 +2,962.72。
- 值得注意：**P006（反转负对照）与 P007（随机对照）表现并不比低波/基本面策略突出**，首日样本上策略间收益分布高度离散，不具备统计意义。

---

## 5. 必须披露的局限与注意事项

1. **这是首日建仓日（FIRST_DAY_OPEN_BUILD），不是可回测的连续回测日**。所有 PnL 为 open→close 单段，无隔夜、无分红送转、无卖出。
2. **100% 成交不等于真实可成交**：执行审计注明全部成交均为 `THEORETICAL_OPEN` 模拟（原始开盘价 + 不利滑点），`fills_above_day_high = 23`（其中 22/23 为 open = high 的价格取整问题），`fill_vs_order_reference_bps` 含隔夜跳空、**不可当作执行滑点**（均值 -80.92 bps 为参考价口径误解，正确口径为 `fill_vs_open_bps ≈ +5 bps`）。
3. **基准为重构派生视图（RESTATED_DERIVED_BENCHMARK_VIEW）**：P001/B002 的 stored_benchmark_nav 为占位值 1.0，绝对/超额口径采用 v2 派生视图；首日匹配区间为 open-to-close（后续交易日为 close-to-close）。
4. **归因中的"市场贡献/证券选择"是非加总说明性视图**（`not_added_to_daily_pnl = true`），且行业分类为当前分类、非 PIT。
5. 这是 `FORWARD_PAPER` 模拟纸面账户，**非真实资金**；7 个账户含正向策略、负对照（反转）、随机对照，合计数为多策略汇总，不宜解读为单一策略业绩。
6. 现金拖累等为重叠视图（如 P002 cash_drag -143.65、P006 -227.45），不可与上表加总项重复相加。

---

**结论：2026-12-30 的 38,234.21 元亏损 = 首日开盘满仓建仓（210 笔买入/0 卖出）× 当日小微盘等权市场 -1.33% 的单边下跌 → 选股端 -61,526.78 元（被 +28,841.90 元市场贡献部分对冲，净 -32,684.88 元）+ 建仓成本 5,549.33 元（滑点 3,428.36 + 显性费用 2,120.97）。亏损集中在 P002 / P007 / P001 三个小微盘账户，低波及红利型账户 P003 / P005 当日为盈。**

*证据索引：get_account_summary `tc_501907dfe70c48`；get_account_daily_pnl `tc_bc731fe6271f4b`；get_account_attribution P001 `tc_e70a87bcbd1941` / P002 `tc_0270c23ae96c4c` / P003 `tc_e6a7dd71c53747` / P004 `tc_7196d19546384a` / P005 `tc_371ca5e51d6945` / P006 `tc_a5fc8a9af84749` / P007 `tc_edd3331eff5f4c`；data_mode=FORWARD_PAPER，data_version=dv_5d0a2d11d41b，as_of=2026-12-30。*

---

## q2_beat_csi500

**Question:** 哪些策略跑赢了中证500？

- status: `READY` · elapsed: 20.34s · tool calls: 2

- timings: first_event_ms=105, first_visible_token_ms=4167, first_tool_ms=4747, end_to_end_ms=19854, rounds=3

**Tool calls:**

- `get_account_summary` (tc_b36f3f37ad5243, OK, 2508ms): 7 个 PAPER 账户在 2026-12-30 合计日盈亏 -38,234.21 元（权益 6,961,765.79 / 初始 7,000,000.00）。 费用合计：佣金 2,052.62、过户费 68.35、印花税 0.00、滑点 3,428.36。 订单状态：{'FILLED': 210}。 基准（open_to_close，READY）：中证500 0.4216%，等权市场 -1.3283%，7账户绝对 -0.5462%，算术超额 -0.9678%，几何相对 -0.9637%。 独立账务核验：PASS（errors=0, warnings=9）。
- `compare_accounts` (tc_9e880645c08945, OK, 15ms): 账户对比：P003(low_volatility_top30) 累计 5,611.18；P005(max_lottery_low_top30) 累计 5,581.59；P004(ivol_proxy_top30) 累计 -4,215.90；P006(reversal20_negative_control) 累计 -4,420.29；P001(low_amount_top30) 累计 -10,558.23；P007(random_top30_seed20260101) 累计 -14,073.10；P002(min_float_market_cap_top30) 累计 -16,159.46；中证500 2026-12-30 匹配区间(open_to_close) 0.4216% / 标准前收到收 -0.0732%；跑赢中证500（算术超额>0）：P003, P005；跑输：P004, P006, P001, P007, P002。

**Answer:**

## 结论（as_of 2026-12-30，FORWARD_PAPER）

以中证500 当日**匹配区间（open_to_close）= +0.4216%**为基准，7 个 PAPER 账户中**仅有 2 个跑赢**：

- **P003 · low_volatility_top30**：日收益 +0.5611%，算术超额 **+0.1395%**
- **P005 · max_lottery_low_top30**：日收益 +0.5582%，算术超额 **+0.1366%**

其余 5 个全部跑输（详见下表）。

## 全部策略相对中证500 表现

| 账户 | 策略 | 日收益 | 拟合基准(open-to-close) | 算术超额 | 几何相对 | 累计盈亏(元) | 结论 |
|---|---|---|---|---|---|---|---|
| P003 | low_volatility_top30 | +0.5611% | +0.4216% | **+0.1395%** | +0.1390% | +5,611.18 | ✅ 跑赢 |
| P005 | max_lottery_low_top30 | +0.5582% | +0.4216% | **+0.1366%** | +0.1361% | +5,581.59 | ✅ 跑赢 |
| P004 | ivol_proxy_top30 | −0.4216% | +0.4216% | −0.8432% | −0.8396% | −4,215.90 | ❌ |
| P006 | reversal20_negative_control | −0.4420% | +0.4216% | −0.8636% | −0.8599% | −4,420.29 | ❌ |
| P001 | low_amount_top30 | −1.0558% | +0.4216% | −1.4774% | −1.4711% | −10,558.23 | ❌ |
| P007 | random_top30_seed20260101 | —（明细截断） | +0.4216% | — | — | −14,073.10 | ❌ |
| P002 | min_float_market_cap_top30 | −1.6159% | +0.4216% | −2.0375% | −2.0289% | −16,159.46 | ❌ |

**组合层面**：7 账户合计当日 −38,234.21 元，绝对收益 −0.5462%，对中证500 算术超额 **−0.9678%**（几何 −0.9637%），跑输基准。参考口径差异：中证500 标准前收到收为 **−0.0732%**，本平台首日匹配区间为中证500 的 open_to_close（+0.4216%），因此超额以该匹配口径为准。

## 关键稳健性提示（必读）

1. **只有 1 个交易日**：`inception_date` 均为 2026-12-30（`is_first_day: true`），上述"跑赢"仅是单日、盘中开盘到收盘的结果，**统计上不构成任何策略有效性证据**；P003 与 P005 的超额仅 ~0.14%，远小于当日组合换手成本。
2. **成本已隐含**：当日 210 笔全部为买入（sell_count=0），佣金 2,052.62 + 过户费 68.35 + 滑点 3,428.36，合计执行成本 5,549.33 元；P003 单账户显性费用 305.30 元、执行成本 796.82 元。回表数据为"理论开盘价 + 约 5bp 不利滑点"的模拟成交，**100% 成交率不代表真实可成交性**（post-trade audit 显示 23 笔有效价高于当日最高价，因 open=high 所致）。
3. **基准视图为派生重构**：`view_label = RESTATED_DERIVED_BENCHMARK_VIEW`，存储的 B002 基准 NAV=1.0 为占位值，超额来自派生 v2 视图（CSI500 指数原始价格计算）。
4. **对照组**：P006 为负向对照（reversal20_negative_control），P007 为随机种子对照（random_top30_seed20260101）——随机组合当日 −1.41%，说明当日 alpha 分布很宽，单日排序排序不可外推。
5. 若把口径切到中证500**标准收盘到收盘 −0.0732%**，则 P003/P005 仍为正超额，但 P004、P006、P001、P002 的排序可能变化，不应混用两种口径。

## 证据引用

- 工具：`compare_accounts`（tool_call_id `tc_9e880645c08945`），`get_account_summary`（tool_call_id `tc_b36f3f37ad5243`）
- data_mode：`FORWARD_PAPER`；data_version：`dv_5d0a2d11d41b`；as_of：`2026-12-30`
- 账户 ID：P001–P007；基准账户 B001（theoretical_ew_market）／B002（中证500）
- 路由：`/paper`（paper.sqlite 只读快照）；账务独立核验 PASS（errors=0, warnings=9）
- 缺失说明：P007 的日收益与总权益字段在本次返回结果中被截断，故表格中以"—"标示，仅引用其累计盈亏 −14,073.10 元（来自 compare_accounts 摘要）。

---

## q3_excluding_costs

**Question:** 如果不计交易成本，当天收益是多少？

- status: `READY` · elapsed: 12.71s · tool calls: 2

- timings: first_event_ms=133, first_visible_token_ms=2930, first_tool_ms=3487, end_to_end_ms=12448, rounds=2

**Tool calls:**

- `get_account_daily_pnl` (tc_460dfd836e8740, OK, 12ms): 2026-12-30 账户日盈亏合计 -38,234.21 元（nav_history 核对 -38,234.21 元，差 0.00 元）。
- `get_account_summary` (tc_a9dc4ea241b94f, OK, 1236ms): 7 个 PAPER 账户在 2026-12-30 合计日盈亏 -38,234.21 元（权益 6,961,765.79 / 初始 7,000,000.00）。 费用合计：佣金 2,052.62、过户费 68.35、印花税 0.00、滑点 3,428.36。 订单状态：{'FILLED': 210}。 基准（open_to_close，READY）：中证500 0.4216%，等权市场 -1.3283%，7账户绝对 -0.5462%，算术超额 -0.9678%，几何相对 -0.9637%。 独立账务核验：PASS（errors=0, warnings=9）。

**Answer:**

## 2026-12-30 剔除交易成本后的当日收益

**汇总（7 个 PAPER 账户，初始资金合计 7,000,000.00 元）**

| 口径 | 当日盈亏（元） | 当日收益率 |
|---|---|---|
| 实际（含全部交易成本） | −38,234.21 | −0.5462% |
| 仅剔除显式费用（保留实际成交价，滑点含在成交价内） | −36,113.24 | −0.5159% |
| **剔除全部执行成本**（佣金、过户费、印花税、滑点回加，假设按原始开盘价零成本成交） | **−32,684.88** | **−0.4669%** |

即：**不计交易成本（全额口径）当日收益为 −32,684.88 元，约 −0.47%**。当日总执行成本 5,549.33 元（显式费用 2,120.97 元 = 佣金 2,052.62 + 过户费 68.35 + 印花税 0.00；滑点 3,428.36 元；冲击成本 0.00）。

**分账户（不含执行成本，按各自 total_pnl + 各账户 total_execution_cost 计算，分母为 1,000,000 初始资金）**

| 账户 | 策略 | 实际日盈亏 | 执行成本 | 不含成本盈亏 | 不含成本收益率 |
|---|---|---|---|---|---|
| P001 | low_amount_top30 | −10,558.23 | 801.76 | −9,756.47 | −0.98% |
| P002 | min_float_market_cap_top30 | −16,159.46 | 782.72 | −15,376.74 | −1.54% |
| P003 | low_volatility_top30 | +5,611.18 | 796.82 | +6,408.00 | +0.64% |
| P004 | ivol_proxy_top30 | −4,215.90 | 803.67 | −3,412.23 | −0.34% |
| P005 | max_lottery_low_top30 | +5,581.59 | 793.91 | +6,375.50 | +0.64% |
| P006 | reversal20_negative_control | −4,420.29 | 773.47 | −3,646.82 | −0.36% |
| P007 | random_top30_seed20260101 | −14,073.10 | 796.98 | −13,276.12 | −1.33% |

**口径与限制说明**
- 数据来源：`get_account_summary`(tc_a9dc4ea241b94f) 的 `no_cost_analysis`、`fee_summary.by_account`；`get_account_daily_pnl`(tc_460dfd836e8740) 用于实际盈亏与 nav_history 核对（合计 −38,234.21，差值 0.00，匹配）。data_mode=FORWARD_PAPER，data_version=dv_5d0a2d11d41b，as_of=2026-12-30，路由 /paper。
- 滑点在有效成交价中只体现一次，不是单独现金扣除；因此“忽略交易成本”务必用全成本口径（+5,549.33），若只加分项费用则会低估成本。
- 2026-12-30 为各账户建仓首日（inception_date=2026-12-30，210 笔全部为买入、卖出 0 笔），当日 NAV 均为 1 附近；"不含成本"为会计回加口径，并非可复现的实际成交结果（成交模型为 THEORETICAL_OPEN，买入滑点均值约 +5 bps，100% 成交不代表真实可成交性）。
- 参考基准（open_to_close）：中证500 +0.4216%，等权市场 −1.3283%；7 账户合计绝对收益 −0.5462%，算术超额 −0.9678%。

---

## q4_top_loss_stocks

**Question:** 哪些股票贡献了最多亏损？

- status: `READY` · elapsed: 37.96s · tool calls: 10

- timings: first_event_ms=270, first_visible_token_ms=3254, first_tool_ms=3987, end_to_end_ms=37885, rounds=5

**Tool calls:**

- `get_account_summary` (tc_a134760f1c6e4c, OK, 3ms, cache_hit): 7 个 PAPER 账户在 2026-12-30 合计日盈亏 -38,234.21 元（权益 6,961,765.79 / 初始 7,000,000.00）。 费用合计：佣金 2,052.62、过户费 68.35、印花税 0.00、滑点 3,428.36。 订单状态：{'FILLED': 210}。 基准（open_to_close，READY）：中证500 0.4216%，等权市场 -1.3283%，7账户绝对 -0.5462%，算术超额 -0.9678%，几何相对 -0.9637%。 独立账务核验：PASS（errors=0, warnings=9）。
- `get_account_attribution` (tc_963af8ef117b4f, OK, 637ms): 账户 P001 2026-12-30 归因：日盈亏 -10558.23，残差 1.8189894035458565e-12，核对通过=True。
- `get_account_positions` (tc_274d69b2381540, ERROR, 0ms): missing required argument 'account_id'
- `get_account_attribution` (tc_642af3910a264b, OK, 3255ms): 账户 P002 2026-12-30 归因：日盈亏 -16159.46，残差 -3.637978807091713e-12，核对通过=True。
- `get_account_attribution` (tc_4417f62ec9af43, OK, 3253ms): 账户 P003 2026-12-30 归因：日盈亏 5611.18，残差 -5.4569682106375694e-12，核对通过=True。
- `get_account_attribution` (tc_cbab6ebbf54f47, OK, 3194ms): 账户 P004 2026-12-30 归因：日盈亏 -4215.9，残差 -3.637978807091713e-12，核对通过=True。
- `quantlab_tool_requests` (tc_b4628b18a9554f, ERROR, 0ms): unknown tool 'quantlab_tool_requests'; only whitelisted QuantLab tools are available
- `get_account_attribution` (tc_40641f115d4c42, OK, 2227ms): 账户 P005 2026-12-30 归因：日盈亏 5581.59，残差 -4.547473508864641e-12，核对通过=True。
- `get_account_attribution` (tc_08e7043fcf1a4e, OK, 2228ms): 账户 P006 2026-12-30 归因：日盈亏 -4420.29，残差 1.3642420526593924e-11，核对通过=True。
- `get_account_attribution` (tc_727142fa465249, OK, 2268ms): 账户 P007 2026-12-30 归因：日盈亏 -14073.1，残差 -7.275957614183426e-12，核对通过=True。

**Answer:**

## 结论（2026-12-30，FORWARD_PAPER，data_version=dv_5d0a2d11d41b）

当日 7 个 PAPER 账户合计日盈亏 **-38,234.21 元**（`get_account_summary`, tc_a134760f1c6e4c），亏损高度集中在**少数几只小市值/ST 股票**上，且全部账户当日均为首次建仓日（`status=FIRST_DAY_OPEN_BUILD`），亏损主要为开盘建仓后"开盘→收盘"的日内价格下跌 + 建仓执行成本（滑点/佣金），不是隔夜跳空。

### 全平台亏损贡献最大的个股（按账户归因 `total_contribution` 跨账户合并，单位：元）

| 排名 | 代码 | 名称 | 所属账户 | 亏损贡献 | 主要行业 |
|---|---|---|---|---|---|
| 1 | 600370 | *ST三房 | P007 | **-3,660.71** | 化学原料和化学制品 |
| 2 | 603398 | ST沐邦 | P006 | **-2,836.52** | 电气机械和器材 |
| 3 | 301295 | 美硕科技 | P002 | **-2,835.17** | 电气机械和器材 |
| 4 | 300949 | 奥雅股份 | P006 | **-2,555.63** | 专业技术服务 |
| 5 | 600715 | 文投控股 | P006 | **-2,510.83** | 广播、电视、电影 |
| 6 | 301259 | 艾布鲁 | P006 | **-2,315.01** | 生态保护和环境治理 |
| 7 | 002242 | 九阳股份 | P006 | **-2,184.68** | 电气机械和器材 |
| 8 | 603922 | ST金鸿顺 | P001 | **-1,994.65** | 汽车制造 |
| 9 | 002775 | 文科股份 | P007 | **-1,853.15** | 土木工程建筑 |
| 10 | 688130 | *ST晶华 | P002 | **-1,773.04** | 软件和信息技术服务 |

紧随其后：600289 ST信通 -1,731.39（P001）、301287 康力源 -1,500.65（P002）、301539 宏鑫科技 -1,498.82（P007）、688613 奥精医疗 -1,481.57（P002）、600965 *ST福成 -1,475.83（P001）、300507 苏奥传感 -1,454.63（P007）。

### 分账户看亏损来源

| 账户 | 日盈亏(元) | 拖累最大的 3 只 | 正贡献最大 | 当日执行成本(元) |
|---|---|---|---|---|
| P001 | -10,558.23 | ST金鸿顺 -1,994.65 / ST信通 -1,731.39 / *ST福成 -1,475.83 | *ST集友 +2,962.72 | -801.76 |
| P002 | -16,159.46 | 美硕科技 -2,835.17 / *ST晶华 -1,773.04 / 康力源 -1,500.65 | *ST航图 +8,306.71 | -782.72 |
| P004 | -4,215.90 | 美诺华 -1,127.87 / 泰林生物 -1,086.58 / 中简科技 -803.85 | 成大生物 +645.21 | -803.67 |
| P006 | -4,420.29 | ST沐邦 -2,836.52 / 奥雅股份 -2,555.63 / 文投控股 -2,510.83 | *ST航图 +8,306.71 / *ST国中 +6,933.84 / 天普股份 +5,987.89 | -773.47 |
| P007 | -14,073.10 | *ST三房 -3,660.71 / 文科股份 -1,853.15 / 宏鑫科技 -1,498.82 | 罗普斯金 +1,248.22 | -796.98 |
| P003 | +5,611.18 | 东方财富 -188.00（最大拖累，量级很小） | 兴业银行 +773.86 | -796.82 |
| P005 | +5,581.59 | ST帕瓦 -1,008.85 / 东方财富 -188.00（其余 |小|） | 上海石化 +698.78 | -793.91 |

### 归因解读

- **主要驱动是选股/个股日内下跌**，不是市场：各账户 `stock_selection_cny` 分别为 P001 -13,928.57、P002 -19,448.60、P004 -7,590.87、P006 -7,634.87、P007 -17,420.92；P003/P005 为 +2,256.45 / +2,240.60。市场项 `market_return_cny` 全为 +3,988～+4,179 元（中证500 开盘→收盘 +0.4216%），但等权市场开盘→收盘 **-1.3283%**、中证2000 **-1.9952%**（`get_account_summary`, tc_a134760f1c6e4c），说明小盘/ST 风格当日普跌，账户持仓暴露在该风格上。
- 亏损股高度集中于 **ST/*ST 与微盘股**（*ST三房、ST沐邦、ST金鸿顺、ST信通、*ST福成、*ST晶华、*ST尔雅、ST金花等），是当日主要失血源。
- 每只个股的 `total_contribution` 已含其分摊的佣金/过户费/滑点（全部账户合计执行成本 5,549.33 元，其中滑点 3,428.36 元、佣金 2,052.62 元）；所有账户归因残差 ≤ 1e-11，核对通过（`reconciliation.matches_actual_daily_pnl=true`）。

### 数据与限制说明

- 数据来源：`get_account_attribution`（P001 tc_963af8ef117b4f、P002 tc_642af3910a264b、P003 tc_4417f62ec9af43、P004 tc_cbab6ebbf54f47、P005 tc_40641f115d4c42、P006 tc_08e7043fcf1a4e、P007 tc_727142fa465249）与 `get_account_summary`（tc_a134760f1c6e4c）；`data_mode=FORWARD_PAPER`，`data_version=dv_5d0a2d11d41b`，`as_of=2026-12-30`；路由 `/paper/accounts/P001…P007`。
- 限制：工具每个账户仅返回 `top_detractors` 前 5 名、`per_symbol` 前 10 行（`_lists_truncated_to=10`），故上述为**逐账户 Top-5 合并排名**而非全部持仓全量排序；第 10 名以下的尾部个股未完整覆盖，跨账户同名个股（如东方财富、国泰海通、东方证券）已按账户分别列出。
- 行业归因为当前分类、非 PIT；2026-12-30 为组合首日建仓，样本仅 1 个交易日，属探索性观察，不构成策略因果结论。

---

## q5_23_above_high

**Question:** 为什么有23笔成交价格超过当日最高价？

- status: `READY` · elapsed: 15.37s · tool calls: 3

- timings: first_event_ms=124, first_visible_token_ms=3201, first_tool_ms=3776, end_to_end_ms=14871, rounds=2

**Tool calls:**

- `get_execution_parity` (tc_53071bd9f70d4e, OK, 8ms): 执行一致性整体：PARTIAL（all_passed=False）；注意为 PARTIAL，legacy 引擎并非全量一致。
- `get_account_summary` (tc_6fdb53621c7e45, OK, 2318ms): 7 个 PAPER 账户在 2026-12-30 合计日盈亏 -38,234.21 元（权益 6,961,765.79 / 初始 7,000,000.00）。 费用合计：佣金 2,052.62、过户费 68.35、印花税 0.00、滑点 3,428.36。 订单状态：{'FILLED': 210}。 基准（open_to_close，READY）：中证500 0.4216%，等权市场 -1.3283%，7账户绝对 -0.5462%，算术超额 -0.9678%，几何相对 -0.9637%。 独立账务核验：PASS（errors=0, warnings=9）。
- `get_rejected_orders` (tc_861d45d4c86740, OK, 11ms): 未发现被拒绝、递延或取消的订单。

**Answer:**

## 结论

这 23 笔"成交价高于当日最高价"不是数据错误，也不是真实撮合穿透了涨跌停/最高价，而是 **成交价口径问题**：审计里的成交价是**含滑点的"有效成交价"（effective price）**，而最高价来自行情原始 bar（`high`）。当开盘价正好等于当日最高价时（开盘即涨停/一字板），把基准价取为原始开盘价再加 5 bps 的买方不利滑点，有效价自然就"高过"了当日最高价。

## 证据（来自工具结果）

**来源**：`get_account_summary`（tool_call_id=`tc_6fdb53621c7e45`，data_mode=FORWARD_PAPER，data_version=`dv_5d0a2d11d41b`，as_of=2026-12-30，route `/paper`）

`execution_audit.checks` 字段：

| 检查项 | 数值 |
|---|---|
| 订单数 / 成交数 | 210（全部 FILLED：210，买单 210、卖单 0） |
| 校验的 bar 数 | 210 |
| `fills_above_day_high` | **23** |
| `fills_below_day_low` | 0 |
| `fill_vs_open_bps`（平均成交价 vs 原始 open） | min 4.35 / max 6.67 / mean **5.01** bps |
| `fill_vs_order_reference_bps` | min −1150.0 / max 571.38 / mean −80.92 bps（口径为 pre-open 参考价，含隔夜跳空，**不是**执行滑点） |

抽样（同上字段 `fills_above_high_sample`）：

| order_id | symbol | fill | high | bps_above_high |
|---|---|---|---|---|
| `ord_0b2e1aeb987ea0fe` | 600965 | 1.6008 | 1.6 | 5.0 |

正好是 +5 bps，与 `fill_vs_open_bps` 的均值 5.01 bps 一致 —— 即 `1.6 × (1 + 0.0005) ≈ 1.6008`。

**根因说明（同一结果中的 `execution_model_v2` 与 `caveats`）**：
- 全部成交为 `THEORETICAL_OPEN` 模拟：以**原始开盘价 + 买方不利滑点**成交（买单约 +5 bps）；
- V2 口径下：参考/执行价 = 原始 open，有效价只计一次不利滑点/冲击；
- **23 笔中有 22 笔是 `open = high` 的情形**（开盘即最高价，典型如一字板/涨停开盘），叠加滑点后有效价高于 high；另有 1 笔为 301322 的情形；
- **V2 重放中 `execution_price above high = 0`**，即执行价本身从未超过当日最高价；
- legacy 引擎对照计数为 `legacy_fills_above_high_effective = 23`，与本次审计一致；
- `high_low_usage = post_trade_audit_only`：high/low 仅用于成交后审计，不参与撮合或报价生成，因此不会形成"用未来信息定价"的泄漏；
- 审计 caveat 亦明确：`orders.reference_price` 是较早的盘前参考价，不能当作滑点基准；100% 成交不代表真实市场可成交性。

**配套状态**：`get_rejected_orders`（`tc_861d45d4c86740`，as_of=2026-12-30）显示当日无拒绝/递延/取消订单（total=0）；`get_execution_parity`（`tc_53071bd9f70d4e`）显示执行一致性整体为 **PARTIAL**（`all_passed=false`；60 日修复后 L1–L10 通过，250 日仅覆盖 L1–L5，legacy 引擎对比不构成完整 L1–L10 对等）。

## 如何解读 / 建议

1. **口径澄清**：若要回答"撮合价是否越界"，应看 `execution_price`（= 原始 open）而非有效价；按 V2 标准，越界笔数为 0。
2. **真实性问题不在此处**：真正的风险不是"超过 high"，而是 **open=high 的涨停/一字板标的在实盘几乎无法以开盘价+5bps 买入**（theoretical open 模型的已知局限）。这 22 笔属于该局限的典型暴露。
3. **可选加固**（供后续研究，不影响当前只读结论）：对 `open=high`（或开盘触及涨停价）的标的在报告层单独打标，并在绩效归因中单列其占比与滑点贡献，避免把"不可成交"的收益计入可复制超额。

**声明**：以上数字均来自上列工具结果（FORWARD_PAPER，dv_5d0a2d11d41b，as_of 2026-12-30）；高/低价与撮合的关系仅为该执行模型的文档化口径，不构成前瞻验证。

---

## q6_accounting_anomaly

**Question:** 当前模拟账户是否存在账务异常？

- status: `READY` · elapsed: 20.99s · tool calls: 4

- timings: first_event_ms=107, first_visible_token_ms=2460, first_tool_ms=3698, end_to_end_ms=20827, rounds=3

**Tool calls:**

- `get_account_summary` (tc_d0cedabfba6f4e, OK, 148ms): 7 个 PAPER 账户在 2026-12-30 合计日盈亏 -38,234.21 元（权益 6,961,765.79 / 初始 7,000,000.00）。 费用合计：佣金 2,052.62、过户费 68.35、印花税 0.00、滑点 3,428.36。 订单状态：{'FILLED': 210}。 基准（open_to_close，READY）：中证500 0.4216%，等权市场 -1.3283%，7账户绝对 -0.5462%，算术超额 -0.9678%，几何相对 -0.9637%。 独立账务核验：PASS（errors=0, warnings=9）。
- `get_account_daily_pnl` (tc_b928bedf95c943, OK, 27ms): 2026-12-30 账户日盈亏合计 -38,234.21 元（nav_history 核对 -38,234.21 元，差 0.00 元）。
- `get_account_risk` (tc_c5349d1547ca4e, OK, 9ms): 风险快照覆盖 9 个账户，风险告警 2 条。
- `get_system_health` (tc_7179f0997cfc4f, OK, 167ms): 系统健康总体状态：HEALTHY；运行态 {'pipeline_run_id': 'day_forward_paper_20261230', 'trading_date': '2026-12-30', 'started_at': '2026-12-29T14:27:12.944901Z', 'completed_at': '2026-12-30T23:54:59.547964Z', 'duration': 120466.603, 'status': 'COMPLETED_WITH_WARNINGS', 'step_status': {'1': 'COMPLETED', '2': 'NEEDS_UPDATE', '3': 'COMPLETED_WITH_WARNINGS', '4': 'COMPLETED_WITH_WARNINGS', '5': 'COMPLETED', '6': 'COMPLETED', '7': 'COMPLETED', '8': 'COMPLETED', '9': 'COMPLETED', '10': 'COMPLETED', '11': 'COMPLETED',

**Answer:**

## 结论：截至 2026-12-30，模拟账户**未发现账务异常**（账务核验 PASS，errors=0）

数据口径：`data_mode=FORWARD_PAPER`，`data_version=dv_5d0a2d11d41b`，`as_of=2026-12-30`（最新完整交易日）。

---

### 1. 账务一致性核验（核心证据）

| 检查项 | 结果 | 来源 |
|---|---|---|
| 独立账务核验 | **PASS（errors=0, warnings=9）** | `get_account_summary` (tc_d0cedabfba6f4e) |
| 日盈亏对账（accounts vs nav_history） | -38,234.21 vs -38,234.21，**差 0.00**，`matches=true` | `get_account_daily_pnl` (tc_b928bedf95c943) |
| 重复订单 / 重复成交 | 0 / 0（幂等键重复 0） | `get_system_health` (tc_7179f0997cfc4f)、`get_account_summary` |
| 对账异常 / 未结算项 | `reconciliation_anomalies=0`，`unsettled_items=0` | `get_system_health` |
| 负现金账户 | 无（最低可用现金 8,438.31 元） | `get_account_summary` execution_audit |
| 最小交易单位违规 | 0 | `get_account_summary` |
| 费用不一致 / 买入误计印花税 | 0 / 0（买入 210 笔，卖出 0） | `get_account_summary` |

账户口径：9 个账户（7 个 PAPER：P001–P007；2 个理论基准 B001/B002）。7 个 PAPER 账户合计权益 **6,961,765.79**，初始 **7,000,000.00**，当日盈亏 **-38,234.21**（均为 2026-12-30 建账首日，故 cumulative=当日值）。费用合计：佣金 2,052.62、过户费 68.35、印花税 0.00、滑点 3,428.36（总执行成本 5,549.33），逐账户费用明细齐备、无异常。

### 2. 执行审计（无不合理成交）

- 210 笔订单全部 `FILLED`，210 笔成交，均为买入，名义金额 6,841,860.56 元。
- 成交价 vs 原始开盘价：**均值 +5.01 bps**（区间 4.35–6.67），与设计的买入不利滑点一致。
- `fills_above_day_high=23`：属**成交有效价（含滑点）**高于当日最高价，工具说明其中 22/23 是当日 `open=high` 情形，v2 回放中 `execution_price` 高于最高价的笔数为 0，属后验审计口径问题，不是账务错误。
- `fill_vs_order_reference_bps`（-1150 ~ +571）**不可作为滑点解读**：`orders.reference_price` 是盘前/前日参考价，含隔夜跳空。
- 重要口径提醒：成交为 `THEORETICAL_OPEN` 理论开盘价模拟，100% 成交**不代表真实市场可成交性**。

### 3. 风险告警（2 条，均为 INFO 级，非账务错误）

| alert_id | 账户 | 规则 | 值 / 阈值 | 处置 |
|---|---|---|---|---|
| 9b5220555df85931 | B001 | cash_ratio_min | 0.000000 < 0.005 | 仅记录告警，无行为变更 |
| 33899b209cdea562 | B002 | cash_ratio_min | 0.000000 < 0.005 | 仅记录告警，无行为变更 |

两个触发账户均为**理论基准账户**（B001 等权市场、B002 中证500），满仓无现金属建模设定；7 个真实 PAPER 账户（P001–P007）风险告警数为 0。

### 4. 需关注的非账务侧提示（诚实缺口）

1. **warnings=9 的逐条明细未取到**（`get_account_summary` 返回体被截断），但从可见证据看其性质与上述 INFO 级告警/数据缺口一致，且 `errors=0`。如需逐条清单，建议在 `/paper` 页面展开账务核验明细复核。
2. **公司行为数据 PARTIAL**：除权日 2026-12-30 的 4 只分红股票缺复权因子（000688、000833、600909、603100），来源 `get_system_health` 数据就绪清单。**我未核验这 4 只是否落入任一组合持仓**；若命中，可能影响估值/复权，属潜在影响面而非已发生的账务错账。
3. **流水线状态** `COMPLETED_WITH_WARNINGS`（`pipeline_run_id=day_forward_paper_20261230`）：step 2 `NEEDS_UPDATE`，step 3/4 `COMPLETED_WITH_WARNINGS`，step 13/14 因非调仓日跳过，`retry_count=24`，`affected_accounts=["B001"]`，`blocked_accounts=[]`，`last_failure=null`；系统整体状态 `HEALTHY`，account 分区 `HEALTHY`。
4. **持仓分类元数据缺失**：各 PAPER 账户 `size_exposure.UNKNOWN` 接近 1（如 P001 为 0.9899），`rolling_vol_20d_annualized=null`（`INSUFFICIENT_HISTORY`，样本仅 1 天，按规则不年化）；`stale_valuation_count=0`、`suspended_exposure=0`。这些是研究元数据缺口，**不影响账务恒等式**。
5. 单日样本：所有账户 `current_drawdown=0`、`max_drawdown=0`，`annualized_sharpe=null`，首日数据不足以做业绩/风险统计判断；`realized_pnl=0` 与“全部为买入、无卖出”一致。

**建议**：账务侧当前可判定为正常；后续重点盯 (a) 上述 4 只分红股复权因子补齐，(b) 下个调仓日的卖出侧费用（印花税）与现金结转是否仍然对账无差，(c) 持续跟踪 warnings 计数是否从 9 上升。

---

## q7_price_vs_costs

**Question:** 首日亏损有多少来自市场价格变化，有多少来自费用？

- status: `READY` · elapsed: 24.08s · tool calls: 2

- timings: first_event_ms=89, first_visible_token_ms=4154, first_tool_ms=4779, end_to_end_ms=23837, rounds=2

**Tool calls:**

- `get_account_summary` (tc_0f9db2389c4b41, OK, 4ms, cache_hit): 7 个 PAPER 账户在 2026-12-30 合计日盈亏 -38,234.21 元（权益 6,961,765.79 / 初始 7,000,000.00）。 费用合计：佣金 2,052.62、过户费 68.35、印花税 0.00、滑点 3,428.36。 订单状态：{'FILLED': 210}。 基准（open_to_close，READY）：中证500 0.4216%，等权市场 -1.3283%，7账户绝对 -0.5462%，算术超额 -0.9678%，几何相对 -0.9637%。 独立账务核验：PASS（errors=0, warnings=9）。
- `get_account_attribution` (tc_38a8ac4485fa41, OK, 648ms): 账户 P001 2026-12-30 归因：日盈亏 -10558.23，残差 1.8189894035458565e-12，核对通过=True。

**Answer:**

## 首日亏损拆解：市场价格 vs 费用（as_of 2026-12-30）

**核心结论：首日亏损绝大部分来自价格变化（约 85%–92%），费用只占 8%–15%；其中"真实现金费用"（佣金/过户费）约 5.6%，滑点约 9%。**

### 一、7 个 PAPER 账户合计（P001–P007）

| 项目 | 金额（元） | 占当日亏损 | 说明 |
|---|---:|---:|---|
| **当日实际盈亏** | **−38,234.21** | 100.00% | 权益 6,961,765.79 / 初始 7,000,000.00 |
| 价格变化（剔除全部执行成本后） | **−32,684.88** | 85.49% | 收益 −0.4669%（剔除成本后） |
| — 执行成本合计 | **−5,549.33** | 14.51% | |
| ↳ 显性费用（佣金+过户费+印花税） | −2,120.97 | 5.55% | 佣金 2,052.62、过户费 68.35、印花税 0.00 |
| ↳ 滑点 | −3,428.36 | 8.97% | 已内含于成交价中（买价平均高于开盘约 5 bps） |
| ↳ 市场冲击 | 0.00 | 0.00% | |

> 口径提醒（工具明示）：滑点是"内含在成交价里"的成本，不是额外现金扣减，因此不能和佣金重复相加。工具给出两个视角：
> - **剔除显性费用**（保留实际成交价，滑点仍在价格里）：盈亏 −36,113.24，收益 −0.5159%；
> - **剔除全部执行成本**（视同按原始开盘价零成本成交）：盈亏 −32,684.88，收益 −0.4669%。
> 建议把 −32,684.88 读作"纯价格/选股贡献"，5,549.33 读作"全部执行摩擦"。

交易结构：210 笔订单 100% FILLED，**全部为买入**（买 210 / 卖 0，成交额 6,841,860.56 元），故印花税为 0（买入不收），首日属于"开盘建仓日"。

### 二、单账户归因（P001，工具返回的唯一明细归因）

| 分项（可加总） | 金额（元） | 占 P001 亏损 −10,558.23 |
|---|---:|---:|
| 价格变化（日内市场，overnight = 0） | **−9,756.47** | 92.40% |
| 滑点 | −494.91 | 4.69% |
| 市场冲击 | 0.00 | 0.00% |
| 佣金 | −296.94 | 2.81% |
| 过户费 | −9.91 | 0.09% |
| 印花税 | 0.00 | 0.00% |
| 残差 | 1.8e−12 | 0.00% |
| **合计（对账一致）** | **−10,558.23** | 100.00% |

- 归因核对 `matches_actual_daily_pnl = true`，残差 1.82e−12（数量级误差），状态 `FIRST_DAY_OPEN_BUILD`（首日开盘建仓，无隔夜仓，隔夜盈亏与公司行为均为 0）。
- 执行成本合计 −801.76 元（占 P001 绝对亏损 7.59%，占权益 0.08%）。
- 相对基准口径（不作加总，仅解释性）：中证500 open-to-close +0.4216%，市场贡献 +4,172.10，选股/特质 −13,928.57（合计仍为 −9,756.47）。即亏损中**选股是主导**（环境为负、选中标的跑输），市场贝塔其实是正贡献。
- 非加总视角：现金拖累 −43.40 元（首日分批建仓导致部分资金未及时建仓）。

> 说明：本次归因接口只返回了 P001 的逐日归因明细；其余 6 个账户（P002–P007）的**汇总级**费用拆分已由 `get_account_summary` 的 `fee_summary.by_account` 覆盖（各账户 30 笔买入，佣金 283.77–297.37 元，滑点 480.20–496.41 元），但未逐账户拉取二级归因分解，故账户级 85/15 的比例以 P001 为代表样本。

### 三、要点解读

1. **主因是价格**：首日全部为开盘买入、随后收盘估值（open→close），价格项贡献 −32.7k（合计）/−9.76k（P001），是费用项的 4.5–12 倍。
2. **次要但不可忽略的是执行摩擦**：合计 5,549 元 ≈ 单日 0.079% 权益拖累（占总亏损 14.5%）；其中真正入现金账的费用只有 2,121 元，滑点约 3,428 元（买单平均 +5.01 bps）。
3. **首日特征**：无卖出 → 无印花税；无隔夜仓 → 隔夜盈亏 = 0；`fills_above_day_high = 23` 属于 effective price（open = high）现象，已在 V2 模型说明，非执行异常；执行审计无 lot violation、无 fee mismatch、无负现金。

---

**证据引用**
- `get_account_summary`，tool_call_id `tc_0f9db2389c4b41`，data_mode `FORWARD_PAPER`，data_version `dv_5d0a2d11d41b`，as_of 2026-12-30，账户 P001–P007 / B001，路由 `/paper`
- `get_account_attribution`，tool_call_id `tc_38a8ac4485fa41`，account_id `P001`，日期 2026-12-30，schema `quantlab.paper_attribution.v2`，路由 `/paper/accounts/P001`
- 该数据为 FORWARD_PAPER 前瞻论文账本；历史加载段（2016–2025）研究属探索性，不构成真实样本外结论；纸面 100% 成交不代表真实市场可成交性。

---

## q8_low_vol_proof

**Question:** 当前数据是否足以证明低波动率策略有效？

- status: `READY` · elapsed: 19.93s · tool calls: 6

- timings: first_event_ms=130, first_visible_token_ms=2082, first_tool_ms=2793, end_to_end_ms=19787, rounds=3

**Tool calls:**

- `get_forward_summary` (tc_3277de48dfa345, OK, 11ms): 前向台账：预测 None，真实前瞻 None，回填 None，有效已实现收益 None，待评估 None。 每日因子观测：最新信号日 2026-12-30，观测 9。
- `get_forward_quality` (tc_2b0f461f71ec47, OK, 11ms): 前向质量：观测组合 3 组，确认记录 []，评估状态 [{'status': 'INSUFFICIENT_DATA', 'n': 9}]；每日因子观测最新信号日 2026-12-30。
- `find_related_research` (tc_d75de924331248, OK, 131ms): 与 '低波动率 low volatility 策略' 相关：研究 0、假设 0、缺口 0、记忆 0、论文 0。
- `get_forward_observations` (tc_0274d6be6afe4f, OK, 21ms): 返回 18 条前向观测（共 18），provenance 分布 {'BACKFILLED': 9, 'TRUE_PROSPECTIVE': 9}
- `search_research` (tc_fc57b05dae9b47, OK, 110ms): 检索到 0 项研究（共 0），相关实验 0 个。
- `get_pipeline_status` (tc_d52be95e8bd94e, OK, 3176ms): 每日流水线最新运行：None 状态 COMPLETED_WITH_WARNINGS；自动化调度器已安装=False。

**Answer:**

## 结论：**不足以证明**——当前只有"已冻结、未到期"的前瞻观测，没有任何有效的已实现收益

**数据口径**：data_mode=`FORWARD_PAPER`，data_version=`dv_5d0a2d11d41b`，as_of=`2026-12-30`（最新完整交易日 2026-12-30；2026-12-31 尚未结算）。

---

### 1. 低波动率策略在系统中确实存在，且已开始前瞻记录

在 `get_forward_observations`（tc_0274d6be6afe4f）中可见相关策略（均为 `strategy_version 1.0.0`）：

| 策略 strategy_id | 角色 | 最新观测 observation_id |
|---|---|---|
| `low_volatility_top30` | 低波动率主策略 | `4a38f522f92760f4` |
| `ivol_proxy_top30` | 特质波动率代理 | `4f4a7a6b70249e84` |
| `max_lottery_low_top30` | MAX/彩票型（低端） | `d67d1a045c68a45c` |
| `low_amount_top30` | 低成交额（对照） | `fe9e5f0d3476543a` |
| `random_top30_seed20260101` | 随机对照 | `d6ab9bfe9e484874` |
| `reversal20_negative_control` | 负向对照 | `dc05190a2e139d7c` |
| `csi500_index` / `theoretical_ew_market` / `min_float_market_cap_top30` | 基准/参照 | `538618823a9f00ce` / `581ef2076ad3a827` / `fb394f67dcb0b831` |

即对照框架（含随机组合、负向对照、市场基准）是完备的，这一点值得肯定。

### 2. 但"有效"所需的证据目前为零

来自 `get_forward_summary`（tc_3277de48dfa345）与 `get_forward_quality`（tc_2b0f461f71ec47）：

| 关键指标 | 当前值 |
|---|---|
| 预测总数 / 真实前瞻（TRUE_PROSPECTIVE） | 18 / 9 |
| 回填（BACKFILLED） | 9 |
| **有效评估 valid_evaluations** | **0** |
| **有效已实现收益 valid_realized_returns** | **0** |
| 评估记录 / 其中 `INSUFFICIENT_DATA` | 9 / 9 |
| 独立观测日 independent_observation_days | 1 |
| 独立目标日 independent_target_days | 1 |
| 发表确认 publication confirmations | 0（`confirmations: []`） |
| 前向评估状态 | 9 条全部 `INSUFFICIENT_DATA` |

原因在观测明细里写得很清楚：全部 9 条 TRUE_PROSPECTIVE 记录（signal_date=2026-12-29，target_execution_date=2026-12-30）生命周期为 `WAITING_FOR_EXIT`，`realized_return = null`，`insufficient_reason` = "exit execution time 2026-12-31T01:30:00Z is in the future"。也就是说，**持有期尚未结束，收益根本还没产生**。

另外 9 条 BACKFILLED 记录（如 `af1146d3d4afc1a5`，signal_date=2026-12-28，`is_true_prospective=false`，proof_grade=`LEGACY_V1`）状态虽为 `EVALUATED`，但 `realized_return` 同样为 `null`，且工具明确提示：历史回填/INSUFFICIENT_DATA 记录不计入有效已实现收益。按规则，2016-2025 回填属**探索性（exploratory）**证据，不构成真正的样本外验证。

### 3. 研究侧也没有任何支撑证据

- `find_related_research`（tc_d75de924331248，query="低波动率 low volatility 策略"）：研究 0、假设 0、缺口 0、记忆 0、论文 0。
- `search_research`（tc_fc57b05dae9b47，query="低波 波动率"）：0 项研究、0 个实验。

即既没有已记录的研究结论/假设判定，也没有可复用的历史实验。

### 4. 基础设施层面的额外折扣

来自 `get_pipeline_status`（tc_d52be95e8bd94e，pipeline_run_id=`day_forward_paper_20261230`）：
- 运行状态 `COMPLETED_WITH_WARNINGS`（ui_status=DEGRADED），17 步中 16 步完成、重试 24 次，步骤 2 `NEEDS_UPDATE`，步骤 3/4 `COMPLETED_WITH_WARNINGS`，步骤 13/14 因非调仓日 `SKIPPED_NOT_REBALANCE_DAY`。
- 调度器 `installed = false`（`NOT_INSTALLED`），每日连续性是人工触发（heartbeat trigger=`cli_daily_run`）。
- 执行一致性 `parity.overall_status = PARTIAL`（all_passed=false）。
- 备份快照 `backup_20261230T235628Z_after_1230_real_run` 完整性 ok（forward observations=18、evaluations=9、publication_confirmations=0）。

这些意味着：**即使今天有收益，也还处在"能跑起来但还没连续跑稳"的阶段**。

---

## 什么条件下才算"足够"

要回答"低波动率策略是否有效"，至少需要补齐：

1. **已实现收益**：TRUE_PROSPECTIVE 观测持有期走完，`realized_return` 落地（当前 0 条）。
2. **样本量与独立天数**：当前仅 1 个独立观测日 / 1 个独立目标日、9 条策略级观测；需要覆盖足够多的独立调仓周期与市况（牛/熊/震荡），才能对 Rank IC、组合超额做统计检验。
3. **对照比较**：以 `random_top30_seed20260101`（随机组合）、`reversal20_negative_control`（负向对照）、`csi500_index` / `theoretical_ew_market`（基准）为分母，判断低波组合是否有超出随机与基准的稳定超额（含成本）。
4. **发表确认**：`publication_confirmations` 当前为 0，proof grade 仅为 `LEGACY_V2`/`LEGACY_V1`。
5. **研究侧闭环**：将结论沉淀为 study / hypothesis，并明确区分探索性回填证据与真正前瞻证据。
6. **运行连续性**：调度器持续运行、pipeline 无 WARNINGS、parity 达到更高等级。

---

### 一句话回答

**当前数据只能说明"低波动率策略已进入前瞻观测队列并正常出信号"（`low_volatility_top30`，观测 `4a38f522f92760f4`，2026-12-30 信号），不能证明它有效**：有效已实现收益 0 条、有效评估 0 条、独立观测日仅 1 天、发表确认 0 条，9 条前瞻观测全部因退出日在未来而处于 `WAITING_FOR_EXIT`；研究库中亦无任何低波相关研究或实验。任何据此声称"低波有效"的表述都是没有证据支撑的。

> 引用：`get_forward_summary` @tc_3277de48dfa345；`get_forward_quality` @tc_2b0f461f71ec47；`get_forward_observations` @tc_0274d6be6afe4f；`find_related_research` @tc_d75de924331248；`search_research` @tc_fc57b05dae9b47；`get_pipeline_status` @tc_d52be95e8bd94e。全部 data_version=`dv_5d0a2d11d41b`，as_of=`2026-12-30`，data_mode=`FORWARD_PAPER`。

---
