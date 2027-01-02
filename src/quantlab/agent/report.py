"""Self-contained offline research report (HTML / Markdown / JSON), 26 sections.

No external CDN, no remote fonts/scripts.  Regeneration from the same
study summary JSON is byte-identical (deterministic key ordering, fixed
formatting, no wall-clock timestamps inside the report).
"""

from __future__ import annotations

import html
import json
import math
from pathlib import Path
from typing import Any

SECTIONS = [
    ("1", "Executive Summary"),
    ("2", "Research Question"),
    ("3", "Hypotheses"),
    ("4", "Data Quality"),
    ("5", "Universe"),
    ("6", "Experiment Design"),
    ("7", "Benchmark Validity"),
    ("8", "Factor Analysis"),
    ("9", "NAV"),
    ("10", "Excess Return"),
    ("11", "Max Drawdown"),
    ("12", "Yearly Return Heatmap"),
    ("13", "Rolling Sharpe"),
    ("14", "Style Exposure"),
    ("15", "Industry Exposure"),
    ("16", "Trading Cost"),
    ("17", "Capacity"),
    ("18", "Attribution"),
    ("19", "Robustness"),
    ("20", "Statistical Significance"),
    ("21", "Failed Experiments"),
    ("22", "Independent Review"),
    ("23", "Conclusion"),
    ("24", "Known Limitations"),
    ("25", "Next Directions"),
    ("26", "Reproduce Commands"),
]


def _clean(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(k): _clean(v) for k, v in sorted(obj.items(), key=lambda kv: str(kv[0]))}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj


def _pct(v: Any, digits: int = 2) -> str:
    if v is None or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        return "—"
    return f"{float(v) * 100:.{digits}f}%"


def _num(v: Any, digits: int = 3) -> str:
    if v is None or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
        return "—"
    return f"{float(v):.{digits}f}"


def _esc(x: Any) -> str:
    return html.escape(str(x if x is not None else ""))


def _table(rows: list[list[Any]], headers: list[str] | None = None, *, cls: str = "data") -> str:
    if not rows and not headers:
        return "<p class='muted'>No data.</p>"
    out = [f"<table class='{cls}'>"]
    if headers:
        out.append("<thead><tr>" + "".join(f"<th>{_esc(h)}</th>" for h in headers) + "</tr></thead>")
    out.append("<tbody>")
    for r in rows:
        out.append("<tr>" + "".join(f"<td>{_fmt_cell(c)}</td>" for c in r) + "</tr>")
    out.append("</tbody></table>")
    return "\n".join(out)


def _fmt_cell(c: Any) -> str:
    if isinstance(c, (dict, list)):
        return f"<code>{_esc(json.dumps(_clean(c), ensure_ascii=False, sort_keys=True))}</code>"
    return _esc(c)


def _pre_json(obj: Any) -> str:
    return "<pre class='json'>" + _esc(json.dumps(_clean(obj), ensure_ascii=False, indent=2, sort_keys=True)) + "</pre>"


def _line_chart(series: dict[str, list[float]], labels: list[str] | None = None, *, height: int = 240, width: int = 760, title: str = "") -> str:
    """Pure inline SVG line chart (no JS required, deterministic)."""
    paths = []
    vals = []
    for _name, arr in series.items():
        for v in arr:
            if isinstance(v, (int, float)) and math.isfinite(float(v)):
                vals.append(float(v))
    if not vals:
        return "<p class='muted'>No chart data.</p>"
    vmin, vmax = min(vals), max(vals)
    if vmax == vmin:
        vmax = vmin + 1.0
    n = max(len(arr) for arr in series.values()) if series else 0
    colors = ["#2563eb", "#dc2626", "#16a34a", "#9333ea", "#ea580c", "#0891b2", "#64748b"]
    for i, (name, arr) in enumerate(series.items()):
        pts = []
        for j, v in enumerate(arr):
            if not isinstance(v, (int, float)) or not math.isfinite(float(v)):
                continue
            x = 40 + (width - 60) * (j / max(n - 1, 1))
            y = 20 + (height - 50) * (1 - (float(v) - vmin) / (vmax - vmin))
            pts.append(f"{x:.2f},{y:.2f}")
        if pts:
            paths.append(
                f"<polyline fill='none' stroke='{colors[i % len(colors)]}' stroke-width='1.6' points='{' '.join(pts)}'/>"
            )
            paths.append(
                f"<text x='{width - 130}' y='{18 + 16 * i}' fill='{colors[i % len(colors)]}' font-size='11'>{_esc(name)}</text>"
            )
    axis = (
        f"<text x='4' y='24' font-size='10' fill='#555'>{_esc(f'{vmax:.3f}')}</text>"
        f"<text x='4' y='{height - 24}' font-size='10' fill='#555'>{_esc(f'{vmin:.3f}')}</text>"
        f"<line x1='40' y1='20' x2='40' y2='{height - 30}' stroke='#cbd5e1'/>"
        f"<line x1='40' y1='{height - 30}' x2='{width - 20}' y2='{height - 30}' stroke='#cbd5e1'/>"
    )
    return (
        f"<figure><figcaption>{_esc(title)}</figcaption>"
        f"<svg viewBox='0 0 {width} {height}' width='100%' height='{height}' role='img'>"
        + axis + "".join(paths)
        + "</svg></figure>"
    )


