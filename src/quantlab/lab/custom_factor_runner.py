"""Standalone in-sandbox runner for Python custom factor code.

Invoked by the execution backend as::

    python -I -m quantlab.lab.custom_factor_runner \
        --input INPUT_DIR --code CODE_FILE --output OUTPUT_DIR --mode factor

Reads a bounded PIT input slice (fields + calendar + symbols, never labels),
imports the user/Agent code from ``CODE_FILE``, calls ``compute(data, context)``
(``mode=factor``) or ``compute_reference(data, context)`` (``mode=reference``)
and writes ``result.npz`` + ``stats.json`` into ``OUTPUT_DIR``.

This module is platform code; it performs no evaluation/labelling and never
reads the warehouse or any forward-return labels.  It is executed inside the
selected backend (reviewed trusted subprocess or isolated container).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import resource
import sys
import time
import traceback
from pathlib import Path
from typing import Any

import numpy as np

MAX_TRACEBACK_CHARS = 4000


def _peak_memory_mb() -> float:
    usage = resource.getrusage(resource.RUSAGE_SELF)
    rss = float(usage.ru_maxrss)
    # macOS reports bytes; Linux reports kilobytes.
    if sys.platform == "darwin":
        return rss / (1024.0 * 1024.0)
    return rss / 1024.0


def _cpu_time_s() -> float:
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return float(usage.ru_utime + usage.ru_stime)


def _write_json(path: Path, payload: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    tmp.replace(path)


def _load_module(code_path: Path, module_name: str) -> Any:
    spec = importlib.util.spec_from_file_location(module_name, str(code_path))
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load code module from {code_path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)
    return mod


def _coerce_output(out: Any, n_days: int, n_syms: int, calendar: list[str], symbols: list[str]) -> np.ndarray:
    from quantlab.lab.custom_factor import FactorAssetError

    if isinstance(out, dict):
        if "values" in out:
            out = out["values"]
        elif {"date", "symbol", "value"} <= set(out):
            out = out
        else:
            raise FactorAssetError(
                "dict output must contain 'values' or lists 'date','symbol','value'", code="E_INVALID_OUTPUT"
            )
    if isinstance(out, dict) and {"date", "symbol", "value"} <= set(out):
        import polars as pl

        out = pl.DataFrame({"date": out["date"], "symbol": out["symbol"], "value": out["value"]})
    # polars / pandas DataFrame -> dense grid
    if hasattr(out, "columns") and hasattr(out, "to_dicts"):
        cols = {str(c).lower() for c in out.columns}
        if not {"date", "symbol", "value"} <= cols:
            raise FactorAssetError(
                "DataFrame output must have columns date, symbol, value", code="E_INVALID_OUTPUT"
            )
        import polars as pl

        frame = out if isinstance(out, pl.DataFrame) else pl.from_pandas(out)
        rename = {c: str(c).lower() for c in frame.columns}
        frame = frame.rename(rename)
        date_map = {d: i for i, d in enumerate(calendar)}
        sym_map = {s: j for j, s in enumerate(symbols)}
        values = np.full((n_days, n_syms), np.nan, dtype=np.float64)
        seen: set[tuple[int, int]] = set()
        for rec in frame.select("date", "symbol", "value").to_dicts():
            d = rec["date"]
            d_iso = d.isoformat() if hasattr(d, "isoformat") else str(d)[:10]
            s = str(rec["symbol"])
            if d_iso not in date_map or s not in sym_map:
                raise FactorAssetError(
                    f"DataFrame output has unknown (date,symbol)=({d_iso},{s})", code="E_INVALID_OUTPUT"
                )
            key = (date_map[d_iso], sym_map[s])
            if key in seen:
                raise FactorAssetError(
                    f"DataFrame output has duplicate (date,symbol)=({d_iso},{s})", code="E_INVALID_OUTPUT"
                )
            seen.add(key)
            try:
                values[key] = np.nan if rec["value"] is None else float(rec["value"])
            except (TypeError, ValueError) as exc:
                raise FactorAssetError(f"non-numeric output value: {exc}", code="E_INVALID_OUTPUT") from exc
        return values
    if hasattr(out, "to_pandas") and not isinstance(out, np.ndarray):
        return _coerce_output(out.to_pandas(), n_days, n_syms, calendar, symbols)
    if not isinstance(out, np.ndarray):
        raise FactorAssetError(
            f"compute must return a numpy ndarray or DataFrame, got {type(out).__name__}", code="E_INVALID_OUTPUT"
        )
    if out.shape != (n_days, n_syms):
        raise FactorAssetError(
            f"output shape mismatch: expected ({n_days}, {n_syms}), got {tuple(out.shape)}", code="E_INVALID_OUTPUT"
        )
    if not np.issubdtype(out.dtype, np.number):
        raise FactorAssetError(f"output dtype must be numeric, got {out.dtype}", code="E_INVALID_OUTPUT")
    return np.asarray(out, dtype=np.float64)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QuantLab custom factor runner")
    parser.add_argument("--input", required=True)
    parser.add_argument("--code", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--mode", choices=["factor", "reference"], default="factor")
    args = parser.parse_args(argv)
    input_dir = Path(args.input)
    code_path = Path(args.code)
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    try:
        from quantlab.lab.custom_factor import (
            FactorAssetError,
            FactorContext,
            FactorData,
            metadata_hash,
            normalize_metadata,
        )

        meta = json.loads((input_dir / "meta.json").read_text(encoding="utf-8"))
        calendar = list(meta["calendar"])
        symbols = list(meta["symbols"])
        n_days, n_syms = len(calendar), len(symbols)
        fields: dict[str, np.ndarray] = {}
        for name, fname in (meta.get("field_files") or {}).items():
            arr = np.load(input_dir / fname, mmap_mode=None, allow_pickle=False)
            arr = np.asarray(arr, dtype=np.float64)
            if arr.shape != (n_days, n_syms):
                raise FactorAssetError(f"input field {name} has wrong shape {arr.shape}", code="E_INPUT_INVALID")
            arr.setflags(write=False)
            fields[name] = arr
        eligible = np.load(input_dir / meta.get("eligible_file", "eligible.npy"), allow_pickle=False)
        eligible = np.asarray(eligible, dtype=bool)
        eligible.setflags(write=False)
        parameters = dict(meta.get("parameters") or {})
        ctx_meta = dict(meta.get("context") or {})
        data = FactorData(
            calendar=tuple(calendar),
            symbols=tuple(symbols),
            fields=fields,
            eligible=eligible,
            window_start_row=int(meta.get("window_start_row", 0)),
            parameters=parameters,
            data_version=ctx_meta.get("data_version"),
        )
        mod = _load_module(code_path, "quantlab_custom_factor_under_test")
        if args.mode == "reference":
            fn = getattr(mod, "compute_reference", None)
            if not callable(fn):
                raise FactorAssetError(
                    "reference.py must define compute_reference(data, context)", code="E_REFERENCE_INVALID"
                )
            context = FactorContext(
                factor_id=str(ctx_meta.get("factor_id") or ""),
                factor_version=str(ctx_meta.get("factor_version") or ""),
                research_id=ctx_meta.get("research_id"),
                frequency=str(ctx_meta.get("frequency") or "daily"),
                as_of=ctx_meta.get("as_of"),
                start=ctx_meta.get("start"),
                end=ctx_meta.get("end"),
                lookback=int(ctx_meta.get("lookback") or 1),
                parameters=parameters,
                data_version=ctx_meta.get("data_version"),
                warmup_rows=int(meta.get("window_start_row", 0)),
                window_start_row=int(meta.get("window_start_row", 0)),
                direction=str(ctx_meta.get("direction") or "higher_is_better"),
            )
            out = fn(data, context)
        else:
            factor_cls = getattr(mod, "Factor", None)
            if factor_cls is None:
                raise FactorAssetError("factor.py must define class Factor(CustomFactor)", code="E_INVALID_FACTOR")
            factor = factor_cls()
            actual_meta = normalize_metadata(factor.metadata_dict())
            expected = dict(ctx_meta.get("expected_metadata") or {})
            if expected:
                exp = normalize_metadata(expected)
                if metadata_hash(actual_meta) != metadata_hash(exp):
                    raise FactorAssetError(
                        "class Factor metadata does not match registered metadata "
                        f"(class factor_id={actual_meta.get('factor_id')!r}, version={actual_meta.get('factor_version')!r}, "
                        f"required_fields={actual_meta.get('required_fields')}, parameters={actual_meta.get('parameters')}; "
                        f"registered factor_id={exp.get('factor_id')!r}, version={exp.get('factor_version')!r}, "
                        f"required_fields={exp.get('required_fields')}, parameters={exp.get('parameters')}). "
                        "Keep class attributes in sync with metadata.yaml and re-register.",
                        code="E_METADATA_MISMATCH",
                    )
            errors = factor.validate_metadata()
            if errors:
                raise FactorAssetError("invalid factor metadata: " + "; ".join(errors), code="E_INVALID_FACTOR_METADATA")
            effective_params = factor.validate_parameters(parameters)
            if not isinstance(effective_params, dict):
                raise FactorAssetError("validate_parameters must return a dict", code="E_INVALID_PARAMETERS")
            data.parameters = dict(effective_params)
            context = FactorContext(
                factor_id=str(actual_meta["factor_id"]),
                factor_version=str(actual_meta["factor_version"]),
                research_id=ctx_meta.get("research_id"),
                frequency=str(actual_meta["frequency"]),
                as_of=ctx_meta.get("as_of"),
                start=ctx_meta.get("start"),
                end=ctx_meta.get("end"),
                lookback=int(actual_meta["lookback"]),
                parameters=dict(effective_params),
                data_version=ctx_meta.get("data_version"),
                warmup_rows=int(meta.get("window_start_row", 0)),
                window_start_row=int(meta.get("window_start_row", 0)),
                direction=str(actual_meta.get("direction") or "higher_is_better"),
            )
            out = factor.compute(data, context)
        values = _coerce_output(out, n_days, n_syms, calendar, symbols)
        n_inf = int(np.isinf(values).sum())
        values = np.where(np.isfinite(values), values, np.nan)
        result_path = output_dir / "result.npz"
        np.savez_compressed(result_path, values=values)
        max_out = (meta.get("limits") or {}).get("max_output_bytes")
        output_bytes = result_path.stat().st_size
        if max_out is not None and output_bytes > int(max_out):
            import contextlib

            with contextlib.suppress(OSError):
                result_path.unlink()
            raise FactorAssetError(
                f"output size {output_bytes} exceeds limit {max_out} bytes", code="E_OUTPUT_TOO_LARGE"
            )
        stats = {
            "status": "ok",
            "mode": args.mode,
            "shape": [n_days, n_syms],
            "n_finite": int(np.isfinite(values).sum()),
            "n_nan": int(np.isnan(values).sum()),
            "n_inf": n_inf,
            "cpu_time_s": round(_cpu_time_s(), 4),
            "peak_memory_mb": round(_peak_memory_mb(), 2),
            "wall_seconds": round(time.perf_counter() - started, 4),
            "output_bytes": int(output_bytes),
            "values_file": "result.npz",
        }
        _write_json(output_dir / "stats.json", stats)
        print(json.dumps({"status": "ok", "stats": {k: stats[k] for k in ("n_finite", "n_nan", "n_inf", "output_bytes")}}))
        return 0
    except Exception as exc:  # noqa: BLE001
        code = getattr(exc, "code", None) or "E_FACTOR_EXECUTION_FAILED"
        tb = traceback.format_exc()
        if len(tb) > MAX_TRACEBACK_CHARS:
            tb = tb[:MAX_TRACEBACK_CHARS] + "\n...[truncated]"
        err = {
            "status": "error",
            "error_code": str(code),
            "error_type": type(exc).__name__,
            "message": str(exc)[:1000],
            "traceback": tb,
            "wall_seconds": round(time.perf_counter() - started, 4),
        }
        import contextlib

        with contextlib.suppress(Exception):
            _write_json(output_dir / "error.json", err)
        print(json.dumps({"status": "error", "error_code": err["error_code"], "message": err["message"]}))
        return 2 if str(code).startswith("E_INVALID") or str(code) in ("E_METADATA_MISMATCH", "E_REFERENCE_INVALID") else 3


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
