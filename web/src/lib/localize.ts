// Localizes known backend-generated explanatory prose for the zh UI.
// Canonical codes/identifiers remain untouched; unknown strings pass through.
const ZH_MAP: Record<string, string> = {
  'industry aggregation uses current industry classification (not PIT)': '行业聚合使用当前行业分类（非 PIT 历史行业）',
  'cash drag and overnight/intraday splits are overlapping views and are reported separately from additive components': '现金拖累与隔夜/日内拆分为重叠视图，与可加分量分开列示',
  'first day under protocol; no prior close to decompose; residual equals daily PnL': '协议首日：无前收盘价可供分解；残差等于当日盈亏。',
  'No persisted per-factor rolling IC series artifact; yearly IC and monthly mean IC shown instead.': '无持久化逐因子滚动 IC 序列产物；改为展示年度 IC 与月度平均 IC。',
  'Linked paper registry entries by factor family theme; see Papers page for original vs QuantLab results (never conflated).': '按因子族主题关联论文注册条目；原始论文结果与 QuantLab 结果见论文页（绝不混同）。',
  'Exploratory long-only 5d forward returns; overlapping-horizon warning applies.': '探索性仅多头 5 日远期收益；存在重叠样本期警告。',
  'Detailed quantile table not available for this factor (not in 39-factor detailed library).': '该因子无详细分位数表（不在 39 因子详细库中）。',
  'Market-cap/industry neutralisation exposures are UNAVAILABLE (no historical PIT exposures); never backfilled.': '市值/行业中性化暴露不可用（无历史 PIT 暴露数据）；绝不用当前快照回填。',
  'Model-conditional cost sensitivity; not calibrated market impact capacity.': '模型条件成本敏感性；不代表经校准的市场冲击容量。',
  'Weekly cross-sectional signal correlation over 2016–2025.': '2016–2025 周度横截面信号相关性。',
  'Approximate incremental IC is derived from correlation matrix and IC vector; not a causal orthogonal Alpha.': '近似增量 IC 由相关矩阵与 IC 向量推导；并非因果正交 Alpha。',
  'No true prospective forward validation for this factor; historical exploration never counts as forward evidence.': '该因子尚无真实前瞻验证；历史探索绝不计为前瞻证据。',
  'monthly Rank IC at 5d horizon': '5 日持有期月度 Rank IC',
  'monthly series not available for this factor': '该因子暂无月度序列',
  'yearly': '年度',
  'monthly': '月度',
  // factor screening notes (static research artifact notes)
  'Exploratory screening over 2016–2025 already-viewed history; not confirmatory; BH-FDR q-values reported for transparency.': '基于 2016–2025 已查看历史的探索性筛选；非确证性；BH-FDR q 值仅为透明披露。',
  'Factors without persisted screening metrics are registered but not yet researched; never treated as validated.': '无持久化筛选指标的因子仅完成注册、尚未研究；绝不视为已验证。',
  // pipeline step names
  'Calendar Check': '交易日历检查', 'Data Availability': '数据可用性检查', 'Incremental Update': '增量数据更新',
  'Data Quality Audit': '数据质量审计', 'Corporate Actions': '公司行为处理', 'Apply Prior Frozen Orders': '应用前日冻结订单',
  'Simulate Executions': '模拟撮合执行', 'Update Positions': '更新持仓', 'Settle Trades': '成交结算',
  'Mark to Market': '盯市估值', 'Account Reconciliation': '账户对账', 'Evaluate Matured Forward Predictions': '评估到期前瞻预测',
  'Compute New Signals': '计算新信号', 'Freeze Next-Day Predictions': '冻结次日预测', 'Risk Analysis': '风险分析',
  'Daily Report': '每日报告', 'Archive State': '归档状态',
  'No NAV history yet: all paper accounts are PENDING_START (no orders/trades/returns generated).': '尚无净值历史：所有纸面账户处于 PENDING_START（未生成订单/成交/收益）。',
  'DEMO synthetic data · industry aggregation not PIT · cash drag / overnight-intraday are separate views': 'DEMO 合成数据 · 行业聚合非 PIT · 现金拖累/隔夜-日内为独立视图',
  'DEMO SYNTHETIC attribution — not real PnL decomposition': 'DEMO 合成归因——不是真实盈亏分解',
  'cash drag / overnight-intraday are separate views': '现金拖累与隔夜/日内为独立视图',
  'local simulation orders only; no broker/live orders': '仅本地模拟订单；无券商/实盘订单',
  'local simulation fill; no broker/live orders': '仅本地模拟成交；无券商/实盘订单',
  'actual simulated fills in the local paper broker model; never real broker fills': '本地模拟券商撮合模型中的模拟成交；绝非真实券商成交',
  'Screening is descriptive/exploratory over 2016-2025 (already viewed); not a confirmatory test.': '筛选是 2016–2025 已查看历史的描述性/探索性分析；不是确证性检验。',
  'Factor selection/direction/clustering for models is performed inside walk-forward training windows only.': '因子选择/方向/聚类仅在各 walk-forward 训练窗口内部完成。',
  'RankIC across factors uses weekly signal dates; q-values are BH-FDR across the registered library.': '跨因子 RankIC 使用周度信号日；q 值为注册因子库上的 BH-FDR 校正。',
  'Approximate incremental IC is derived from the cross-factor correlation matrix and IC vector; not a causal orthogonal Alpha.': '近似增量 IC 由跨因子相关矩阵与 IC 向量推导；并非因果正交 Alpha。',
  'Weekly cross-sectional signal correlation (2016–2025); not factor return correlation.': '周度横截面信号相关性（2016–2025）；不是因子收益相关性。',
  'No persisted per-factor realized-return series artifact; return correlation cannot be computed honestly without recomputation.': '无持久化逐因子已实现收益序列产物；不重新计算则无法诚实给出收益相关性。',
  'Top-N holdings overlap requires PIT holdings snapshots per factor; not persisted in the read-only artifacts.': 'Top-N 持仓重叠需要逐因子 PIT 持仓快照；只读产物中未持久化。',
  'Historical backtests are exploratory; layers are never merged. Compare warns when windows/definitions differ.': '历史回测为探索性；不同层级绝不合并。窗口/定义不同时对比会给出警告。',
  'EXPLORATORY historical research (2016–2025 viewed); never forward evidence': '探索性历史研究（2016–2025 已查看）；绝不构成前向证据',
  'Real forward observation ledger & forward paper accounts (read-only). No realized forward returns yet; simulated accounts are NOT forward evidence.': '真实前向观察账本与前向纸面账户（只读）。尚无已实现前向收益；模拟账户不是前向证据。',
  'HISTORICAL_REPLAY simulated paper accounts (phase7_60d / phase7_250d), shown on Paper Trading in HISTORICAL_REPLAY mode; never forward evidence.': 'HISTORICAL_REPLAY 模拟纸面账户（phase7_60d / phase7_250d），在历史回放模式的纸面交易中展示；绝不构成前向证据。',
  'All trials/failures are retained; budget usage is reported as recorded in the research ledger. 2016–2025 exploratory.': '所有尝试/失败均保留；预算使用按研究台账记录报告。2016–2025 为探索性。',
  'Original paper results (US/original market) and QuantLab A-share cross-market results are reported separately; cross-market tests are not original replication.': '原论文结果（美国/原始市场）与 QuantLab A 股跨市场结果分开报告；跨市场测试不是原论文复现。',
  'ST status history partial: SZSE covered, SH/BJ unknown in historical PIT universe.': 'ST 状态历史不完整：历史 PIT 股票池仅深市覆盖，沪市/北交所未知。',
  'Market-cap/industry PIT exposures unavailable; neutralisation not claimed.': '市值/行业 PIT 暴露不可用；不宣称已中性化。',
  'Float-share overlay for delisted SH/SZ is estimated (Tencent turnover-implied, never official).': '退市沪深股票的流通股本叠加数据为估算值（腾讯换手率推算，绝非官方数据）。',
  '2016–2025 history has been viewed in earlier phases; all research is exploratory.': '2016–2025 历史已在前期阶段查看；全部研究均为探索性。',
  'ST status history is available for SZSE only (SH/BJ unknown); never written as current status.': 'ST 状态历史仅深市可用（沪市/北交所未知）；绝不写入当前状态。',
  'Float shares: official history partial; Tencent turnover-implied estimates overlay for delisted SH/SZ is estimated, never official.': '流通股本：官方历史不完整；退市沪深股票使用腾讯换手率推算的估算叠加值，绝非官方数据。',
  'Limit prices / opening auction volume / calibrated impact are unavailable model gaps.': '历史涨跌停价格/集合竞价成交量/校准冲击成本为不可用模型缺口。',
  'validates the warehouse trade_calendar; performs no network fetch and invents no dates': '校验仓库 trade_calendar；不发起网络请求，也不虚构日期',
  'exchange close is NOT local publication time; warehouse availability is checked explicitly': '交易所收盘并非本地发布时间；系统显式检查仓库数据可用性',
  'local daily pipeline; read-only view': '本地每日流水线；只读视图',
  'configured retry plan; actual execution requires a scheduler/service': '已配置重试计划；实际执行需要调度器/服务',
  'Isolated restore drill evidence documented in docs/PHASE7_1_RESULTS.md (coordinator production drill); not re-run by the read-only web server.': '隔离恢复演练证据记录在 docs/PHASE7_1_RESULTS.md（协调器生产演练）；只读 Web 服务不会重新执行。',
  '2016–2025 data has been viewed in earlier phases: results are EXPLORATORY, not confirmatory.': '2016–2025 数据已在前期阶段查看：结果为探索性，并非确证性。',
  'No PIT market-cap/industry exposures: neutralisation unavailable.': '无 PIT 市值/行业暴露：无法中性化。',
  'ST history partial (SZ covered; SH/BJ unknown).': 'ST 历史不完整（深市覆盖；沪市/北交所未知）。',
  'Sample overlap: IC inference uses HAC / non-overlap / block bootstrap; overlapping horizons are not independent.': '样本重叠：IC 推断使用 HAC/非重叠/块自助法；重叠持有期并不独立。',
  'No per-factor true prospective forward validation records; 2016–2025 results are exploratory only.': '无逐因子真实前瞻验证记录；2016–2025 结果仅为探索性。',
  'Primary horizon 5d is the pre-configured research screening primary_horizon (factor_summary config); not selected by web UI.': '主持有期 5 日为研究筛选预配置的 primary_horizon（factor_summary 配置）；非 Web UI 选择。',
  'cost drag = one-way turnover x (buy + sell transaction cost rate); not a backtest': '成本拖累 = 单边换手 ×（买入+卖出交易成本率）；不是回测',
  'one_way = 1 - |prev ∩ curr| / max(|prev|, 1); deterministic tie-break by symbol': '单边换手 = 1 - |prev ∩ curr| / max(|prev|, 1)；按代码确定性打破并列',
  'exploratory screening status: no confirmed alpha': '探索性筛选状态：无已确认 Alpha',
  '2016-2025 viewed history': '2016–2025 已查看历史',
  'historical replay (simulated paper accounts; never forward evidence)': '历史回放（模拟纸面账户；绝不构成前向证据）',
  'PENDING_CONFIRMATION: no explicit primary_signal_id recorded; never defaults to the first Rank IC metric.': 'PENDING_CONFIRMATION：未记录显式 primary_signal_id；绝不默认取第一个 Rank IC 指标。',

  'EXPLORATORY_2016_2025 (already viewed; not confirmatory)': '探索性 2016–2025（已查看；非确证性）',
  'DEMO synthetic data': 'DEMO 合成数据',
  'industry aggregation not PIT': '行业聚合非 PIT',
  'All trials/failures are retained; budget usage is reported as recorded in the research ledger. 2016–2025 exploration is not confirmatory.': '所有尝试/失败均保留；预算使用按研究台账记录报告。2016–2025 探索性结果并非确证性。',
  'DEMO synthetic factor screening (not real research)': 'DEMO 合成因子筛选（非真实研究）',
  'Historical reference/reproduction validation run; still historical, never forward evidence': '历史参考/复现验证运行；仍属历史，绝不构成前向证据',
  'Historical reference/reproduction validation run; still historical, never forward evidence.': '历史参考/复现验证运行；仍属历史，绝不构成前向证据。',
  'DEMO synthetic comparison — cross-market tests are not original replication.': 'DEMO 合成对比——跨市场测试不是原论文复现。',
  'DEMO synthetic OHLCV — not real market data': 'DEMO 合成 OHLCV 行情——非真实市场数据',
  'DEMO synthetic evidence text: past winners earned +1.20% per month (synthetic).': 'DEMO 合成证据文本：过去赢家每月 +1.20%（合成）。',
  'Data versions differ across runs — results are NOT directly comparable.': '各运行的数据版本不同——结果不可直接比较。',
  'Cost model differs across runs — net returns are NOT directly comparable.': '各运行的成本模型不同——净收益不可直接比较。',
  'Runs span different experiment layers (exploratory vs validation).': '运行跨越不同实验层级（探索 vs 验证）。',
  'each series normalized to its first day = 1.0': '每条序列以其首日归一化为 1.0',
  'Historical backtests only. Never present as forward evidence or simulated paper account returns.': '仅为历史回测；绝不可作为前向证据或模拟纸面账户收益展示。',
  'Market Prices': '行情价格', 'Reference': '参考数据', 'Market Cap': '市值 / 股本',
  'Industry': '行业', 'Trading Status': '交易状态', 'Other': '其他',
  // scheduler doctor checks
  'system_timezone_is_asia_shanghai': '系统时区为 Asia/Shanghai',
  'writable_data_dir': '数据目录可写',
  'writable_artifacts_dir': '产物目录可写',
  'writable_scheduler_dir': '调度目录可写',
  'single_instance_lock_available': '单实例锁可用',
  'heartbeat_recent_lt_2h': '心跳在 2 小时内',
  'warehouse_datasets_present': '仓库数据集存在',
  'warehouse_data_fresh': '仓库数据新鲜',
  'paper_db_readable': '纸面数据库可读',
  'recent_run_not_stuck_running': '最近运行未卡在 running',
  'disk_free_gt_1gb': '磁盘可用空间 > 1GB',
  'python_version': 'Python 版本',
  'launchd_plist_installed': 'launchd plist 安装状态',
  // checkpoint status keys
  'done': '已完成', 'partial': '部分完成', 'pending': '待处理', 'failed': '失败', 'running': '运行中',
  'passed': '通过', 'passed_with_warnings': '通过（有警告）', 'validationFailed': '校验失败',
  // parity / data center static notes
  'Jobs recorded as running may be stale historical records; this read-only view never mutates job state.': '记录为 running 的任务可能是陈旧历史记录；本只读视图从不修改任务状态。',
  'Failure reasons are reported exactly as recorded by the updater/validator.': '失败原因按更新器/校验器原始记录展示（列表已整理为逗号分隔）。',
  'Aggregated from data/meta.sqlite provenance records (provided latency_s); excludes records without latency.': '聚合自 data/meta.sqlite 来源记录（latency_s）；不含无延迟记录。',
  // data quality / calendar notes
  'Calendar validation checks continuous trading dates, duplicate dates, and year-boundary continuity.': '交易日历校验检查交易日连续性、重复日期与跨年连续性。',
  'Values are transcribed from documented real isolated-copy parity runs; raw temporary result JSONs are not committed. Never interpreted as forward validation.': '数值转录自文档记录的真实隔离副本对等性运行；原始临时结果 JSON 未提交。绝不解释为前瞻验证。',
};