def _heatmap(yearly_by_model: dict[str, dict[str, float]]) -> str:
    if not yearly_by_model:
        return "<p class='muted'>No yearly returns.</p>"
    years = sorted({y for d in yearly_by_model.values() for y in d})
    rows = []
    for model in sorted(yearly_by_model):
        row = [model]
        for y in years:
            v = yearly_by_model[model].get(y)
            if v is None:
                row.append("—")
            else:
                pct = v * 100
                if pct > 0:
                    shade = f"background: rgba(22,163,74,{min(0.15 + abs(pct) / 100, 0.75):.2f})"
                elif pct < 0:
                    shade = f"background: rgba(220,38,38,{min(0.15 + abs(pct) / 100, 0.75):.2f})"
                else:
                    shade = ""
                row.append(f"<span style='{shade};padding:2px 4px;border-radius:3px'>{pct:.1f}%</span>")
        rows.append(row)
    out = ["<table class='data heatmap'><thead><tr><th>Model</th>" + "".join(f"<th>{y}</th>" for y in years) + "</tr></thead><tbody>"]
    for r in rows:
        out.append("<tr><td>" + _esc(r[0]) + "</td>" + "".join(f"<td>{c}</td>" for c in r[1:]) + "</tr>")
    out.append("</tbody></table>")
    return "\n".join(out)


