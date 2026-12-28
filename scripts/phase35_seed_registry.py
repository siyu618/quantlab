"""Seed the local Phase 3.5 Model Registry from saved experiment artifacts.

Status is assigned explicitly and never auto-promoted from metrics; historical
exploratory models stay `experimental`, the pre-remediation biased reference is
`rejected`, and frozen shadow candidates are registered as `shadow` (no true
prospective validation yet).
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
from pathlib import Path

from quantlab.experiments.fingerprint import compute_implementation_fingerprint
from quantlab.models.registry import ModelRecord, ModelRegistry, ModelRegistryError
from quantlab.storage.store import DataStore, Settings

ART = Path("/Users/zhiyutian/quantlab/artifacts")
DATA = Path("/Users/zhiyutian/quantlab/data")
EXP = ART / "experiments" / "phase3_5"
RES = ART / "research" / "phase3_5"


def _clean(x):
    if isinstance(x, float):
        return x if x == x else None
    if isinstance(x, dict):
        return {str(k): _clean(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_clean(v) for v in x]
    return x


def main() -> None:
    store = DataStore(Settings(data_dir=DATA, artifacts_dir=ART))
    data_version = store.compute_data_version(record=False)
    fp = compute_implementation_fingerprint().metadata
    reg = ModelRegistry(ART)
    rows: dict[str, dict] = {}
    for name in ("group_a", "group_b", "group_c", "group_d", "group_e"):
        p = EXP / "matrix" / f"{name}.json"
        if p.exists():
            d = json.loads(p.read_text(encoding="utf-8"))
            for r in d.get("rows", []):
                if r.get("run_id") and not r.get("error"):
                    rows[str(r["run_id"])] = r
    # fallback: individual run artifacts
    runs_dir = EXP / "matrix" / "runs"
    if runs_dir.exists():
        for p in sorted(runs_dir.glob("*.json")):
            d = json.loads(p.read_text(encoding="utf-8"))
            if d.get("run_id") and not d.get("error") and d["run_id"] not in rows:
                rows[str(d["run_id"])] = d
    screening = {}
    if (RES / "factor_screening.json").exists():
        screening = json.loads((RES / "factor_screening.json").read_text(encoding="utf-8"))
    fm = screening.get("factor_metrics") or {}
    attr = {}
    if (EXP / "attribution" / "attribution.json").exists():
        attr = json.loads((EXP / "attribution" / "attribution.json").read_text(encoding="utf-8")).get("models") or {}
    wf_dir = EXP / "matrix" / "walkforward"
    wf_cache: dict[str, dict] = {}
    if wf_dir.exists():
        for p in sorted(wf_dir.glob("*.json")):
            if not p.name.startswith("selection"):
                with contextlib.suppress(Exception):
                    wf_cache[p.stem] = json.loads(p.read_text(encoding="utf-8"))
    n_ok = 0
    for rid, r in sorted(rows.items()):
        grp = str(r.get("group") or "")
        m = r.get("metrics") or {}
        model_type = {
            "A": "benchmark",
            "B": "single_factor",
            "C": "multi_factor_alpha",
            "D": "ml_alpha",
            "E": "portfolio_optimization",
        }.get(grp, "strategy")
        if grp == "C":
            algorithm = str(r.get("combiner") or rid)
        elif grp == "D":
            algorithm = str(r.get("algorithm") or rid)
        elif grp == "E":
            algorithm = str(r.get("method") or rid)
        else:
            algorithm = str(r.get("strategy") or rid)
        selected: list[str] = []
        fweights: dict[str, float] = {}
        train_start = train_end = valid_start = valid_end = None
        wf = wf_cache.get(rid)
        if wf and wf.get("windows"):
            last = wf["windows"][-1]
            selected = list(last.get("selected_factors") or [])
            fweights = {str(k): float(v) for k, v in (last.get("weights") or {}).items()}
            sp = last.get("split") or {}
            train_start, train_end = sp.get("train_start"), sp.get("train_end")
            valid_start, valid_end = sp.get("valid_start"), sp.get("valid_end")
        elif grp in ("A", "B"):
            train_start, train_end = "2016-01-01", "2025-12-31"
            sel = ((r.get("selection") or {}).get("selected_factors")) if isinstance(r.get("selection"), dict) else None
            if sel:
                selected = [str(x) for x in sel][:30]
            elif r.get("config", {}).get("overrides", {}).get("factor"):
                selected = [str(r["config"]["overrides"]["factor"])]
        elif grp == "E":
            train_start, train_end = "2016-01-01", "2025-12-31"
            wf_c3 = wf_cache.get("C3_family_equal_weight")
            if wf_c3 and wf_c3.get("windows"):
                selected = list(wf_c3["windows"][-1].get("selected_factors") or [])
        # bias audit summary
        failed_factors = []
        if grp in ("B", "C", "D", "E") and selected:
            for f in selected:
                info = fm.get(f) or {}
                if info.get("eligible_for_formal_alpha") is False or info.get("bias_audit_overall") == "FAIL":
                    failed_factors.append(f)
        selected_levels = [str((fm.get(f) or {}).get("bias_audit_overall") or "") for f in selected]
        if any(lv == "FAIL" for lv in selected_levels):
            worst_factor_level = "FAIL"
        elif any(lv == "WARNING" for lv in selected_levels):
            worst_factor_level = "WARNING"
        elif any(lv == "PASS" for lv in selected_levels):
            worst_factor_level = "PASS"
        elif selected:
            worst_factor_level = "INCONCLUSIVE"
        else:
            worst_factor_level = "INCONCLUSIVE"
        bias_audit = {
            "overall_level": (
                "FAIL"
                if (rid.startswith("B1_min_float_cap_pre") or rid.startswith("B1_pre"))
                else (worst_factor_level if grp in ("B", "C", "D", "E") else "INCONCLUSIVE")
            ),
            "eligible_for_formal_alpha": not (rid.startswith("B1_min_float_cap_pre") or rid.startswith("B1_pre")) and not failed_factors,
            "failed_factors": failed_factors,
            "worst_selected_factor_level": worst_factor_level,
            "source": "factor_bias_audit.json / artifact review",
        }
        defects = [
            "Exploratory historical simulation 2016-2025 (already viewed; no pristine holdout)",
            "Results are research validation only, not investment advice",
        ]
        status = "experimental"
        status_history = []
        if rid.startswith("B1_min_float_cap_pre") or rid.startswith("B1_pre") or rid.startswith("B1_pre_remediation"):
            status = "rejected"
            defects.append("Survivorship-bias-biased pre-remediation reference (253 delisted symbols missing float shares)")
            status_history = [{"status": "rejected", "at": dt.datetime.now(dt.UTC).isoformat(), "reason": "P0 survivorship bias: pre-remediation float coverage omitted 253 delisted SH/SZ symbols", "actor": "phase3_5_seed"}]
        elif grp == "D":
            defects.append("ML model trained walk-forward; labels excess 5d return; no true prospective validation")
        elif grp == "E":
            defects.append("Optimizer target weights are continuous; actual fills differ due lots/limits/suspension/cash/costs")
        elif rid.startswith("B1_min_float_cap_remediated"):
            defects.append("Delisted float shares are Tencent-estimated (estimated tier), not official")
        att = attr.get(rid)
        risk_exposure = {}
        if isinstance(att, dict):
            fa = att.get("factor_attribution") or {}
            risk_exposure = {
                "average_exposures": fa.get("average_exposures"),
                "beta_to_ew": (att.get("performance") or {}).get("beta_to_ew"),
                "total_factor_contribution": fa.get("total_factor_contribution"),
                "specific_residual_contribution": fa.get("specific_residual_contribution"),
            }
        rec = ModelRecord(
            model_id=rid,
            name=str(r.get("label") or rid),
            type=model_type,
            version="1.0.0",
            algorithm=algorithm,
            selected_factors=selected,
            factor_versions={f: str((fm.get(f) or {}).get("version") or "1") for f in selected},
            factor_weights=fweights,
            train_start=train_start,
            train_end=train_end,
            validation_start=valid_start,
            validation_end=valid_end,
            data_version=data_version,
            implementation_fingerprint=str(fp.get("implementation_fingerprint") or ""),
            parameters=_clean({"group": grp, "config_hash": r.get("config_hash"), "n_factors": r.get("n_factors_avg"), "optimization": r.get("optimization")}),
            metrics=_clean(m),
            risk_exposure=_clean(risk_exposure),
            bias_audit=bias_audit,
            status=status,
            created_at=dt.datetime.now(dt.UTC).isoformat(),
            known_defects=defects,
            notes=[f"Artifacts: experiments/phase3_5/matrix/runs/{rid}.json; nav: matrix/nav/{rid}.parquet", f"data_trust_tier={r.get('data_trust_tier')}"],
            status_history=status_history,
        )
        try:
            reg.register(rec, overwrite=False)
            n_ok += 1
        except ModelRegistryError as exc:
            if "already exists" in str(exc):
                continue
            print("registry skip", rid, exc)
    # Shadow candidates from latest generation
    sg_path = RES / "shadow" / "latest_generation.json"
    if sg_path.exists():
        sg = json.loads(sg_path.read_text(encoding="utf-8"))
        sd = sg.get("signal_date")
        mp = RES / "shadow" / "models" / f"{sd}.json"
        shadow_models = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {}
        for cid, pred in sorted((sg.get("predictions") or {}).items()):
            if "path" not in pred:
                continue
            try:
                payload = json.loads(Path(pred["path"]).read_text(encoding="utf-8"))
            except Exception:
                continue
            gate = payload.get("bias_audit_gate") or {}
            payload_dict = None
            if cid == "ridge_multi_factor_30":
                # look up full model payload saved in models snapshot
                d2 = shadow_models.get("D2_ridge") or {}
                p = d2.get("payload") if isinstance(d2, dict) else None
                if isinstance(p, dict) and p.get("schema") == "quantlab.ml_alpha_model.v1":
                    payload_dict = p
            rec = ModelRecord(
                model_id=f"shadow_{cid}",
                name=str(payload.get("description") or cid),
                type="shadow_candidate",
                version="1.0.0",
                algorithm=str(payload.get("strategy")),
                selected_factors=[],
                factor_versions={},
                factor_weights={},
                train_start=None,
                train_end=None,
                validation_start=str(sd),
                validation_end=str(sd),
                data_version=data_version,
                implementation_fingerprint=str(fp.get("implementation_fingerprint") or ""),
                parameters=_clean({"candidate_id": cid, "model_version": payload.get("model_version"), "signal_date": sd, "target_date": payload.get("target_date"), "observation_only": payload.get("observation_only"), "formal_candidate": payload.get("formal_candidate")}),
                metrics={},
                risk_exposure={},
                bias_audit=_clean({
                    "overall_level": {"pass": "WARNING", "fail": "FAIL", "bias_diagnostic": "WARNING", "benchmark_only": "INCONCLUSIVE", "audit_artifact_missing": "INCONCLUSIVE"}.get(str(gate.get("status")), "INCONCLUSIVE"),
                    "eligible_for_formal_alpha": bool(gate.get("passes_required_audit", False)) and not payload.get("observation_only"),
                    "gate_status": gate.get("status"),
                    "gate_details": gate,
                    "source": "factor_bias_audit.json gate at shadow generation",
                }),
                status="shadow",
                created_at=dt.datetime.now(dt.UTC).isoformat(),
                known_defects=[
                    "True prospective predictions = 0; first record was generated after target open (backfilled_post_target) or is pending",
                    "No realized forward validation yet for pending target date",
                ] + (["Observation-only candidate (bias diagnostic / benchmark)"] if payload.get("observation_only") else []),
                notes=[f"Shadow prediction: {pred['path']}", f"provenance_class={payload.get('provenance_class')}", f"generated_at={payload.get('generated_at')}"],
                status_history=[{"status": "shadow", "at": payload.get("generated_at") or dt.datetime.now(dt.UTC).isoformat(), "reason": "explicit registration of frozen shadow candidate for forward observation", "actor": "phase3_5_seed"}],
            )
            try:
                reg.register(rec, payload=payload_dict, overwrite=False)
                n_ok += 1
            except ModelRegistryError as exc:
                if "already exists" not in str(exc):
                    print("shadow registry skip", cid, exc)
    summary = {
        "schema": "phase3_5_model_registry_overview_v1",
        "n_models_registered": n_ok,
        "models": reg.list_models(),
        "note": "Statuses assigned explicitly; no auto-promotion on Sharpe; historical exploratory models stay experimental.",
    }
    out = EXP / "model_registry_overview.json"
    out.write_text(json.dumps(_clean(summary), ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    print("registered", n_ok, "models; total", len(reg.list_models()))


if __name__ == "__main__":
    main()
