"""Cross-sectional factor preprocessing (point-in-time, no full-sample stats).

Every operation is applied per trading date using only that date's cross-section
(``over("date")`` expressions / per-date regressions).  Nothing here ever uses
future dates or full-period statistics, so a prefix of the panel produces the
same processed values as the full panel.

Neutralisation by market cap / industry requires **historical** exposure data
(trailing market cap and historical industry classification as of each date).
The phase-3 warehouse has neither (only current snapshots), so the loaders
return ``None`` and requesting neutralisation raises
:class:`NeutralizationUnavailableError` — current classifications are never
backfilled into history.  If a caller supplies an explicit historical
``aux`` frame (``date, symbol, market_cap | industry``) the per-date
cross-sectional OLS implementation is used.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace
from typing import Any

import numpy as np
import polars as pl

from quantlab.errors import QuantlabError

VALID_WINSORIZE = ("mad", "std", "quantile", "winsorize")
VALID_STANDARDIZE = ("zscore", "robust_zscore", "rank", "percentile_rank")
VALID_MISSING = ("drop", "keep", "median", "industry_median")
VALID_NEUTRALIZE = ("market_cap", "industry", "industry_market_cap")

PREPROCESS_ROW_SCHEMA: dict[str, pl.DataType] = {
    "symbol": pl.String,
    "date": pl.Date,
    "factor_value": pl.Float64,
}


class PreprocessingError(QuantlabError):
    """Invalid preprocessing configuration or data."""


class NeutralizationUnavailableError(PreprocessingError):
    """Requested historical neutralisation exposure is unavailable."""


@dataclass(frozen=True)
class PreprocessConfig:
    winsorize: str | None = None
    winsorize_limit: float = 3.0  # MAD / std multiplier
    winsorize_quantile: float = 0.01  # tail fraction for quantile/winsorize
    standardize: str | None = None
    missing_policy: str = "keep"
    neutralize: str | None = None
    min_valid_observations: int = 3
    drop_infinite: bool = True

    def __post_init__(self) -> None:
        if self.winsorize is not None and self.winsorize not in VALID_WINSORIZE:
            raise PreprocessingError(
                f"winsorize must be one of {VALID_WINSORIZE}, got {self.winsorize!r}"
            )
        if self.standardize is not None and self.standardize not in VALID_STANDARDIZE:
            raise PreprocessingError(
                f"standardize must be one of {VALID_STANDARDIZE}, got {self.standardize!r}"
            )
        if self.missing_policy not in VALID_MISSING:
            raise PreprocessingError(
                f"missing_policy must be one of {VALID_MISSING}, got {self.missing_policy!r}"
            )
        if self.neutralize is not None and self.neutralize not in VALID_NEUTRALIZE:
            raise PreprocessingError(
                f"neutralize must be one of {VALID_NEUTRALIZE}, got {self.neutralize!r}"
            )
        if self.winsorize_limit <= 0:
            raise PreprocessingError("winsorize_limit must be > 0")
        if not (0 < self.winsorize_quantile < 0.5):
            raise PreprocessingError("winsorize_quantile must be in (0, 0.5)")
        if self.min_valid_observations < 1:
            raise PreprocessingError("min_valid_observations must be >= 1")

    def to_dict(self) -> dict[str, Any]:
        return {
            "winsorize": self.winsorize,
            "winsorize_limit": self.winsorize_limit,
            "winsorize_quantile": self.winsorize_quantile,
            "standardize": self.standardize,
            "missing_policy": self.missing_policy,
            "neutralize": self.neutralize,
            "min_valid_observations": self.min_valid_observations,
            "drop_infinite": self.drop_infinite,
        }

    def hash(self) -> str:
        blob = json.dumps(self.to_dict(), sort_keys=True, default=str)
        return "pp_" + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:12]


@dataclass
class PreprocessResult:
    frame: pl.DataFrame
    summary: dict[str, Any]
    validity: pl.DataFrame
    config: PreprocessConfig
    neutralization_status: str


def _median_abs_deviation(expr: pl.Expr) -> pl.Expr:
    med = expr.median().over("date")
    return (expr - med).abs().median().over("date")


def _winsorize_expr(expr: pl.Expr, cfg: PreprocessConfig) -> pl.Expr:
    if cfg.winsorize in ("quantile", "winsorize"):
        q = cfg.winsorize_quantile
        lo = expr.quantile(q, interpolation="linear").over("date")
        hi = expr.quantile(1.0 - q, interpolation="linear").over("date")
        return expr.clip(lo, hi)
    if cfg.winsorize == "mad":
        med = expr.median().over("date")
        mad = _median_abs_deviation(expr)
        scale = (mad * 1.4826).fill_null(0.0)
        lo = med - cfg.winsorize_limit * scale
        hi = med + cfg.winsorize_limit * scale
        return pl.when(scale > 0).then(expr.clip(lo, hi)).otherwise(expr)
    if cfg.winsorize == "std":
        mean = expr.mean().over("date")
        std = expr.std(ddof=1).over("date")
        lo = mean - cfg.winsorize_limit * std
        hi = mean + cfg.winsorize_limit * std
        return pl.when(std > 0).then(expr.clip(lo, hi)).otherwise(expr)
    return expr


def _standardize_expr(expr: pl.Expr, cfg: PreprocessConfig) -> pl.Expr:
    if cfg.standardize is None:
        return expr
    if cfg.standardize == "zscore":
        mean = expr.mean().over("date")
        std = expr.std(ddof=0).over("date")
        return pl.when(std > 0).then((expr - mean) / std).otherwise(None)
    if cfg.standardize == "robust_zscore":
        med = expr.median().over("date")
        mad = _median_abs_deviation(expr)
        scale = mad * 1.4826
        return pl.when(scale > 0).then((expr - med) / scale).otherwise(None)
    if cfg.standardize == "rank":
        return expr.rank(method="average").over("date")
    if cfg.standardize == "percentile_rank":
        n = expr.count().over("date")
        return expr.rank(method="average").over("date") / n
    return expr


def _neutralize(
    frame: pl.DataFrame, cfg: PreprocessConfig, aux: pl.DataFrame | None
) -> tuple[pl.DataFrame, str]:
    method = cfg.neutralize
    assert method is not None
    if aux is None or aux.height == 0:
        raise NeutralizationUnavailableError(
            f"neutralisation={method!r} requires historical exposure data; "
            "the warehouse has no historical free-float market cap or industry "
            "classification (current snapshots are never backfilled into history)"
        )
    needed = {"date", "symbol"}
    if method in ("market_cap", "industry_market_cap"):
        needed.add("market_cap")
    if method in ("industry", "industry_market_cap"):
        needed.add("industry")
    missing = needed - set(aux.columns)
    if missing:
        raise NeutralizationUnavailableError(
            f"neutralisation={method!r} requires historical aux columns {sorted(missing)}"
        )
    exp = aux.select(
        pl.col("date").cast(pl.Date),
        pl.col("symbol").cast(pl.String),
        *[
            pl.col(c).cast(pl.Float64).alias(c)
            if c == "market_cap"
            else pl.col(c).cast(pl.String).alias(c)
            for c in ("market_cap", "industry")
            if c in needed
        ],
    ).unique(subset=["date", "symbol"], keep="last")
    joined = frame.join(exp, on=["date", "symbol"], how="left")
    out_rows: list[dict[str, Any]] = []
    for (date,), grp in joined.partition_by("date", as_dict=True).items():
        rows = grp.to_dicts()
        if method == "industry":
            # residual = value - industry mean
            groups: dict[str, list[float]] = {}
            for r in rows:
                if r["factor_value"] is not None and r.get("industry") is not None:
                    groups.setdefault(r["industry"], []).append(float(r["factor_value"]))
            means = {k: sum(v) / len(v) for k, v in groups.items()}
            for r in rows:
                val = r["factor_value"]
                ind = r.get("industry")
                if val is None or ind is None or ind not in means:
                    res = None
                else:
                    res = float(val) - means[ind]
                out_rows.append({"symbol": r["symbol"], "date": date, "factor_value": res})
        else:
            exposures: list[list[float]] = []
            ys: list[float] = []
            idx: list[int] = []
            for i, r in enumerate(rows):
                val = r["factor_value"]
                if val is None or r.get("market_cap") is None or r["market_cap"] <= 0:
                    continue
                if method == "industry_market_cap" and r.get("industry") is None:
                    continue
                exposures.append([float(np.log(r["market_cap"]))])
                ys.append(float(val))
                idx.append(i)
            if len(ys) < 3:
                for r in rows:
                    out_rows.append({"symbol": r["symbol"], "date": date, "factor_value": None})
                continue
            if method == "industry_market_cap":
                inds = sorted({rows[i]["industry"] for i in idx})
                if len(inds) > 1:
                    for k, i in enumerate(idx):
                        row_exp = [1.0, exposures[k][0]] + [
                            1.0 if rows[i]["industry"] == ind else 0.0 for ind in inds[1:]
                        ]
                        exposures[k] = row_exp
                else:
                    exposures = [[1.0, e[0]] for e in exposures]
            else:
                exposures = [[1.0, e[0]] for e in exposures]
            x = np.asarray(exposures, dtype=np.float64)
            y = np.asarray(ys, dtype=np.float64)
            beta, *_ = np.linalg.lstsq(x, y, rcond=None)
            resid = y - x @ beta
            resid_by_i = {idx[k]: float(resid[k]) for k in range(len(idx))}
            for i, r in enumerate(rows):
                out_rows.append(
                    {
                        "symbol": r["symbol"],
                        "date": date,
                        "factor_value": resid_by_i.get(i),
                    }
                )
    result = pl.DataFrame(
        out_rows,
        schema={"symbol": pl.String, "date": pl.Date, "factor_value": pl.Float64},
        orient="row",
    )
    return result, "applied"


def preprocess_panel(
    panel: pl.DataFrame,
    config: PreprocessConfig | None = None,
    *,
    aux: pl.DataFrame | None = None,
) -> PreprocessResult:
    """Apply cross-sectional preprocessing to a factor panel.

    ``panel`` needs ``symbol, date, factor_value``.  Returns a
    :class:`PreprocessResult` with the processed frame, per-date validity table
    and aggregate summary (coverage, inf counts, constants, extreme counts).
    """
    cfg = config or PreprocessConfig()
    if panel is None or panel.height == 0:
        empty = pl.DataFrame(schema=PREPROCESS_ROW_SCHEMA)
        return PreprocessResult(
            frame=empty,
            summary={"rows_in": 0, "rows_out": 0, "dates": 0, "symbols": 0},
            validity=pl.DataFrame(),
            config=cfg,
            neutralization_status="not_requested",
        )
    frame = panel.select(
        pl.col("symbol").cast(pl.String),
        pl.col("date").cast(pl.Date),
        pl.col("factor_value").cast(pl.Float64),
    ).sort("symbol", "date")
    rows_in = frame.height
    # 1. validity: infinite -> null
    inf_count = int(frame.filter(pl.col("factor_value").is_infinite()).height)
    if cfg.drop_infinite:
        frame = frame.with_columns(
            pl.when(pl.col("factor_value").is_finite())
            .then(pl.col("factor_value"))
            .otherwise(None)
            .alias("factor_value")
        )
    # 2. missing handling
    missing_in = int(frame.filter(pl.col("factor_value").is_null()).height)
    neutral_status = "not_requested"
    if cfg.missing_policy == "drop":
        frame = frame.filter(pl.col("factor_value").is_not_null())
    elif cfg.missing_policy == "median":
        med = pl.col("factor_value").median().over("date")
        frame = frame.with_columns(pl.col("factor_value").fill_null(med))
    elif cfg.missing_policy == "industry_median":
        if aux is None or "industry" not in aux.columns:
            raise NeutralizationUnavailableError(
                "missing_policy='industry_median' requires historical industry data; unavailable"
            )
        ind = aux.select(
            pl.col("date").cast(pl.Date),
            pl.col("symbol").cast(pl.String),
            pl.col("industry").cast(pl.String),
        ).unique(subset=["date", "symbol"], keep="last")
        frame = frame.join(ind, on=["date", "symbol"], how="left")
        med = pl.col("factor_value").median().over(["date", "industry"])
        frame = frame.with_columns(pl.col("factor_value").fill_null(med)).drop("industry")
    # 3. neutralisation (always cross-sectional, before winsorize/standardize)
    if cfg.neutralize is not None:
        frame, neutral_status = _neutralize(frame, cfg, aux)
        frame = frame.with_columns(
            pl.when(pl.col("factor_value").is_finite())
            .then(pl.col("factor_value"))
            .otherwise(None)
            .alias("factor_value")
        )
    # 4. winsorize
    extreme_clipped = 0
    if cfg.winsorize is not None:
        before_w = frame["factor_value"].clone()
        frame = frame.with_columns(_winsorize_expr(pl.col("factor_value"), cfg).alias("factor_value"))
        diff_w = (before_w != frame["factor_value"]).fill_null(False)
        extreme_clipped = int(diff_w.sum())
    # 5. standardize
    if cfg.standardize is not None:
        frame = frame.with_columns(
            _standardize_expr(pl.col("factor_value"), cfg).alias("factor_value")
        )
    # 6. per-date validity: min observations, constant cross-section
    frame = frame.with_columns(
        pl.col("factor_value").is_not_null().sum().over("date").alias("_n_valid"),
        pl.col("factor_value").drop_nulls().n_unique().over("date").alias("_n_unique"),
    )
    frame = frame.with_columns(
        pl.when(
            (pl.col("_n_valid") >= cfg.min_valid_observations) & (pl.col("_n_unique") > 1)
        )
        .then(pl.col("factor_value"))
        .otherwise(None)
        .alias("factor_value")
    )
    frame = frame.with_columns(
        pl.when(pl.col("factor_value").is_finite())
        .then(pl.col("factor_value"))
        .otherwise(None)
        .alias("factor_value")
    )
    if cfg.missing_policy == "drop":
        frame = frame.filter(pl.col("factor_value").is_not_null())
    out = frame.select("symbol", "date", "factor_value").sort("symbol", "date")

    raw_valid = panel.select(
        pl.col("date"),
        pl.col("factor_value").is_finite().sum().over("date").alias("n_in"),
    ).unique("date")
    validity = (
        frame.group_by("date")
        .agg(
            pl.len().alias("n_rows"),
            pl.col("factor_value").is_not_null().sum().alias("n_valid"),
            pl.col("_n_unique").first().alias("n_unique"),
        )
        .join(raw_valid, on="date", how="left")
        .with_columns((pl.col("n_valid") / pl.col("n_in")).alias("coverage"))
        .with_columns(
            (pl.col("n_unique") <= 1).alias("is_constant"),
            pl.col("n_valid").eq(0).alias("is_empty"),
        )
        .sort("date")
    )
    summary = {
        "rows_in": rows_in,
        "rows_out": int(out.height),
        "dates": int(validity.height),
        "symbols": int(out["symbol"].n_unique()) if out.height else 0,
        "infinite_values": inf_count,
        "extreme_values_clipped": extreme_clipped,
        "missing_filled_or_dropped": missing_in,
        "constant_dates": int(validity.filter(pl.col("is_constant")).height)
        if validity.height
        else 0,
        "empty_dates": int(validity.filter(pl.col("is_empty")).height) if validity.height else 0,
        "mean_coverage": round(float(validity["coverage"].mean()), 6)
        if validity.height
        else None,
        "min_coverage": round(float(validity["coverage"].min()), 6) if validity.height else None,
        "neutralization": cfg.neutralize or "none",
        "neutralization_status": neutral_status,
        "config_hash": cfg.hash(),
    }
    return PreprocessResult(
        frame=out, summary=summary, validity=validity, config=cfg, neutralization_status=neutral_status
    )


def default_preprocess_config(**kwargs: Any) -> PreprocessConfig:
    return replace(PreprocessConfig(), **kwargs)