def _section_body(sec_id: str, payload: dict[str, Any]) -> str:
    g = payload.get
    if sec_id == "1":
        parts = []
        if g("executive_summary"):
            parts.append(f"<p>{_esc(g('executive_summary'))}</p>")
        if payload.get("headline_metrics"):
            parts.append(_table([[k, _num(v, 4) if isinstance(v, (int, float)) else _fmt_cell(v)] for k, v in sorted(payload["headline_metrics"].items())], ["Metric", "Value"]))
        if payload.get("quality_gate"):
            qg = payload["quality_gate"]
            parts.append(f"<p><b>Quality gate</b>: {_esc(qg.get('overall_status'))} · formal_alpha_allowed={_esc(qg.get('formal_alpha_allowed'))} · failed={_esc(qg.get('failed_checks'))}</p>")
        if payload.get("review"):
            parts.append(f"<p><b>Independent review</b>: {_esc(payload['review'].get('status'))} · verdict={_esc(payload['review'].get('verdict'))}</p>")
        return "\n".join(parts) or "<p class='muted'>No summary.</p>"
    if sec_id == "2":
        return f"<p><b>Research question:</b> {_esc(g('research_question'))}</p><p><b>Research stage:</b> {_esc(g('research_stage'))}</p>"
    if sec_id == "3":
        hyps = payload.get("hypotheses") or g("hypothesis")
        return _table([[k, v] for k, v in (hyps.items() if isinstance(hyps, dict) else enumerate(hyps or []))], ["Hypothesis", "Statement"]) if hyps else "<p class='muted'>No hypotheses.</p>"
    if sec_id == "4":
        dq = g("data_quality") or {}
        parts = [_table([[k, _fmt_cell(v)] for k, v in sorted(dq.items())], ["Item", "Value"])]
        if payload.get("data_version"):
            parts.append(f"<p>Data version: <code>{_esc(payload['data_version'])}</code></p>")
        return "\n".join(parts)
    if sec_id == "5":
        univ = g("universe") or {}
        return _table([[k, _fmt_cell(v)] for k, v in sorted(univ.items())], ["Item", "Value"])
    if sec_id == "6":
        exp = g("experiment_design") or {}
        return _table([[k, _fmt_cell(v)] for k, v in sorted(exp.items())], ["Item", "Detail"])
    if sec_id == "7":
        bv = g("benchmark_validity") or {}
        return _pre_json(bv)
    if sec_id == "8":
        fa = g("factor_analysis") or {}
        parts = []
        if fa.get("rank_ic_table"):
            rows = [[k, _num(v.get("mean_rank_ic"), 4), _num(v.get("icir_weekly"), 3), _num(v.get("hac_t"), 2), _num(v.get("hac_p_approx"), 4), _num(v.get("positive_rate"), 3), v.get("n_dates")] for k, v in sorted(fa["rank_ic_table"].items())]
            parts.append("<h4>Rank IC (weekly)</h4>" + _table(rows, ["Factor", "Mean RankIC", "ICIR", "HAC t", "p", "Positive rate", "Dates"]))
        if fa.get("quantiles"):
            for k, q in sorted(fa["quantiles"].items()):
                parts.append(f"<h4>Quantiles — {_esc(k)}</h4>")
                mean_vals = q.get("group_mean_period_return")
                if mean_vals is None:
                    mean_vals = q.get("group_mean_weekly_return", [])
                rows = [[i + 1, _num(v, 5), _pct(c, 2), _num(a, 4), _num(s, 3), _pct(m, 2)] for i, (v, c, a, s, m) in enumerate(zip(mean_vals, q.get("group_cumulative_theoretical_return", []), q.get("group_annualized_return", []), q.get("group_sharpe", []), q.get("group_max_drawdown", []), strict=False))]
                parts.append(_table(rows, ["Group", "Mean period", "Cum (theo)", "Ann", "Sharpe", "MDD"]))
                parts.append(f"<p class='muted'>Monotonicity Spearman: {_esc(_num(q.get('monotonicity_spearman_mean'), 3))}; group1-minus-last HAC t: {_esc(_num((q.get('group_1_minus_last') or {}).get('hac_t'), 2))}</p>")
                if q.get("note"):
                    parts.append(f"<p class='muted'>{_esc(str(q.get('note')))}</p>")
                if q.get("overlap_warning"):
                    parts.append(f"<p class='muted'><strong>Warning:</strong> {_esc(str(q.get('overlap_warning')))}</p>")
        if fa.get("double_sort"):
            ds = fa["double_sort"]
            parts.append("<h4>Double sort (low-amount × small-cap)</h4>" + _pre_json(ds))
        return "\n".join(parts) or _pre_json(fa)
    if sec_id == "9":
        nav = g("nav_series") or {}
        parts = []
        if nav.get("dates") and nav.get("series"):
            parts.append(_line_chart(nav["series"], title="NAV (normalized)"))
        if nav.get("table"):
            parts.append(_table(nav["table"]["rows"], nav["table"].get("headers")))
        return "\n".join(parts) or "<p class='muted'>No NAV series.</p>"
    if sec_id == "10":
        ex = g("excess_return") or {}
        parts = []
        if ex.get("table"):
            parts.append(_table(ex["table"]["rows"], ex["table"].get("headers")))
        if ex.get("definition"):
            parts.append(f"<p class='muted'><b>Definition:</b> {_esc(str(ex.get('definition')))}</p>")
        if ex.get("series") and ex.get("dates"):
            parts.append(_line_chart(ex["series"], title="Excess return vs benchmark"))
        return "\n".join(parts) or _pre_json(ex)
    if sec_id == "11":
        dd = g("max_drawdown") or {}
        return _table([[k, _fmt_cell(v)] for k, v in sorted(dd.items())], ["Item", "Value"]) if isinstance(dd, dict) else _pre_json(dd)
    if sec_id == "12":
        return _heatmap(g("yearly_returns") or {})
    if sec_id == "13":
        rs = g("rolling_sharpe") or {}
        parts = []
        for k, v in sorted(rs.items()):
            if isinstance(v, dict):
                parts.append(f"<h4>{_esc(k)}</h4>" + _table([[kk, _num(vv, 4) if isinstance(vv, (int, float)) else _fmt_cell(vv)] for kk, vv in sorted(v.items())], ["Item", "Value"]))
        return "\n".join(parts) or _pre_json(rs)
    if sec_id == "14":
        se = g("style_exposure") or {}
        return _table([[k, _fmt_cell(v)] for k, v in sorted(se.items())], ["Item", "Value"]) if isinstance(se, dict) else _pre_json(se)
    if sec_id == "15":
        ie = g("industry_exposure") or {}
        return _pre_json(ie)
    if sec_id == "16":
        tc = g("trading_cost") or {}
        return _pre_json(tc)
    if sec_id == "17":
        cp = g("capacity") or {}
        return _pre_json(cp)
    if sec_id == "18":
        at = g("attribution") or {}
        return _pre_json(at)
    if sec_id == "19":
        rb = g("robustness") or {}
        if isinstance(rb, dict) and rb.get("table"):
            parts = [_table(rb["table"]["rows"], rb["table"].get("headers"))]
            rest = {k: v for k, v in rb.items() if k != "table"}
            if rest:
                parts.append(_pre_json(rest))
            return "\n".join(parts)
        return _pre_json(rb)
    if sec_id == "20":
        ss = g("statistical_significance") or {}
        return _pre_json(ss)
    if sec_id == "21":
        fe = g("failed_experiments") or []
        rows = [[k, v] for k, v in (fe.items() if isinstance(fe, dict) else enumerate(fe))]
        return _table(rows, ["Experiment", "Outcome / reason"]) if rows else "<p>No failed experiments recorded in this study.</p>"
    if sec_id == "22":
        rv = g("independent_review") or {}
        return _pre_json(rv)
    if sec_id == "23":
        parts = []
        if g("conclusion"):
            parts.append(f"<p>{_esc(g('conclusion'))}</p>")
        if payload.get("answers"):
            parts.append(_table([[k, v] for k, v in sorted(payload["answers"].items())], ["Question", "Answer"]))
        return "\n".join(parts) or "<p class='muted'>No conclusion.</p>"
    if sec_id == "24":
        lim = g("known_limitations") or []
        if isinstance(lim, dict):
            lim = [f"{k}: {v}" for k, v in sorted(lim.items())]
        return "<ul>" + "".join(f"<li>{_esc(x)}</li>" for x in lim) + "</ul>" if lim else "<p class='muted'>None listed.</p>"
    if sec_id == "25":
        nd = g("next_directions") or []
        if isinstance(nd, dict):
            nd = [f"{k}: {v}" for k, v in sorted(nd.items())]
        return "<ul>" + "".join(f"<li>{_esc(x)}</li>" for x in nd) + "</ul>" if nd else "<p class='muted'>None listed.</p>"
    if sec_id == "26":
        cmds = g("reproduce_commands") or []
        if isinstance(cmds, str):
            cmds = [cmds]
        return "<pre class='cmds'>" + _esc("\n".join(str(x) for x in cmds)) + "</pre>"
    return ""


