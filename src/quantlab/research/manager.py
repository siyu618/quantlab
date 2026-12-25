"""Query / compare / replay / search factor research experiments."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import polars as pl

from quantlab.config import Settings
from quantlab.errors import QuantlabError
from quantlab.research.engine import research_config_from_mapping, run_research
from quantlab.storage.store import DataStore

CORE_ARTIFACTS = (
    "ic.parquet",
    "rank_ic.parquet",
    "quantile_returns.parquet",
    "factor_decay.parquet",
    "extreme_groups.parquet",
    "turnover.parquet",
    "stability.parquet",
    "library_summary.parquet",
    "factor_summary.json",
    "data_quality.json",
)

COMPARE_METRICS = (
    "ic_mean",
    "rank_ic_mean",
    "rank_icir",
    "rank_ic_t_stat",
    "rank_ic_nw_t_stat",
    "fdr_q_value_rank_ic",
    "group5_spread",
    "group10_spread",
    "group10_monotonicity",
    "long_only_top_annualized",
    "long_only_top_max_drawdown",
    "turnover_one_way",
    "annualized_cost_drag",
    "yearly_rank_ic_mean",
    "yearly_rank_ic_positive_pct",
    "coverage_of_bars_in_window",
)


def research_root(artifacts_dir: Path) -> Path:
    return Path(artifacts_dir) / "research"


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def list_research(
    artifacts_dir: Path,
    *,
    status: str | None = None,
    factor: str | None = None,
    research_type: str | None = None,
    search: str | None = None,
) -> list[dict[str, Any]]:
    root = research_root(artifacts_dir)
    if not root.exists():
        return []
    out: list[dict[str, Any]] = []
    for meta_path in sorted(root.glob("*/metadata.json")):
        rid = meta_path.parent.name
        if rid.startswith("_"):
            continue
        meta = _load_json(meta_path)
        if not meta:
            continue
        if status and meta.get("status") != status:
            continue
        factors = meta.get("factors") or []
        if factor and factor not in factors:
            continue
        if research_type and meta.get("research_type") != research_type:
            continue
        if search:
            hay = " ".join(
                [
                    str(meta.get("research_id", "")),
                    str(meta.get("title", "")),
                    str(meta.get("hypothesis", "")),
                    " ".join(str(f) for f in factors),
                    str(meta.get("research_stage", "")),
                ]
            ).lower()
            if search.lower() not in hay:
                continue
        summary = _load_json(meta_path.parent / "factor_summary.json")
        lib = summary.get("library_summary") or []
        best = max(lib, key=lambda r: abs(r.get("rank_ic_mean") or 0.0), default=None)
        out.append(
            {
                "research_id": meta.get("research_id") or rid,
                "title": meta.get("title") or "",
                "research_type": meta.get("research_type"),
                "research_stage": meta.get("research_stage"),
                "status": meta.get("status"),
                "factors": factors,
                "n_factors": len(factors),
                "started_at": meta.get("started_at"),
                "finished_at": meta.get("finished_at"),
                "elapsed_seconds": meta.get("elapsed_seconds"),
                "data_version": meta.get("data_version"),
                "config_hash": meta.get("config_hash"),
                "report_exists": (meta_path.parent / "report.html").exists(),
                "overview_exists": (meta_path.parent / "factor_library_overview.html").exists(),
                "best_factor_by_abs_rank_ic": best.get("factor_id") if best else None,
                "best_factor_rank_ic": best.get("rank_ic_mean") if best else None,
                "error": meta.get("error"),
            }
        )
    return out


def show_research(artifacts_dir: Path, research_id: str) -> dict[str, Any]:
    rd = research_root(artifacts_dir) / research_id
    if not rd.exists():
        raise QuantlabError(f"research experiment {research_id!r} not found under {research_root(artifacts_dir)}")
    meta = _load_json(rd / "metadata.json")
    summary = _load_json(rd / "factor_summary.json")
    corr = _load_json(rd / "correlation_summary.json")
    library = []
    lib_path = rd / "library_summary.parquet"
    if lib_path.exists():
        try:
            library = pl.read_parquet(lib_path).to_dicts()
        except Exception:  # noqa: BLE001
            library = []
    artifacts = sorted(
        str(p.relative_to(rd)) for p in rd.rglob("*") if p.is_file()
    )
    return {
        "research_id": research_id,
        "artifacts_dir": str(rd),
        "metadata": meta,
        "config": summary.get("config"),
        "hypothesis": summary.get("hypothesis") or meta.get("hypothesis"),
        "data_version": summary.get("data_version") or meta.get("data_version"),
        "library_summary": library,
        "correlation_summary": corr or summary.get("correlation"),
        "factor_summaries": summary.get("factors"),
        "artifacts": artifacts[:200],
    }


def compare_research(artifacts_dir: Path, id1: str, id2: str) -> dict[str, Any]:
    s1 = show_research(artifacts_dir, id1)
    s2 = show_research(artifacts_dir, id2)
    lib1 = {r["factor_id"]: r for r in s1["library_summary"]}
    lib2 = {r["factor_id"]: r for r in s2["library_summary"]}
    common = sorted(set(lib1) & set(lib2))
    diffs: list[dict[str, Any]] = []
    for fid in common:
        for metric in COMPARE_METRICS:
            a = lib1[fid].get(metric)
            b = lib2[fid].get(metric)
            if a is None and b is None:
                continue
            diff = (b - a) if isinstance(a, (int, float)) and isinstance(b, (int, float)) else None
            diffs.append(
                {
                    "factor_id": fid,
                    "metric": metric,
                    "run_a": a,
                    "run_b": b,
                    "delta": diff,
                }
            )
    return {
        "run_a": id1,
        "run_b": id2,
        "data_version_a": s1["data_version"],
        "data_version_b": s2["data_version"],
        "config_hash_a": (s1["metadata"] or {}).get("config_hash"),
        "config_hash_b": (s2["metadata"] or {}).get("config_hash"),
        "factors_only_in_a": sorted(set(lib1) - set(lib2)),
        "factors_only_in_b": sorted(set(lib2) - set(lib1)),
        "metric_diffs": diffs,
    }


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def replay_research(
    store: DataStore,
    research_id: str,
    *,
    keep: bool = False,
    artifacts_root: Path | None = None,
    new_research_id: str | None = None,
) -> dict[str, Any]:
    """Re-run a saved experiment config and compare core artifacts byte-for-byte."""
    orig_dir = research_root(store.settings.artifacts_dir) / research_id
    if not orig_dir.exists():
        raise QuantlabError(f"research experiment {research_id!r} not found")
    cfg_path = orig_dir / "config.yaml"
    if not cfg_path.exists():
        raise QuantlabError(f"missing config.yaml for replay: {cfg_path}")
    import yaml

    cfg_mapping = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg = research_config_from_mapping(cfg_mapping)
    # replay with the identical config content (research_id is part of the artifact
    # identity) into a separate artifacts root so original artifacts are untouched.
    replay_cfg_id = new_research_id or research_id
    cfg.research_id = replay_cfg_id
    cfg.use_cache = True
    if artifacts_root is None:
        ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        replay_root = store.settings.artifacts_dir / "research" / "_replays" / f"{research_id}_{ts}"
    else:
        replay_root = Path(artifacts_root)
    replay_root.mkdir(parents=True, exist_ok=True)
    replay_store = DataStore(Settings(data_dir=store.settings.data_dir, artifacts_dir=replay_root))
    replay_store.init()
    meta = run_research(replay_store, cfg, research_id=cfg.research_id, force=True)
    replay_dir = replay_root / "research" / cfg.research_id
    checks: list[dict[str, Any]] = []
    mismatches: list[str] = []
    for name in CORE_ARTIFACTS:
        a = orig_dir / name
        b = replay_dir / name
        if not a.exists() and not b.exists():
            continue
        if a.exists() and b.exists():
            ha = _sha256(a)
            hb = _sha256(b)
            same = ha == hb
            checks.append({"artifact": name, "identical": same, "sha256_original": ha, "sha256_replay": hb})
            if not same:
                mismatches.append(name)
        else:
            checks.append({"artifact": name, "identical": False, "missing": "replay" if not b.exists() else "original"})
            mismatches.append(name)
    result = {
        "research_id": research_id,
        "replay_research_id": cfg.research_id,
        "replay_dir": str(replay_dir),
        "identical": len(mismatches) == 0,
        "checks": checks,
        "mismatches": mismatches,
        "replay_metadata": meta,
    }
    if not keep and artifacts_root is None:
        shutil.rmtree(replay_root, ignore_errors=True)
    return result


def search_research(artifacts_dir: Path, query: str) -> dict[str, Any]:
    """Search prior research records (hypothesis, title, factors, notes)."""
    root = research_root(artifacts_dir)
    tokens = [t for t in str(query).lower().replace(",", " ").split() if t]
    matches: list[dict[str, Any]] = []
    if root.exists():
        for meta_path in sorted(root.glob("*/metadata.json")):
            rid = meta_path.parent.name
            if rid.startswith("_"):
                continue
            meta = _load_json(meta_path)
            summary = _load_json(meta_path.parent / "factor_summary.json")
            hypothesis = summary.get("hypothesis") or meta.get("hypothesis") or ""
            hyp_file = meta_path.parent / "hypothesis.md"
            if hyp_file.exists():
                hypothesis = hypothesis + "\n" + hyp_file.read_text(encoding="utf-8")
            hay = " ".join(
                [
                    rid,
                    str(meta.get("title", "")),
                    hypothesis,
                    " ".join(str(f) for f in (meta.get("factors") or [])),
                    str(meta.get("research_type", "")),
                    str(meta.get("research_stage", "")),
                ]
            ).lower()
            score = sum(1 for t in tokens if t in hay)
            if tokens and score == 0:
                continue
            matches.append(
                {
                    "research_id": meta.get("research_id") or rid,
                    "title": meta.get("title"),
                    "status": meta.get("status"),
                    "factors": meta.get("factors"),
                    "research_stage": meta.get("research_stage"),
                    "match_score": score,
                    "hypothesis_excerpt": hypothesis.strip().splitlines()[0][:240] if hypothesis.strip() else "",
                }
            )
    matches.sort(key=lambda r: (-r["match_score"], r["research_id"]))
    return {"query": query, "n_matches": len(matches), "matches": matches}


def export_research(
    artifacts_dir: Path, research_id: str, output_dir: Path
) -> dict[str, Any]:
    """Export the key saved artifacts (JSON/CSV/HTML) of a research run to a folder."""
    src = research_root(artifacts_dir) / research_id
    if not src.exists():
        raise QuantlabError(f"research experiment {research_id!r} not found")
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for name in (
        "metadata.json", "factor_summary.json", "data_quality.json", "config.yaml",
        "hypothesis.md", "summary.md", "report.html", "factor_library_overview.html",
        "correlation_summary.json",
    ):
        p = src / name
        if p.exists():
            shutil.copy2(p, out / name)
            copied.append(name)
    for p in sorted(src.glob("*.parquet")):
        try:
            frame = pl.read_parquet(p)
            target = out / (p.stem + ".csv")
            frame.write_csv(target)
            copied.append(target.name)
        except Exception:  # noqa: BLE001
            continue
    return {
        "research_id": research_id,
        "source_dir": str(src),
        "output_dir": str(out),
        "files": copied,
        "count": len(copied),
    }