export function localizeKnown(text: unknown, lang: 'zh' | 'en'): string | null {
  if (text === null || text === undefined) return null;
  const s = String(text);
  if (lang !== 'zh') return s;
  return ZH_MAP[s] ?? s;
}

export function localizeKnownList(items: unknown, lang: 'zh' | 'en'): string[] {
  if (!Array.isArray(items)) return [];
  return items.map((x) => localizeKnown(x, lang) ?? '');
}

export function localizeReason(raw: unknown, lang: 'zh' | 'en'): string | null {
  if (raw === null || raw === undefined) return null;
  const s = String(raw).replace(/\[([^\]]*)\]/g, (m, inner) => {
    const parts = String(inner).split(',').map((x) => x.trim().replace(/^['"]|['"]$/g, '')).filter(Boolean);
    if (parts.length && parts.every((x) => /^[A-Za-z0-9_.-]+$/.test(x))) return parts.join(', ');
    return m;
  });
  if (lang !== 'zh') return s;
  let m = s.match(/^no (\w+) rows for (\d{4}-\d{2}-\d{2}); latest (\d{4}-\d{2}-\d{2})$/);
  if (m) return `${m[2]} 无 ${m[1]} 数据；最新日期为 ${m[3]}`;
  m = s.match(/^no (\w+) rows for (\d{4}-\d{2}-\d{2}); latest warehouse bar (\d{4}-\d{2}-\d{2}); publication window still open$/);
  if (m) return `${m[2]} 无 ${m[1]} 数据；仓库最新日期为 ${m[3]}；发布时间窗口仍开放`;
  m = s.match(/^required data not yet available for (\d{4}-\d{2}-\d{2}): (.+?); stock_latest=(\d{4}-\d{2}-\d{2}), index_latest=(\d{4}-\d{2}-\d{2})$/);
  if (m) return `${m[1]} 所需数据尚未可用：${m[2]}；stock 最新 ${m[3]}，index 最新 ${m[4]}`;
  m = s.match(/^calendar contains (\d{4}-\d{2}-\d{2}); horizon (\d+) calendar days past target$/);
  if (m) return `交易日历已包含 ${m[1]}；距目标已超出 ${m[2]} 个自然日`;
  if (s === 'validates the warehouse trade_calendar; performs no network fetch and invents no dates') return '校验仓库 trade_calendar；不发起网络请求，也不虚构日期';
  if (s === 'exchange close is NOT local publication time; warehouse availability is checked explicitly') return '交易所收盘并非本地发布时间；系统显式检查仓库数据可用性';
  if (s === 'local daily pipeline; read-only view') return '本地每日流水线；只读视图';
  if (s === 'configured retry plan; actual execution requires a scheduler/service') return '已配置重试计划；实际执行需要调度器/服务';
  const dem = s.match(/^ex-date (\d{4}-\d{2}-\d{2}) dividend symbols missing adj_factor: (.+)$/);
  if (dem) { const n = dem[2].split(',').filter((x) => x.trim()).length; return `除权日 ${dem[1]} 有 ${n} 只分红股票缺少复权因子（adj_factor）：${dem[2]}`; }
  if (/no .*rows.*expected trading date/i.test(s)) return '预期交易日暂无数据；最新日期更早（等待数据源发布）';
  if (/waiting for provider/i.test(s)) return '等待数据源发布当日数据（尚未到达发布时间截止）';
  return ZH_MAP[s] ?? s;
}
