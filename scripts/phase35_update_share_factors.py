"""Recompute share-reference factor cache/screening/audit after deterministic tie-break fix."""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

import numpy as np
import polars as pl

from quantlab.alpha.weighting import _rank01
from quantlab.data.remediation import load_overlay
from quantlab.experiments.phase35_alpha_pipeline import CACHE_DIR
from quantlab.storage.store import DataStore, Settings
from quantlab.validation.bias_audit import BiasAuditEngine, bh_fdr

ART = Path("/Users/zhiyutian/quantlab/artifacts")
DATA = Path("/Users/zhiyutian/quantlab/data")
RES = ART / "research" / "phase3_5"
AFFECTED = [
    "market_cap", "log_market_cap", "float_market_cap", "log_float_market_cap",
    "float_ratio", "restricted_ratio", "share_change_60d",
]


def main() -> None:
    store = DataStore(Settings(data_dir=DATA, artifacts_dir=ART))
    overlay = load_overlay(RES / "remediation" / "float_shares_remediated.parquet")
    tmp = Path(tempfile.mkdtemp(prefix="p35_update_"))
    from quantlab.experiments.phase35_screening import run_factor_screening

    res = run_factor_screening(
        store,
        out_dir=tmp,
        overlay=overlay,
        factor_ids=AFFECTED,
        force=True,
        run_bias_audit=False,
        save_weekly_matrices=True,
    )
    main_json = RES / "factor_screening.json"
    data = json.loads(main_json.read_text(encoding="utf-8"))
    fm = data["factor_metrics"]
    for fid in AFFECTED:
        src_npy = tmp / "factor_cache" / f"{fid}.npy"
        if src_npy.exists():
            shutil.copyfile(src_npy, CACHE_DIR / f"{fid}.npy")
        new = (res.get("factor_metrics") or {}).get(fid)
        if new:
            old_reasons = fm.get(fid, {}).get("reasons")
            new["bias_audit_overall"] = fm.get(fid, {}).get("bias_audit_overall")
            new["eligible_for_formal_alpha"] = fm.get(fid, {}).get("eligible_for_formal_alpha")
            new["barred_reasons"] = fm.get(fid, {}).get("barred_reasons")
            new["bias_checks"] = fm.get(fid, {}).get("bias_checks")
            new["severely_biased"] = fm.get(fid, {}).get("severely_biased")
            new["reasons"] = new.get("reasons") or old_reasons or []
            fm[fid] = new
    # recompute BH-FDR across all factors using merged p-values
    all_ids = sorted(fm.keys())
    pvals = [fm[f].get("rank_ic_hac_p") for f in all_ids]
    qvals = bh_fdr(pvals)
    for f, q in zip(all_ids, qvals, strict=True):
        fm[f]["q_value_bh_5d"] = q
        # refresh fdr reason
        fm[f]["reasons"] = [r for r in (fm[f].get("reasons") or []) if not str(r).startswith("fdr_q:")]
        if q is not None and q > 0.10:
            fm[f]["reasons"].append(f"fdr_q:{q:.3f}>0.10")
            if fm[f].get("status") == "valid":
                fm[f]["status"] = "warning"
        elif fm[f].get("status") == "warning" and not [r for r in fm[f]["reasons"] if not str(r).startswith("fdr_q:")]:
            fm[f]["status"] = "valid"
    # audit affected factors with proper library q
    engine = BiasAuditEngine(store, overlay=overlay, use_remediation=False, cache_factors=False)
    audit_path = RES / "factor_bias_audit.json"
    audit_all = json.loads(audit_path.read_text(encoding="utf-8")) if audit_path.exists() else {"factor_audits": {}}
    fa = audit_all.setdefault("factor_audits", {})
    for fid in AFFECTED:
        r = fm.get(fid) or {}
        icr = {
            "rank_ic_mean": r.get("mean_rank_ic_5d"),
            "rank_ic_hac_t": r.get("rank_ic_hac_t"),
            "rank_ic_hac_p": r.get("rank_ic_hac_p"),
            "n_dates": r.get("n_ic_dates"),
            "horizon_days": 5,
        }
        ar = engine.audit_factor(
            fid, ic=icr, q_value=r.get("q_value_bh_5d"), p_value=r.get("rank_ic_hac_p"),
            library_size=len(all_ids), run_lookahead=True, cache=False,
        )
        fa[fid] = ar
        fm[fid]["bias_audit_overall"] = ar.get("overall_level")
        fm[fid]["eligible_for_formal_alpha"] = ar.get("eligible_for_formal_alpha")
        fm[fid]["barred_reasons"] = ar.get("barred_reasons")
        fm[fid]["bias_checks"] = {b: (c or {}).get("level") for b, c in (ar.get("checks") or {}).items()}
        fm[fid]["severely_biased"] = ar.get("severely_biased")
        print("audited", fid, ar.get("overall_level"), ar.get("barred_reasons"), flush=True)
    # refresh audit summary
    barred = sorted(f for f, ar in fa.items() if not ar.get("eligible_for_formal_alpha", False))
    counts: dict[str, int] = {}
    for _f, ar in fa.items():
        lvl = str(ar.get("overall_level"))
        counts[lvl] = counts.get(lvl, 0) + 1
    audit_all["level_counts"] = counts
    audit_all["n_factors_audited"] = len(fa)
    audit_all["n_barred_from_formal_alpha"] = len(barred)
    audit_all["barred_factors"] = barred
    audit_path.write_text(json.dumps(audit_all, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    data["bias_audit"] = {
        "level_counts": counts,
        "n_factors_audited": len(fa),
        "n_barred_from_formal_alpha": len(barred),
        "barred_factors": barred,
        "universe_overall_level": (audit_all.get("universe") or {}).get("overall_level"),
    }
    valid_count = sum(1 for f in all_ids if fm[f].get("status") == "valid")
    data["n_factors_valid_screening"] = valid_count
    # recompute correlation matrix across all cached weekly factors
    cached = sorted(p.stem for p in CACHE_DIR.glob("*.npy") if p.stem != "symbols")
    idx = json.loads((CACHE_DIR / "index.json").read_text(encoding="utf-8"))
    rows = np.asarray(idx["rows"], dtype=np.int64)
    from quantlab.experiments.phase35_alpha_pipeline import load_panel_for_phase35

    panel = load_panel_for_phase35(store, progress=print)
    elig_w = panel.eligibility(st_source="legacy")[rows]
    n_s = len(panel.symbols)
    n_w = len(rows)
    acc = np.zeros((len(cached), len(cached)), dtype=np.float64)
    cnt = 0
    step = max(1, n_w // 128)
    mats = {f: np.load(CACHE_DIR / f"{f}.npy") for f in cached}
    for wi in range(0, n_w, step):
        Z = np.zeros((len(cached), n_s), dtype=np.float64)
        for j, f in enumerate(cached):
            rowvals = mats[f][wi]
            ok = elig_w[wi] & np.isfinite(rowvals)
            if ok.sum() >= 30:
                z = np.zeros(n_s)
                rv = _rank01(rowvals[ok].astype(np.float64))
                if np.std(rv) > 0:
                    z[ok] = (rv - rv.mean()) / rv.std()
                Z[j] = z
        acc += (Z @ Z.T) / n_s
        cnt += 1
    corr = acc / max(cnt, 1)
    np.fill_diagonal(corr, 1.0)
    corr = np.clip(corr, -1.0, 1.0)
    high, opp = [], []
    for i in range(len(cached)):
        for j in range(i + 1, len(cached)):
            c = corr[i, j]
            if not np.isfinite(c):
                continue
            if c >= 0.90:
                high.append({"a": cached[i], "b": cached[j], "corr": float(c)})
            if c <= -0.90:
                opp.append({"a": cached[i], "b": cached[j], "corr": float(c)})
    data["correlation"] = {"factors": cached, "matrix": corr.tolist()}
    data["duplicates"]["high_corr_pairs_0.90"] = high
    data["duplicates"]["opposite_equivalent_pairs_-0.90"] = opp
    main_json.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    pl.DataFrame(list(fm.values()), infer_schema_length=None).write_parquet(RES / "factor_metrics.parquet")
    pl.DataFrame({"factor": cached, **{f: corr[i] for i, f in enumerate(cached)}}).write_parquet(RES / "factor_correlation.parquet")
    shutil.rmtree(tmp, ignore_errors=True)
    print("updated affected factors", AFFECTED, "valid", valid_count, "audit", counts, "barred", barred, flush=True)


if __name__ == "__main__":
    main()