CSS = """
:root{--fg:#0f172a;--muted:#64748b;--bg:#ffffff;--card:#f8fafc;--line:#e2e8f0;--accent:#1d4ed8}
*{box-sizing:border-box}
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB",sans-serif;color:var(--fg);background:var(--bg);line-height:1.5}
header{background:#0f172a;color:#fff;padding:24px 32px}
header h1{margin:0 0 6px;font-size:24px}
header .meta{font-size:13px;opacity:.85}
main{max-width:1180px;margin:0 auto;padding:20px 28px 60px}
nav.toc{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:14px 18px;margin-bottom:20px;column-count:3;font-size:13px}
nav.toc a{color:var(--accent);text-decoration:none;display:block;padding:1px 0}
section{border-top:1px solid var(--line);padding:16px 0;break-inside:avoid}
section h2{font-size:18px;margin:0 0 10px}
section h4{margin:14px 0 6px;font-size:14px}
table.data{border-collapse:collapse;width:100%;font-size:12.5px;margin:8px 0}
table.data th,table.data td{border:1px solid var(--line);padding:5px 7px;text-align:left;vertical-align:top}
table.data th{background:var(--card)}
pre.json,pre.cmds{background:#0f172a;color:#e2e8f0;padding:12px;border-radius:6px;overflow:auto;font-size:11.5px;max-height:420px}
.muted{color:var(--muted)}
figure{margin:10px 0}
figcaption{font-size:12px;color:var(--muted)}
.badge{display:inline-block;padding:2px 8px;border-radius:10px;background:#1d4ed8;color:#fff;font-size:12px}
"""


def build_report_payload(study_summary: dict[str, Any]) -> dict[str, Any]:
    """Normalize arbitrary study summary into the 26-section report payload."""
    p = dict(study_summary)
    p.setdefault("hypotheses", p.get("plan", {}).get("hypothesis") if isinstance(p.get("plan"), dict) else None)
    p.setdefault("research_question", (p.get("plan") or {}).get("research_question") if isinstance(p.get("plan"), dict) else None)
    p.setdefault("research_stage", (p.get("plan") or {}).get("research_stage") if isinstance(p.get("plan"), dict) else None)
    p.setdefault("known_limitations", (p.get("plan") or {}).get("known_limitations") if isinstance(p.get("plan"), dict) else [])
    return _clean(p)


def render_html(payload: dict[str, Any]) -> str:
    p = build_report_payload(payload)
    title = str(p.get("title") or p.get("research_id") or "Research Report")
    meta_bits = [
        f"research_id: {p.get('research_id', '')}",
        f"version: {p.get('version', '')}",
        f"stage: {p.get('research_stage', '')}",
        f"data_version: {p.get('data_version', '')}",
        f"plan_hash: {p.get('plan_hash', '')}",
    ]
    toc = "".join(f"<a href='#sec-{sid}'>{sid}. {_esc(name)}</a>" for sid, name in SECTIONS)
    secs = []
    for sid, name in SECTIONS:
        body = _section_body(sid, p)
        secs.append(f"<section id='sec-{sid}'><h2>{sid}. {_esc(name)}</h2>{body}</section>")
    embedded = json.dumps(_clean(p), ensure_ascii=False, sort_keys=True, separators=(",", ":")).replace("</", "<\\/")
    return (
        "<!DOCTYPE html>\n<html lang='en'><head><meta charset='utf-8'>"
        f"<meta name='viewport' content='width=device-width, initial-scale=1'><title>{_esc(title)}</title>"
        f"<style>{CSS}</style></head><body>"
        f"<header><h1>{_esc(title)}</h1><div class='meta'>{_esc(' · '.join(meta_bits))}</div></header>"
        f"<main><nav class='toc'>{toc}</nav>{''.join(secs)}"
        f"<script type='application/json' id='research-payload'>{embedded}</script>"
        "</main></body></html>\n"
    )


def _md_table(rows: list[Any], headers: list[str] | None = None) -> str:
    out = []
    if headers:
        out.append("| " + " | ".join(str(h).replace("|", "\\|") for h in headers) + " |")
        out.append("|" + "|".join("---" for _ in headers) + "|")
    for r in rows:
        cells = r if isinstance(r, (list, tuple)) else [r]
        out.append("| " + " | ".join(str(_clean(c)).replace("|", "\\|").replace("\n", " ") for c in cells) + " |")
    return "\n".join(out)


def render_markdown(payload: dict[str, Any]) -> str:
    p = build_report_payload(payload)
    title = str(p.get("title") or p.get("research_id") or "Research Report")
    lines = [
        f"# {title}",
        "",
        f"- research_id: `{p.get('research_id', '')}`",
        f"- version: `{p.get('version', '')}`",
        f"- research_stage: `{p.get('research_stage', '')}`",
        f"- data_version: `{p.get('data_version', '')}`",
        f"- plan_hash: `{p.get('plan_hash', '')}`",
        "",
    ]
    for sid, name in SECTIONS:
        lines.append(f"## {sid}. {name}")
        lines.append("")
        raw = _section_body(sid, p)
        # reuse text by stripping html tags crudely
        import re

        text = re.sub(r"<br\s*/?>", "\n", raw)
        text = re.sub(r"</(tr|p|li|h4|h2|table|pre)>", "\n", text)
        text = re.sub(r"<(td|th)>", " | ", text)
        text = re.sub(r"<[^>]+>", "", text)
        text = html.unescape(text)
        lines.append(text.strip() or "(No data.)")
        lines.append("")
    return "\n".join(lines) + "\n"


def write_report(payload: dict[str, Any], out_dir: Path | str) -> dict[str, Any]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    clean_payload = _clean(build_report_payload(payload))
    html_text = render_html(clean_payload)
    md_text = render_markdown(clean_payload)
    json_text = json.dumps(clean_payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    paths = {
        "html": out / "report.html",
        "markdown": out / "report.md",
        "json": out / "report.json",
    }
    paths["html"].write_text(html_text, encoding="utf-8")
    paths["markdown"].write_text(md_text, encoding="utf-8")
    paths["json"].write_text(json_text, encoding="utf-8")
    return {
        "artifacts": {k: str(v) for k, v in paths.items()},
        "sections": [f"{sid}. {name}" for sid, name in SECTIONS],
        "n_sections": len(SECTIONS),
        "bytes": {k: v.stat().st_size for k, v in paths.items()},
    }
