"""Safe factor expression language (typed AST, no Python eval/exec).

Authoritative semantics are the structured YAML/JSON AST nodes; the string form
(``negate(rolling_std(daily_return, 20))``) is a convenience parser producing
the same canonical AST.  Every field and function has explicit dimensions,
units, adjustment and availability semantics:

- Data are daily PIT panels ``[n_days, n_symbols]`` (trading calendar rows).
- Every rolling/lag operator is strictly trailing (uses rows <= t only);
  appending future rows cannot change past values (truncation invariant).
- Missing values (suspended/no bar) are ``NaN`` and are never forward-filled by
  rolling operators unless ``min_observations`` is lowered explicitly; results
  require at least ``min_observations`` finite observations in the calendar
  window (default: the full window).
- Divide by zero / inf / log(non-positive) produce ``NaN``; non-finite results
  are converted to ``NaN`` and dropped by cross-sectional valid-domain logic.
- Cross-sectional operators act per date on the valid-domain finite values only.
- ``available_at``: all fields are observable at the close of day t (adjusted
  prices use the adjustment factor series; no future dividend/price data).
  ``market_cap``/``float_market_cap`` use PIT share reference (available_date
  join in the factor engine); ``industry`` uses the PIT CSRC snapshot in force
  on t.  Labels (forward returns) are computed only in analytics and never feed
  features/signals.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import warnings
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from quantlab.errors import QuantlabError

EXPRESSION_VERSION = "1"


class ExpressionError(QuantlabError):
    def __init__(self, message: str, *, code: str = "E_INVALID_EXPRESSION", detail: Any = None):
        super().__init__(message)
        self.code = code
        self.detail = detail


# ------------------------------------------------------------------ fields
@dataclass(frozen=True)
class FieldSpec:
    name: str
    description: str
    dims: str  # "stock_time" | "stock_time_category"
    unit: str
    adjustment: str
    available_at: str
    missing_policy: str
    source: str
    deps: tuple[str, ...] = ()


FIELDS: dict[str, FieldSpec] = {
    "close": FieldSpec(
        "close", "Total-return adjusted close (adjusted_close)", "stock_time", "CNY (adjusted)",
        "adjusted (corporate actions + dividends)", "close of day t", "NaN when no valid bar",
        "stock_bars + adj_factors + stock_dividends", ("stock_bars", "adj_factors", "stock_dividends"),
    ),
    "adjusted_close": FieldSpec(
        "adjusted_close", "Alias of close", "stock_time", "CNY (adjusted)",
        "adjusted (corporate actions + dividends)", "close of day t", "NaN when no valid bar",
        "stock_bars + adj_factors + stock_dividends", ("stock_bars", "adj_factors", "stock_dividends"),
    ),
    "raw_close": FieldSpec(
        "raw_close", "Unadjusted close", "stock_time", "CNY", "raw (unadjusted)", "close of day t",
        "NaN when no valid bar", "stock_bars", ("stock_bars",),
    ),
    "open": FieldSpec(
        "open", "Unadjusted open", "stock_time", "CNY", "raw (unadjusted)", "open of day t",
        "NaN when no valid bar", "stock_bars", ("stock_bars",),
    ),
    "adj_open": FieldSpec(
        "adj_open", "Adjusted open", "stock_time", "CNY (adjusted)",
        "adjusted (corporate actions + dividends)", "open of day t", "NaN when no valid bar",
        "stock_bars + adj_factors", ("stock_bars", "adj_factors"),
    ),
    "high": FieldSpec(
        "high", "Unadjusted high", "stock_time", "CNY", "raw (unadjusted)", "high of day t",
        "NaN when no valid bar", "stock_bars", ("stock_bars",),
    ),
    "low": FieldSpec(
        "low", "Unadjusted low", "stock_time", "CNY", "raw (unadjusted)", "low of day t",
        "NaN when no valid bar", "stock_bars", ("stock_bars",),
    ),
    "volume": FieldSpec(
        "volume", "Daily traded volume", "stock_time", "shares", "raw (unadjusted)", "close of day t",
        "NaN when no valid bar", "stock_bars", ("stock_bars",),
    ),
    "amount": FieldSpec(
        "amount", "Daily traded turnover amount", "stock_time", "CNY", "raw (unadjusted)",
        "close of day t", "NaN when no valid bar", "stock_bars", ("stock_bars",),
    ),
    "daily_return": FieldSpec(
        "daily_return", "Daily total return adj_close_t/adj_close_{t-1}-1", "stock_time", "fraction",
        "adjusted (corporate actions + dividends)", "close of day t", "NaN when prior close missing",
        "stock_bars + adj_factors + stock_dividends",
        ("stock_bars", "adj_factors", "stock_dividends"),
    ),
    "market_cap": FieldSpec(
        "market_cap", "PIT total market capitalisation close * total shares", "stock_time", "CNY",
        "raw price * PIT share capital", "close of day t (available_date join)",
        "NaN when share reference unavailable", "stock_bars + share_capital",
        ("stock_bars", "share_capital"),
    ),
    "log_market_cap": FieldSpec(
        "log_market_cap", "Natural log of PIT total market cap", "stock_time", "log(CNY)",
        "raw price * PIT share capital", "close of day t", "NaN when market_cap non-positive/missing",
        "stock_bars + share_capital", ("stock_bars", "share_capital"),
    ),
    "float_market_cap": FieldSpec(
        "float_market_cap", "PIT float market capitalisation close * float shares", "stock_time",
        "CNY", "raw price * PIT float shares (overlay estimated where noted)",
        "close of day t", "NaN when float shares unavailable", "stock_bars + float_shares_daily",
        ("stock_bars", "float_shares_daily"),
    ),
    "log_float_market_cap": FieldSpec(
        "log_float_market_cap", "Natural log of PIT float market cap", "stock_time", "log(CNY)",
        "raw price * PIT float shares", "close of day t", "NaN when float cap non-positive/missing",
        "stock_bars + float_shares_daily", ("stock_bars", "float_shares_daily"),
    ),
    "industry": FieldSpec(
        "industry", "PIT CSRC industry category (categorical; only valid as control/dummy)",
        "stock_time_category", "category code", "n/a (point-in-time snapshot)", "snapshot in force on day t",
        "unknown category included as its own level", "industry_csrc", ("industry_csrc",),
    ),
    "listing_age": FieldSpec(
        "listing_age", "Trading days since listing", "stock_time", "trading days", "n/a",
        "close of day t", "NaN before listing", "stock_list + trade_calendar",
        ("stock_list", "trade_calendar"),
    ),
    "turnover_rate_pct": FieldSpec(
        "turnover_rate_pct", "Daily turnover rate from source bars", "stock_time", "percent", "n/a",
        "close of day t", "NaN when no valid bar", "stock_bars", ("stock_bars",),
    ),
    "market_return": FieldSpec(
        "market_return", "Equal-weight cross-sectional mean daily total return across stocks with valid bars (local A-share market proxy for factor-model approximations; not an official index/factor)", "stock_time", "fraction",
        "adjusted (equal-weight aggregate of daily_return)", "close of day t", "NaN on days with no valid stock returns",
        "stock_bars + adj_factors + stock_dividends", ("stock_bars", "adj_factors", "stock_dividends"),
    ),
}

FIELD_ALIASES = {"adjusted_close": "close"}


# --------------------------------------------------------------- functions
@dataclass(frozen=True)
class FunctionSpec:
    name: str
    category: str
    args: tuple[str, ...]
    params: dict[str, Any]  # name -> (type, default, min, max) or dict spec
    returns: str
    description: str
    variadic: bool = False


def _p(type_: str, default: Any, lo: Any = None, hi: Any = None) -> dict[str, Any]:
    return {"type": type_, "default": default, "min": lo, "max": hi}


FUNCTIONS: dict[str, FunctionSpec] = {
    # arithmetic
    "add": FunctionSpec("add", "arithmetic", ("a", "b"), {}, "series/scalar", "Elementwise sum (variadic).", True),
    "subtract": FunctionSpec("subtract", "arithmetic", ("a", "b"), {}, "series/scalar", "a - b"),
    "multiply": FunctionSpec("multiply", "arithmetic", ("a", "b"), {}, "series/scalar", "Elementwise product (variadic).", True),
    "divide": FunctionSpec("divide", "arithmetic", ("a", "b"), {}, "series/scalar", "a / b; divide-by-zero -> NaN"),
    "negate": FunctionSpec("negate", "arithmetic", ("a",), {}, "series/scalar", "-a"),
    "log": FunctionSpec("log", "arithmetic", ("a",), {}, "series/scalar", "Natural log; x <= 0 -> NaN"),
    "abs": FunctionSpec("abs", "arithmetic", ("a",), {}, "series/scalar", "Absolute value"),
    "sign": FunctionSpec("sign", "arithmetic", ("a",), {}, "series/scalar", "Sign (-1/0/1; NaN stays NaN)"),
    "clip": FunctionSpec("clip", "arithmetic", ("a",), {"low": _p("number", None), "high": _p("number", None)}, "series/scalar", "Clip to [low, high]"),
    "power": FunctionSpec("power", "arithmetic", ("a", "b"), {}, "series/scalar", "a ** b; non-finite -> NaN"),
    "conditional": FunctionSpec("conditional", "arithmetic", ("cond", "a", "b"), {}, "series/scalar", "cond > 0 ? a : b"),
    "maximum": FunctionSpec("maximum", "arithmetic", ("a", "b"), {}, "series/scalar", "Elementwise max (nan-aware)"),
    "minimum": FunctionSpec("minimum", "arithmetic", ("a", "b"), {}, "series/scalar", "Elementwise min (nan-aware)"),
    # time series (trailing only)
    "lag": FunctionSpec("lag", "time_series", ("x",), {"n": _p("int", 1, 1, 10000)}, "series", "x_{t-n} (trailing shift)"),
    "delta": FunctionSpec("delta", "time_series", ("x",), {"n": _p("int", 1, 1, 10000)}, "series", "x_t - x_{t-n}"),
    "pct_change": FunctionSpec("pct_change", "time_series", ("x",), {"n": _p("int", 1, 1, 10000)}, "series", "x_t / x_{t-n} - 1"),
    "rolling_mean": FunctionSpec("rolling_mean", "time_series", ("x",), {"window": _p("int", None, 1, 1000), "min_observations": _p("int", None, 1, 1000)}, "series", "Trailing rolling mean (valid-observation count >= min_observations)"),
    "rolling_std": FunctionSpec("rolling_std", "time_series", ("x",), {"window": _p("int", None, 2, 1000), "min_observations": _p("int", None, 2, 1000), "ddof": _p("int", 1, 0, 2)}, "series", "Trailing rolling sample std (ddof=1 default)"),
    "rolling_sum": FunctionSpec("rolling_sum", "time_series", ("x",), {"window": _p("int", None, 1, 1000), "min_observations": _p("int", None, 1, 1000)}, "series", "Trailing rolling sum"),
    "rolling_min": FunctionSpec("rolling_min", "time_series", ("x",), {"window": _p("int", None, 1, 1000), "min_observations": _p("int", None, 1, 1000)}, "series", "Trailing rolling min"),
    "rolling_max": FunctionSpec("rolling_max", "time_series", ("x",), {"window": _p("int", None, 1, 1000), "min_observations": _p("int", None, 1, 1000)}, "series", "Trailing rolling max"),
    "rolling_median": FunctionSpec("rolling_median", "time_series", ("x",), {"window": _p("int", None, 1, 1000), "min_observations": _p("int", None, 1, 1000)}, "series", "Trailing rolling median"),
    "rolling_rank": FunctionSpec("rolling_rank", "time_series", ("x",), {"window": _p("int", None, 2, 1000), "min_observations": _p("int", None, 2, 1000)}, "series", "Percentile rank of the current value within its trailing window"),
    "rolling_corr": FunctionSpec("rolling_corr", "time_series", ("x", "y"), {"window": _p("int", None, 2, 1000), "min_observations": _p("int", None, 3, 1000)}, "series", "Trailing rolling Pearson correlation over valid pairs"),
    "rolling_cov": FunctionSpec("rolling_cov", "time_series", ("x", "y"), {"window": _p("int", None, 2, 1000), "min_observations": _p("int", None, 3, 1000), "ddof": _p("int", 1, 0, 2)}, "series", "Trailing rolling sample covariance over valid pairs"),
    "rolling_beta": FunctionSpec("rolling_beta", "time_series", ("y", "x"), {"window": _p("int", None, 2, 1000), "min_observations": _p("int", None, 3, 1000)}, "series", "Trailing rolling OLS slope of y on x (single regressor, with intercept; valid pairs only)", True),
    "rolling_residual_std": FunctionSpec("rolling_residual_std", "time_series", ("y", "x"), {"window": _p("int", None, 3, 1000), "min_observations": _p("int", None, 3, 1000), "ddof": _p("int", 1, 0, 2), "add_constant": _p("bool", True)}, "series", "Trailing rolling OLS residual standard deviation of y on one or more regressors (variadic controls; with intercept by default; valid rows only)", True),
    "rolling_skew": FunctionSpec("rolling_skew", "time_series", ("x",), {"window": _p("int", None, 3, 1000), "min_observations": _p("int", None, 3, 1000)}, "series", "Trailing rolling sample skewness (moment ratio)"),
    "rolling_kurtosis": FunctionSpec("rolling_kurtosis", "time_series", ("x",), {"window": _p("int", None, 4, 1000), "min_observations": _p("int", None, 4, 1000)}, "series", "Trailing rolling excess kurtosis (Fisher)"),
    "exponential_mean": FunctionSpec("exponential_mean", "time_series", ("x",), {"window": _p("int", None, 1, 1000), "min_observations": _p("int", None, 1, 1000)}, "series", "Exponential moving average alpha = 2/(window+1), ignoring missing values"),
    # cross-section (per date)
    "rank": FunctionSpec("rank", "cross_section", ("x",), {}, "series", "Cross-sectional percentile rank [0,1], average ties, finite values only"),
    "percentile": FunctionSpec("percentile", "cross_section", ("x",), {}, "series", "Cross-sectional percentile rank [0,100], average ties"),
    "zscore": FunctionSpec("zscore", "cross_section", ("x",), {"min_names": _p("int", 2, 2, 100000)}, "series", "Cross-sectional z-score (population std, ddof=0)"),
    "normalize": FunctionSpec("normalize", "cross_section", ("x",), {"min_names": _p("int", 2, 2, 100000)}, "series", "Alias of cross-sectional z-score"),
    "winsorize": FunctionSpec("winsorize", "cross_section", ("x",), {"lower": _p("number", 0.01, 0.0, 0.5), "upper": _p("number", 0.99, 0.5, 1.0)}, "series", "Cross-sectional quantile winsorisation"),
    "quantile_group": FunctionSpec("quantile_group", "cross_section", ("x",), {"groups": _p("int", 10, 2, 100)}, "series", "Cross-sectional equal-count group id 1..groups (ascending)"),
    "group_rank": FunctionSpec("group_rank", "cross_section", ("x", "group"), {}, "series", "Percentile rank within date x group"),
    "neutralize": FunctionSpec("neutralize", "cross_section", ("x",), {"rank": _p("bool", True), "min_names": _p("int", 50, 2, 100000), "include_industry": _p("bool", False), "scale": _p("number", 100.0, 0.0, 1e9)}, "series", "Per-date cross-sectional rank-OLS (default) residualisation on controls; include_industry adds PIT industry dummies", True),
    "residualize": FunctionSpec("residualize", "cross_section", ("x",), {"rank": _p("bool", True), "min_names": _p("int", 50, 2, 100000), "include_industry": _p("bool", False), "scale": _p("number", 100.0, 0.0, 1e9)}, "series", "Alias of neutralize", True),
    "industry_neutralize": FunctionSpec("industry_neutralize", "cross_section", ("x",), {"rank": _p("bool", True), "min_names": _p("int", 50, 2, 100000), "scale": _p("number", 100.0, 0.0, 1e9)}, "series", "neutralize(x, industry)"),
    "market_cap_neutralize": FunctionSpec("market_cap_neutralize", "cross_section", ("x",), {"rank": _p("bool", True), "min_names": _p("int", 50, 2, 100000), "scale": _p("number", 100.0, 0.0, 1e9), "field": _p("str", "log_market_cap")}, "series", "neutralize(x, log market cap)"),
    "existing_factor": FunctionSpec("existing_factor", "alpha", (), {"factor": _p("str", None), "min_observations": _p("int", None, 1, 10000)}, "series", "Registered factor-library factor evaluated on the PIT panel (trading_days window mode)"),
}

POSITIONAL_PARAMS: dict[str, tuple[str, ...]] = {
    "lag": ("n",), "delta": ("n",), "pct_change": ("n",),
    "rolling_mean": ("window", "min_observations"),
    "rolling_std": ("window", "min_observations", "ddof"),
    "rolling_sum": ("window", "min_observations"),
    "rolling_min": ("window", "min_observations"),
    "rolling_max": ("window", "min_observations"),
    "rolling_median": ("window", "min_observations"),
    "rolling_rank": ("window", "min_observations"),
    "rolling_corr": ("window", "min_observations"),
    "rolling_cov": ("window", "min_observations", "ddof"),
    "rolling_beta": ("window", "min_observations"),
    "rolling_residual_std": ("window", "min_observations", "ddof", "add_constant"),
    "rolling_skew": ("window", "min_observations"),
    "rolling_kurtosis": ("window", "min_observations"),
    "exponential_mean": ("window", "min_observations"),
    "winsorize": ("lower", "upper"),
    "zscore": ("min_names",), "normalize": ("min_names",),
    "quantile_group": ("groups",),
    "clip": ("low", "high"),
}

_CROSS_SECTION_FUNCS = {k for k, v in FUNCTIONS.items() if v.category == "cross_section"}
_TIME_SERIES_FUNCS = {k for k, v in FUNCTIONS.items() if v.category == "time_series"}
_ARITH_FUNCS = {k for k, v in FUNCTIONS.items() if v.category == "arithmetic"}

# ------------------------------------------------------------------ tokenizer
_TOKEN_RE = re.compile(
    r"""\s*(?:(?P<string>"[^"]*"|'[^']*')|(?P<number>(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?)|(?P<ident>[A-Za-z_][A-Za-z0-9_]*)|(?P<op>[+\-*/^(),=]))"""
)


def _tokenize(text: str) -> list[tuple[str, str]]:
    pos = 0
    out: list[tuple[str, str]] = []
    while pos < len(text):
        m = _TOKEN_RE.match(text, pos)
        if not m:
            raise ExpressionError(f"unexpected character in expression at {pos}: {text[pos:pos+20]!r}")
        pos = m.end()
        if m.group("string") is not None:
            out.append(("string", m.group("string")[1:-1]))
        elif m.group("number") is not None:
            out.append(("number", m.group("number")))
        elif m.group("ident") is not None:
            out.append(("ident", m.group("ident")))
        elif m.group("op") is not None:
            out.append(("op", m.group("op")))
    return out


class _Parser:
    def __init__(self, tokens: list[tuple[str, str]], text: str, feature_names: set[str] | None = None):
        self.tokens = tokens
        self.i = 0
        self.text = text
        self.feature_names = set(feature_names or ())

    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.i] if self.i < len(self.tokens) else None

    def take(self) -> tuple[str, str]:
        tok = self.peek()
        if tok is None:
            raise ExpressionError(f"unexpected end of expression: {self.text!r}")
        self.i += 1
        return tok

    def expect_op(self, op: str) -> None:
        tok = self.take()
        if tok != ("op", op):
            raise ExpressionError(f"expected {op!r} at token {tok!r} in {self.text!r}")

    def parse(self) -> dict[str, Any]:
        node = self.expr()
        if self.peek() is not None:
            raise ExpressionError(f"trailing token {self.peek()!r} in {self.text!r}")
        return node

    def expr(self) -> dict[str, Any]:
        node = self.term()
        while self.peek() in (("op", "+"), ("op", "-")):
            op = self.take()[1]
            rhs = self.term()
            node = {"op": "add" if op == "+" else "subtract", "args": [node, rhs], "kwargs": {}}
        return node

    def term(self) -> dict[str, Any]:
        node = self.factor()
        while self.peek() in (("op", "*"), ("op", "/")):
            op = self.take()[1]
            rhs = self.factor()
            node = {"op": "multiply" if op == "*" else "divide", "args": [node, rhs], "kwargs": {}}
        return node

    def factor(self) -> dict[str, Any]:
        node = self.unary()
        if self.peek() == ("op", "^"):
            self.take()
            rhs = self.factor()
            node = {"op": "power", "args": [node, rhs], "kwargs": {}}
        return node

    def unary(self) -> dict[str, Any]:
        if self.peek() == ("op", "-"):
            self.take()
            return {"op": "negate", "args": [self.unary()], "kwargs": {}}
        if self.peek() == ("op", "+"):
            self.take()
            return self.unary()
        return self.primary()

    def primary(self) -> dict[str, Any]:
        tok = self.take()
        if tok[0] == "string":
            return {"op": "const", "value": tok[1]}
        if tok[0] == "number":
            val = float(tok[1])
            return {"op": "const", "value": int(val) if val.is_integer() else val}
        if tok[0] == "ident":
            name = tok[1]
            if self.peek() == ("op", "("):
                self.take()
                args: list[dict[str, Any]] = []
                kwargs: dict[str, Any] = {}
                if self.peek() != ("op", ")"):
                    while True:
                        # keyword arg: ident '=' expr
                        if self.peek() is not None and self.peek()[0] == "ident" and self.i + 1 < len(self.tokens) and self.tokens[self.i + 1] == ("op", "="):
                            key = self.take()[1]
                            self.take()  # '='
                            val = self.expr()
                            if val.get("op") == "const":
                                kwargs[key] = val["value"]
                            else:
                                raise ExpressionError(f"keyword argument {key} must be a literal in {self.text!r}")
                        else:
                            if kwargs:
                                raise ExpressionError(f"positional argument after keyword argument in {self.text!r}")
                            args.append(self.expr())
                        if self.peek() == ("op", ","):
                            self.take()
                            continue
                        break
                self.expect_op(")")
                return {"op": name, "args": args, "kwargs": kwargs}
            if name in ("true", "false"):
                return {"op": "const", "value": name == "true"}
            if name in FIELDS:
                return {"op": "field", "name": FIELD_ALIASES.get(name, name)}
            if name in self.feature_names:
                return {"op": "feature_ref", "name": name}
            raise ExpressionError(
                f"unknown field/function/feature {name!r} in expression {self.text!r} "
                "(not a registered field, function, or feature defined in spec.features)"
            )
        if tok == ("op", "("):
            node = self.expr()
            self.expect_op(")")
            return node
        raise ExpressionError(f"unexpected token {tok!r} in expression {self.text!r}")


def _validate_ast(node: Any, *, path: str = "root", feature_names: set[str] | None = None) -> dict[str, Any]:
    if isinstance(node, dict) and "op" not in node and "feature" in node:
        node = {"op": "feature_ref", "name": str(node["feature"])}
    if not isinstance(node, dict) or "op" not in node:
        raise ExpressionError(f"invalid AST node at {path}: expected mapping with 'op'")
    op = str(node["op"])
    if op == "feature_ref":
        name = str(node.get("name", ""))
        if feature_names is not None and name not in feature_names:
            raise ExpressionError(
                f"feature_ref {name!r} at {path} is not a defined feature/transform output",
                code="E_UNDEFINED_FEATURE",
            )
        if not name or not re.match(r"^[A-Za-z_][A-Za-z0-9_.-]*$", name):
            raise ExpressionError(f"invalid feature_ref name {name!r} at {path}")
        if name in FIELDS:
            raise ExpressionError(f"feature_ref {name!r} collides with a built-in field at {path}")
        return {"op": "feature_ref", "name": name}
    if op == "const":
        v = node.get("value")
        if not isinstance(v, (int, float, bool, str)):
            raise ExpressionError(f"const node at {path} requires numeric/bool/string value")
        if isinstance(v, float) and not math.isfinite(v):
            raise ExpressionError(f"const node at {path} must be finite")
        if isinstance(v, str) and not path.startswith("kwarg:"):
            raise ExpressionError(f"string literal at {path} is only allowed as a keyword parameter")
        return {"op": "const", "value": v}
    if op == "field":
        name = str(node.get("name", ""))
        if name not in FIELDS:
            raise ExpressionError(f"unknown field {name!r} at {path}", code="E_UNSUPPORTED_CAPABILITY")
        return {"op": "field", "name": name}
    if op not in FUNCTIONS:
        raise ExpressionError(f"unsupported expression function {op!r} at {path}", code="E_UNSUPPORTED_CAPABILITY")
    fs = FUNCTIONS[op]
    args = node.get("args")
    kwargs = node.get("kwargs") or {}
    if not isinstance(args, list):
        raise ExpressionError(f"{op}: args must be a list at {path}")
    if not isinstance(kwargs, dict):
        raise ExpressionError(f"{op}: kwargs must be a mapping at {path}")
    args = list(args)
    if not fs.variadic:
        extra_names = POSITIONAL_PARAMS.get(op, ())
        if len(args) < len(fs.args):
            raise ExpressionError(f"{op}: requires at least {len(fs.args)} positional arguments (got {len(args)}) at {path}")
        if len(args) > len(fs.args):
            extras = args[len(fs.args):]
            args = args[: len(fs.args)]
            if not extra_names or len(extras) > len(extra_names):
                raise ExpressionError(f"{op}: too many positional arguments (got {len(args) + len(extras)}) at {path}")
            for pname, val_node in zip(extra_names[: len(extras)], extras, strict=False):
                if pname in kwargs:
                    raise ExpressionError(f"{op}: parameter {pname!r} given both positionally and by keyword at {path}")
                if not isinstance(val_node, dict) or val_node.get("op") != "const":
                    raise ExpressionError(f"{op}: positional parameter {pname!r} must be a literal at {path}")
                kwargs = {**kwargs, pname: val_node["value"]}
    elif len(args) < len(fs.args):
        raise ExpressionError(f"{op}: requires at least {len(fs.args)} arguments (got {len(args)}) at {path}")
    kwargs = dict(kwargs)
    unknown_kw = set(kwargs) - set(fs.params)
    if unknown_kw:
        raise ExpressionError(f"{op}: unknown parameter(s) {sorted(unknown_kw)} at {path}")
    clean_kw: dict[str, Any] = {}
    for pname, pspec in fs.params.items():
        val = kwargs.get(pname, pspec["default"])
        if val is None:
            if pname in ("window",):
                raise ExpressionError(f"{op}: parameter {pname!r} is required at {path}")
            clean_kw[pname] = None
            continue
        t = pspec["type"]
        if t == "int":
            if isinstance(val, bool) or not isinstance(val, (int, float)) or float(val) != int(val):
                raise ExpressionError(f"{op}: parameter {pname!r} must be an integer (got {val!r}) at {path}")
            val = int(val)
        elif t == "number":
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
                raise ExpressionError(f"{op}: parameter {pname!r} must be a finite number (got {val!r}) at {path}")
            val = float(val)
        elif t == "bool":
            if not isinstance(val, bool):
                raise ExpressionError(f"{op}: parameter {pname!r} must be a boolean (got {val!r}) at {path}")
        elif t == "str":
            if not isinstance(val, str):
                raise ExpressionError(f"{op}: parameter {pname!r} must be a string (got {val!r}) at {path}")
            if pname == "field" and val not in FIELDS:
                raise ExpressionError(f"{op}: unknown field {val!r} at {path}", code="E_UNSUPPORTED_CAPABILITY")
        lo, hi = pspec.get("min"), pspec.get("max")
        if t in ("int", "number") and val is not None:
            if lo is not None and val < lo:
                raise ExpressionError(f"{op}: parameter {pname!r}={val} below minimum {lo} at {path}")
            if hi is not None and val > hi:
                raise ExpressionError(f"{op}: parameter {pname!r}={val} above maximum {hi} at {path}")
        clean_kw[pname] = val
    if op == "existing_factor":
        fac = clean_kw.get("factor")
        if not isinstance(fac, str) or not fac:
            raise ExpressionError(f"existing_factor requires 'factor' at {path}")
        try:
            from quantlab.factors.registry import normalize_factor

            clean_kw["factor"] = normalize_factor(fac)
        except Exception as exc:  # noqa: BLE001
            raise ExpressionError(f"unknown registered factor {fac!r} at {path}: {exc}", code="E_UNSUPPORTED_CAPABILITY") from exc
    if "window" in clean_kw:
        w = clean_kw.get("window")
        mo = clean_kw.get("min_observations")
        if mo is not None and int(mo) > int(w):
            raise ExpressionError(f"{op}: min_observations ({mo}) > window ({w}) at {path}")
    clean_args = [_validate_ast(a, path=f"{path}.{op}[{i}]", feature_names=feature_names) for i, a in enumerate(args)]
    return {"op": op, "args": clean_args, "kwargs": clean_kw}


def parse_expression(text: str, *, feature_names: set[str] | None = None) -> dict[str, Any]:
    """Parse a safe expression string into a canonical validated AST.

    ``feature_names`` enables references to previously defined features/transforms
    (canonical AST node ``{"op": "feature_ref", "name": ...}``).
    """
    if not isinstance(text, str) or not text.strip():
        raise ExpressionError("expression must be a non-empty string")
    if len(text) > 4000:
        raise ExpressionError("expression too long (>4000 chars)")
    tokens = _tokenize(text)
    if not tokens:
        raise ExpressionError("empty expression")
    raw = _Parser(tokens, text, feature_names=feature_names).parse()
    return _validate_ast(raw, feature_names=feature_names)


def normalize_expression(expr: Any, *, feature_names: set[str] | None = None) -> dict[str, Any]:
    """Normalize a string expression or structured YAML/JSON AST to canonical AST."""
    if isinstance(expr, str):
        return parse_expression(expr, feature_names=feature_names)
    if isinstance(expr, dict):
        # structured form: {op: rolling_std, args: [...], kwargs: {...}} or {op, inputs/params}
        node = dict(expr)
        if "inputs" in node and "args" not in node:
            node["args"] = node.pop("inputs")
        if "params" in node and "kwargs" not in node:
            node["kwargs"] = node.pop("params")
        if "func" in node and "op" not in node:
            node["op"] = node.pop("func")
        if "feature" in node and "op" not in node:
            return _validate_ast({"op": "feature_ref", "name": str(node["feature"])}, feature_names=feature_names)
        # compact structured form: {op: rolling_std, input: daily_return, window: 20}
        if "args" not in node:
            op = node.get("op")
            if op == "field" and "name" in node:
                return _validate_ast({"op": "field", "name": node["name"]})
            if op == "feature_ref" and "name" in node:
                return _validate_ast({"op": "feature_ref", "name": str(node["name"])}, feature_names=feature_names)
            if op in FUNCTIONS:
                fs = FUNCTIONS[op]
                args = []
                # allow "input"/"inputs" shorthand for single-input functions
                if "input" in node and len(fs.args) == 1:
                    args.append(node["input"])
                elif "inputs" in node:
                    args.extend(node["inputs"])
                kwargs = {k: v for k, v in node.items() if k not in ("op", "input", "inputs", "args", "kwargs")}
                return _validate_ast({"op": op, "args": args, "kwargs": kwargs}, feature_names=feature_names)
        return _validate_ast(node, feature_names=feature_names)
    raise ExpressionError(f"expression must be string or mapping, got {type(expr).__name__}")


def collect_feature_refs(ast: dict[str, Any]) -> list[str]:
    """All feature_ref names mentioned in an AST (sorted, unique)."""
    out: set[str] = set()

    def walk(node: dict[str, Any]) -> None:
        if node.get("op") == "feature_ref":
            out.add(str(node["name"]))
            return
        for a in node.get("args", []):
            walk(a)

    walk(ast)
    return sorted(out)


def expand_feature_refs(
    ast: dict[str, Any],
    feature_asts: dict[str, dict[str, Any]],
    *,
    _stack: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Recursively inline feature_ref nodes into a primitive AST.

    Detects undefined references, cycles, and feature names that collide with a
    built-in field. The expansion preserves trailing-only semantics (a feature
    is available at the close of day t just like its constituent fields) and is
    used for evaluation, dependency collection and truncation checks.
    """
    if ast.get("op") == "feature_ref":
        name = str(ast["name"])
        if name in FIELDS:
            raise ExpressionError(f"feature reference {name!r} collides with a built-in field", code="E_INVALID_SPEC")
        if name not in feature_asts:
            raise ExpressionError(f"undefined feature reference {name!r}", code="E_UNDEFINED_FEATURE")
        if name in _stack:
            chain = " -> ".join([*_stack, name])
            raise ExpressionError(f"cyclic feature reference detected: {chain}", code="E_CYCLE")
        return expand_feature_refs(feature_asts[name], feature_asts, _stack=(*_stack, name))
    out = dict(ast)
    if "args" in ast:
        out["args"] = [expand_feature_refs(a, feature_asts, _stack=_stack) for a in ast["args"]]
    return out


def feature_dependency_order(feature_asts: dict[str, dict[str, Any]]) -> list[str]:
    """Deterministic topological order (dependencies first); raises on cycles."""
    state: dict[str, int] = {}
    order: list[str] = []
    refs = {n: collect_feature_refs(a) for n, a in feature_asts.items()}

    def visit(n: str, stack: tuple[str, ...]) -> None:
        if n not in feature_asts:
            raise ExpressionError(f"undefined feature reference {n!r}", code="E_UNDEFINED_FEATURE")
        st = state.get(n, 0)
        if st == 1:
            chain = " -> ".join([*stack, n])
            raise ExpressionError(f"cyclic feature reference detected: {chain}", code="E_CYCLE")
        if st == 2:
            return
        state[n] = 1
        for r in refs.get(n, []):
            visit(r, (*stack, n))
        state[n] = 2
        order.append(n)

    for name in sorted(feature_asts):
        visit(name, ())
    return order


def canonical_expression(ast: dict[str, Any]) -> str:
    """Deterministic canonical JSON representation of an AST."""
    return json.dumps(ast, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def expression_hash(ast: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_expression(ast).encode("utf-8")).hexdigest()[:16]


def expression_deps(ast: dict[str, Any]) -> dict[str, Any]:
    """Collect fields, functions and max lookback of an AST."""
    fields: set[str] = set()
    funcs: set[str] = set()
    existing: list[str] = []
    feature_refs: set[str] = set()
    max_lag = 0
    cross_section = False

    def walk(node: dict[str, Any]) -> None:
        nonlocal max_lag, cross_section
        op = node["op"]
        if op == "field":
            fields.add(node["name"])
        elif op == "const":
            pass
        elif op == "feature_ref":
            feature_refs.add(str(node["name"]))
        else:
            funcs.add(op)
            if op == "existing_factor":
                fkw = node.get("kwargs") or {}
                if fkw.get("factor"):
                    existing.append(str(fkw["factor"]))
            kw = node.get("kwargs") or {}
            if op in _CROSS_SECTION_FUNCS:
                cross_section = True
            if op in ("lag", "delta", "pct_change"):
                max_lag = max(max_lag, int(kw.get("n", 1)))
            elif op.startswith("rolling_"):
                max_lag = max(max_lag, int(kw.get("window") or 0))
            elif op == "exponential_mean":
                max_lag = max(max_lag, int(kw.get("window") or 1))
            for a in node.get("args", []):
                walk(a)

    walk(ast)
    if existing:
        try:
            from quantlab.factors.base import get_default_registry

            reg = get_default_registry()
            for fid in existing:
                try:
                    defn = reg.get(fid)
                    max_lag = max(max_lag, int(getattr(defn, "lookback", None) or getattr(defn, "window", 0) or 0))
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001
            pass
    return {
        "fields": sorted(fields), "functions": sorted(funcs),
        "existing_factors": sorted(set(existing)), "feature_refs": sorted(feature_refs),
        "max_daily_lookback": max_lag, "cross_section": cross_section,
    }


# ---------------------------------------------------------------- panel eval
@dataclass
class EvalContext:
    """Lazy dense-field access over a loaded LLResearchPanel (daily PIT arrays)."""

    panel: Any
    _cache: dict[str, np.ndarray] = field(default_factory=dict)

    @property
    def n_days(self) -> int:
        return int(self.panel.n_days)

    @property
    def n_syms(self) -> int:
        return int(self.panel.n_syms)

    def field(self, name: str) -> np.ndarray:
        name = FIELD_ALIASES.get(name, name)
        if name in self._cache:
            return self._cache[name]
        p = self.panel
        if name == "close":
            arr = p.adj_close.astype(np.float64, copy=False)
            arr = np.where(p.valid & np.isfinite(arr) & (arr > 0), arr, np.nan)
        elif name == "raw_close":
            arr = np.where(p.valid & np.isfinite(p.close) & (p.close > 0), p.close.astype(np.float64), np.nan)
        elif name == "open":
            arr = _raw_open(p)
        elif name == "adj_open":
            arr = np.where(p.valid & np.isfinite(p.adj_open) & (p.adj_open > 0), p.adj_open.astype(np.float64), np.nan)
        elif name == "high":
            arr = _bars_col(p, "high")
        elif name == "low":
            arr = _bars_col(p, "low")
        elif name == "volume":
            arr = np.where(p.valid, p.volume.astype(np.float64), np.nan)
        elif name == "amount":
            arr = np.where(p.valid, p.amount.astype(np.float64), np.nan)
        elif name == "turnover_rate_pct":
            arr = _bars_col(p, "turnover_rate_pct")
        elif name == "daily_return":
            c = self.field("close")
            prev = np.full_like(c, np.nan)
            prev[1:] = c[:-1]
            with np.errstate(divide="ignore", invalid="ignore"):
                arr = np.where((prev > 0) & np.isfinite(c), c / prev - 1.0, np.nan)
        elif name in ("market_cap", "log_market_cap", "float_market_cap", "log_float_market_cap"):
            arr = _factor_dense(p, name)
        elif name == "market_return":
            dr = np.asarray(self.field("daily_return"), dtype=np.float64)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                m = np.nanmean(dr, axis=1) if dr.size else np.full(dr.shape[0], np.nan)
            arr = np.repeat(m[:, None], dr.shape[1], axis=1) if dr.ndim == 2 else m
        elif name == "listing_age":
            arr = _factor_dense(p, "listing_age")
        elif name == "industry":
            arr = p.industry_code.astype(np.float64)
            arr = np.where(arr > 0, arr, np.nan)
        else:
            raise ExpressionError(f"field {name!r} is not supported by the evaluator", code="E_UNSUPPORTED_CAPABILITY")
        arr = np.asarray(arr, dtype=np.float64)
        self._cache[name] = arr
        return arr

    def existing_factor(self, factor: str, *, min_observations: int | None = None) -> np.ndarray:
        key = f"__factor__:{factor}:{min_observations}"
        if key in self._cache:
            return self._cache[key]
        arr = self.panel.factor_dense(
            factor, window_mode="trading_days", max_calendar_span=None,
            parameters={"min_observations": min_observations} if min_observations is not None else None,
        )
        out = np.asarray(arr, dtype=np.float64)
        out = np.where(np.isfinite(out), out, np.nan)
        self._cache[key] = out
        return out


def _raw_open(panel: Any) -> np.ndarray:
    prepared = panel.reference.get("prepared") if isinstance(panel.reference, dict) else None
    if prepared is None:
        return np.full((panel.n_days, panel.n_syms), np.nan, dtype=np.float64)
    import polars as pl

    out = np.full((panel.n_days, panel.n_syms), np.nan, dtype=np.float64)
    date_map = pl.DataFrame({"date": panel.calendar, "row": np.arange(panel.n_days, dtype=np.int64)})
    sym_map = pl.DataFrame({"symbol": panel.symbols, "col": np.arange(panel.n_syms, dtype=np.int64)})
    j = prepared.select("symbol", "date", "open").join(date_map, on="date", how="inner").join(sym_map, on="symbol", how="inner")
    if j.height:
        out[j["row"].to_numpy(), j["col"].to_numpy()] = j["open"].to_numpy().astype(np.float64)
    return np.where(panel.valid & np.isfinite(out) & (out > 0), out, np.nan)


def _bars_col(panel: Any, col: str) -> np.ndarray:
    prepared = panel.reference.get("prepared") if isinstance(panel.reference, dict) else None
    out = np.full((panel.n_days, panel.n_syms), np.nan, dtype=np.float64)
    if prepared is None or col not in getattr(prepared, "columns", []):
        return out
    import polars as pl

    date_map = pl.DataFrame({"date": panel.calendar, "row": np.arange(panel.n_days, dtype=np.int64)})
    sym_map = pl.DataFrame({"symbol": panel.symbols, "col": np.arange(panel.n_syms, dtype=np.int64)})
    j = prepared.select("symbol", "date", col).join(date_map, on="date", how="inner").join(sym_map, on="symbol", how="inner")
    if j.height:
        out[j["row"].to_numpy(), j["col"].to_numpy()] = j[col].to_numpy().astype(np.float64)
    return np.where(panel.valid & np.isfinite(out), out, np.nan)


def _factor_dense(panel: Any, name: str) -> np.ndarray:
    arr = panel.factor_dense(name, window_mode="trading_days", max_calendar_span=None)
    out = np.asarray(arr, dtype=np.float64)
    return np.where(np.isfinite(out), out, np.nan)


# -------------------------------------------------------- numeric helpers
def _apply_binary(a: np.ndarray | float, b: np.ndarray | float, fn: Any) -> np.ndarray | float:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return fn(float(a), float(b))
    arr_a, arr_b = np.broadcast_arrays(np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64))
    with np.errstate(all="ignore"):
        out = fn(arr_a, arr_b)
    out = np.asarray(out, dtype=np.float64)
    out[~np.isfinite(out)] = np.nan
    return out


def _apply_unary(a: np.ndarray | float, fn: Any) -> np.ndarray | float:
    if isinstance(a, (int, float)):
        v = fn(float(a))
        return v if math.isfinite(v) else float("nan")
    arr = np.asarray(a, dtype=np.float64)
    with np.errstate(all="ignore"):
        out = fn(arr)
    out = np.asarray(out, dtype=np.float64)
    out[~np.isfinite(out)] = np.nan
    return out


def _as_array(x: np.ndarray | float, n_days: int, n_syms: int) -> np.ndarray:
    if isinstance(x, (int, float)):
        return np.full((n_days, n_syms), float(x), dtype=np.float64)
    return np.asarray(x, dtype=np.float64)


def _rank01_row(row: np.ndarray) -> np.ndarray:
    """Average-tie percentile rank in [0,1] over finite values (NaN preserved)."""
    out = np.full(row.shape, np.nan, dtype=np.float64)
    ok = np.isfinite(row)
    n = int(ok.sum())
    if n == 0:
        return out
    vals = row[ok]
    order = np.argsort(vals, kind="mergesort")
    sorted_vals = vals[order]
    ranks = np.empty(n, dtype=np.float64)
    # average ties
    i = 0
    while i < n:
        j = i + 1
        while j < n and sorted_vals[j] == sorted_vals[i]:
            j += 1
        ranks[i:j] = 0.5 * (i + j - 1)
        i = j
    inv = np.empty(n, dtype=np.int64)
    inv[order] = np.arange(n)
    out[ok] = ranks[inv] / max(n - 1, 1)
    return out


def _rolling_pairs(x: np.ndarray, window: int) -> np.ndarray:
    """View [n-w+1, n_syms, w] of trailing windows (no copy)."""
    return np.lib.stride_tricks.sliding_window_view(x, window, axis=0)


def _rolling_chunked(x: np.ndarray, window: int, min_obs: int, fn: Any, *, chunk: int = 256) -> np.ndarray:
    n_days, n_syms = x.shape
    out = np.full((n_days, n_syms), np.nan, dtype=np.float64)
    if n_days < window:
        return out
    for lo in range(0, n_syms, chunk):
        hi = min(lo + chunk, n_syms)
        block = x[:, lo:hi]
        win = np.lib.stride_tricks.sliding_window_view(block, window, axis=0)  # [T, cols, w]
        res = fn(win)  # [T, cols]
        valid = np.sum(np.isfinite(win), axis=2) >= int(min_obs)
        res = np.where(valid, res, np.nan)
        out[window - 1 :, lo:hi] = res
    return out


def _cumsum_rolling(x: np.ndarray, window: int, min_obs: int, *, mode: str = "mean", ddof: int = 1) -> np.ndarray:
    """Fast trailing rolling mean/std/sum via chunked cumulative sums (NaN-aware)."""
    n_days, n_syms = x.shape
    out = np.full((n_days, n_syms), np.nan, dtype=np.float64)
    if n_days < window:
        return out
    for lo in range(0, n_syms, 512):
        hi = min(lo + 512, n_syms)
        blk = x[:, lo:hi]
        valid = np.isfinite(blk)
        if mode == "sum":
            y = np.where(valid, blk, 0.0)
            cs = np.vstack([np.zeros((1, hi - lo)), np.cumsum(y, axis=0)])
            cnt = np.vstack([np.zeros((1, hi - lo)), np.cumsum(valid.astype(np.int64), axis=0)])
            wsum = cs[window:] - cs[:-window]
            wcnt = cnt[window:] - cnt[:-window]
            res = np.where(wcnt >= min_obs, wsum, np.nan)
            out[window - 1 :, lo:hi] = res
        else:
            if mode == "std":
                # center each column on a robust anchor to limit cancellation
                finite = np.where(valid, blk, np.nan)
                anchor = np.nanmedian(finite, axis=0)
                anchor = np.where(np.isfinite(anchor), anchor, 0.0)
                z = np.where(valid, blk - anchor[None, :], 0.0)
            else:
                z = np.where(valid, blk, 0.0)
            s1 = np.vstack([np.zeros((1, hi - lo)), np.cumsum(z, axis=0)])
            cnt = np.vstack([np.zeros((1, hi - lo)), np.cumsum(valid.astype(np.int64), axis=0)])
            wsum = s1[window:] - s1[:-window]
            wcnt = cnt[window:] - cnt[:-window]
            with np.errstate(divide="ignore", invalid="ignore"):
                mean = np.where(wcnt > 0, wsum / np.maximum(wcnt, 1), np.nan)
            if mode == "mean":
                res = np.where(wcnt >= min_obs, mean, np.nan)
            else:
                s2 = np.vstack([np.zeros((1, hi - lo)), np.cumsum(z * z, axis=0)])
                wsum2 = s2[window:] - s2[:-window]
                denom = np.where(wcnt > ddof, wcnt - ddof, np.nan)
                with np.errstate(divide="ignore", invalid="ignore"):
                    m2 = wsum2 - wcnt * mean * mean
                    var = np.maximum(m2, 0.0) / denom
                    res = np.where(wcnt >= max(min_obs, ddof + 1), np.sqrt(var), np.nan)
            out[window - 1 :, lo:hi] = res
    return out


def _rolling_corr_cov(x: np.ndarray, y: np.ndarray, window: int, min_obs: int, *, ddof: int, corr: bool) -> np.ndarray:
    n_days, n_syms = x.shape
    out = np.full((n_days, n_syms), np.nan, dtype=np.float64)
    if n_days < window:
        return out
    for lo in range(0, n_syms, 256):
        hi = min(lo + 256, n_syms)
        bx = x[:, lo:hi]
        by = y[:, lo:hi]
        pair_ok = np.isfinite(bx) & np.isfinite(by)
        # anchors per column over valid pairs
        bxv = np.where(pair_ok, bx, np.nan)
        byv = np.where(pair_ok, by, np.nan)
        ax = np.nanmedian(bxv, axis=0)
        ay = np.nanmedian(byv, axis=0)
        ax = np.where(np.isfinite(ax), ax, 0.0)
        ay = np.where(np.isfinite(ay), ay, 0.0)
        xs = np.where(pair_ok, bx - ax[None, :], 0.0)
        ys = np.where(pair_ok, by - ay[None, :], 0.0)
        cnt = np.vstack([np.zeros((1, hi - lo)), np.cumsum(pair_ok.astype(np.int64), axis=0)])
        sx = np.vstack([np.zeros((1, hi - lo)), np.cumsum(xs, axis=0)])
        sy = np.vstack([np.zeros((1, hi - lo)), np.cumsum(ys, axis=0)])
        sxx = np.vstack([np.zeros((1, hi - lo)), np.cumsum(xs * xs, axis=0)])
        syy = np.vstack([np.zeros((1, hi - lo)), np.cumsum(ys * ys, axis=0)])
        sxy = np.vstack([np.zeros((1, hi - lo)), np.cumsum(xs * ys, axis=0)])
        c = cnt[window:] - cnt[:-window]
        mx = (sx[window:] - sx[:-window]) / np.maximum(c, 1)
        my = (sy[window:] - sy[:-window]) / np.maximum(c, 1)
        cov_num = (sxy[window:] - sxy[:-window]) - c * mx * my
        vx = (sxx[window:] - sxx[:-window]) - c * mx * mx
        vy = (syy[window:] - syy[:-window]) - c * my * my
        ok = c >= max(min_obs, 2 if corr else ddof + 1)
        with np.errstate(divide="ignore", invalid="ignore"):
            if corr:
                res = cov_num / np.sqrt(np.maximum(vx, 0.0) * np.maximum(vy, 0.0))
            else:
                res = cov_num / np.maximum(c - ddof, 1)
        res = np.where(ok & np.isfinite(res), res, np.nan)
        out[window - 1 :, lo:hi] = res
    return out


def _rolling_median_min_max(x: np.ndarray, window: int, min_obs: int, mode: str) -> np.ndarray:
    def fn(win: np.ndarray) -> np.ndarray:
        if mode == "median":
            return np.nanmedian(win, axis=2)
        if mode == "min":
            return np.nanmin(win, axis=2)
        return np.nanmax(win, axis=2)

    # nanmin/nanmax warn on all-NaN slices; mask afterwards
    with np.errstate(all="ignore"):
        out = _rolling_chunked(x, window, min_obs, fn)
    return out


def _rolling_rank(x: np.ndarray, window: int, min_obs: int) -> np.ndarray:
    n_days, n_syms = x.shape
    out = np.full((n_days, n_syms), np.nan, dtype=np.float64)
    if n_days < window:
        return out
    for lo in range(0, n_syms, 256):
        hi = min(lo + 256, n_syms)
        blk = x[:, lo:hi]
        win = np.lib.stride_tricks.sliding_window_view(blk, window, axis=0)
        cur = win[:, :, -1]
        valid = np.isfinite(win)
        cnt = valid.sum(axis=2)
        less = (valid & (win < cur[:, :, None])).sum(axis=2)
        equal = (valid & (win == cur[:, :, None])).sum(axis=2)
        with np.errstate(divide="ignore", invalid="ignore"):
            res = (less + 0.5 * equal) / np.maximum(cnt, 1)
        ok = (cnt >= min_obs) & np.isfinite(cur)
        out[window - 1 :, lo:hi] = np.where(ok, res, np.nan)
    return out


def _rolling_moments(x: np.ndarray, window: int, min_obs: int, *, kurt: bool) -> np.ndarray:
    n_days, n_syms = x.shape
    out = np.full((n_days, n_syms), np.nan, dtype=np.float64)
    if n_days < window:
        return out
    for lo in range(0, n_syms, 256):
        hi = min(lo + 256, n_syms)
        blk = x[:, lo:hi]
        win = np.lib.stride_tricks.sliding_window_view(blk, window, axis=0)
        valid = np.isfinite(win)
        cnt = valid.sum(axis=2)
        with np.errstate(all="ignore"):
            mean = np.nanmean(win, axis=2)
            dev = win - mean[:, :, None]
            m2 = np.nanmean(dev * dev, axis=2)
            if kurt:
                m4 = np.nanmean(dev**4, axis=2)
                res = m4 / np.maximum(m2 * m2, 1e-300) - 3.0
                min_needed = max(min_obs, 4)
            else:
                m3 = np.nanmean(dev**3, axis=2)
                res = m3 / np.maximum(m2 ** 1.5, 1e-300)
                min_needed = max(min_obs, 3)
        ok = (cnt >= min_needed) & np.isfinite(res)
        out[window - 1 :, lo:hi] = np.where(ok, res, np.nan)
    return out


def _ewm(x: np.ndarray, window: int, min_obs: int) -> np.ndarray:
    n_days, n_syms = x.shape
    alpha = 2.0 / (float(window) + 1.0)
    out = np.full((n_days, n_syms), np.nan, dtype=np.float64)
    state = np.full(n_syms, np.nan, dtype=np.float64)
    count = np.zeros(n_syms, dtype=np.int64)
    for t in range(n_days):
        row = x[t]
        ok = np.isfinite(row)
        prev = state.copy()
        upd = np.where(ok, np.where(np.isfinite(prev), alpha * row + (1 - alpha) * prev, row), prev)
        state = upd
        count = np.where(ok, count + 1, count)
        out[t] = np.where(ok & (count >= min_obs), state, np.where(np.isfinite(state) & (count >= min_obs), state, np.nan))
    return out


def _cross_section_apply(x: np.ndarray, fn: Any) -> np.ndarray:
    out = np.empty_like(x, dtype=np.float64)
    for t in range(x.shape[0]):
        out[t] = fn(x[t])
    return out


def _cs_zscore(row: np.ndarray, min_names: int) -> np.ndarray:
    out = np.full(row.shape, np.nan, dtype=np.float64)
    ok = np.isfinite(row)
    n = int(ok.sum())
    if n < min_names:
        return out
    vals = row[ok]
    mu = float(vals.mean())
    sd = float(vals.std(ddof=0))
    if sd <= 0 or not math.isfinite(sd):
        out[ok] = 0.0
        return out
    out[ok] = (vals - mu) / sd
    return out


def _cs_winsorize(row: np.ndarray, lower: float, upper: float) -> np.ndarray:
    out = np.full(row.shape, np.nan, dtype=np.float64)
    ok = np.isfinite(row)
    if ok.sum() == 0:
        return out
    lo = float(np.quantile(row[ok], lower))
    hi = float(np.quantile(row[ok], upper))
    out[ok] = np.clip(row[ok], lo, hi)
    return out


def _cs_quantile_group(row: np.ndarray, groups: int) -> np.ndarray:
    out = np.full(row.shape, np.nan, dtype=np.float64)
    ok = np.isfinite(row)
    n = int(ok.sum())
    if n < groups:
        return out
    vals = row[ok]
    order = np.argsort(vals, kind="mergesort")
    gid = np.empty(n, dtype=np.float64)
    # equal-count groups using rank position
    rank = np.arange(n, dtype=np.float64)
    g = np.floor(rank * groups / n).astype(np.int64)
    gid[order] = g + 1
    out[ok] = gid
    return out


def _cs_group_rank(row_x: np.ndarray, row_g: np.ndarray) -> np.ndarray:
    out = np.full(row_x.shape, np.nan, dtype=np.float64)
    for g in np.unique(row_g[np.isfinite(row_g)]):
        mask = (row_g == g) & np.isfinite(row_x)
        idx = np.flatnonzero(mask)
        if len(idx) == 0:
            continue
        r = _rank01_row(row_x[idx])
        out[idx] = r
    return out


# -------------------------------------------------------- neutralization
@dataclass
class NeutralizeResult:
    values: np.ndarray
    stats: dict[str, Any]


def neutralize_arrays(
    y_dense: np.ndarray,
    control_dense: list[np.ndarray],
    *,
    panel: Any | None = None,
    include_industry: bool = False,
    use_rank: bool = True,
    min_names: int = 50,
    scale: float = 100.0,
    rows: np.ndarray | None = None,
    eligibility: np.ndarray | None = None,
) -> NeutralizeResult:
    """Per-date cross-sectional OLS residualisation (then-known data only).

    Default matches Phase 4 study convention: y and controls are cross-sectional
    percentile-ranked per date, OLS with intercept (and PIT industry dummies),
    residuals scaled by ``scale``.  ``rows`` restricts computation/output to the
    given calendar rows (values outside remain NaN).
    """
    n_days, n_syms = y_dense.shape
    if rows is not None:
        mask_rows = np.zeros(n_days, dtype=bool)
        mask_rows[np.asarray(rows, dtype=np.int64)] = True
    else:
        mask_rows = np.ones(n_days, dtype=bool)
    out = np.full((n_days, n_syms), np.nan, dtype=np.float64)
    ind = panel.industry_code if (include_industry and panel is not None) else None
    n_used: list[int] = []
    for t in range(n_days):
        if not mask_rows[t]:
            continue
        y = y_dense[t]
        ok = np.isfinite(y)
        for c in control_dense:
            ok &= np.isfinite(c[t])
        if ind is not None:
            ok &= np.isfinite(ind[t]) | (ind[t] >= 0)
        if eligibility is not None:
            ok &= eligibility[t]
        n_ok = int(ok.sum())
        if n_ok < min_names:
            continue
        cols: list[np.ndarray] = []
        if ind is not None:
            codes = ind[t][ok].astype(np.int64)
            # one-hot for every positive PIT industry category; unknown (code <= 0)
            # gets all-zero industry columns (not a baseline category), matching
            # the Phase 3.5 risk-cache industry exposure encoding.
            for code in np.unique(codes):
                if int(code) < 0 or not np.isfinite(code):
                    continue
                cols.append((codes == code).astype(np.float64))
        for c in control_dense:
            v = c[t][ok].astype(np.float64)
            if use_rank:
                v = _rank01_row(v) if np.std(v) > 0 else np.zeros_like(v)
            cols.append(v)
        yv = _rank01_row(y[ok]) if use_rank else y[ok].astype(np.float64)
        X = np.column_stack([np.ones(n_ok, dtype=np.float64), *cols]) if cols else np.ones((n_ok, 1))
        keep = [0]
        for j in range(1, X.shape[1]):
            if np.std(X[:, j]) > 1e-12:
                keep.append(j)
        X = X[:, keep]
        beta, *_ = np.linalg.lstsq(X, yv, rcond=None)
        resid = yv - X @ beta
        out[t][ok] = resid * float(scale) if use_rank else resid
        n_used.append(n_ok)
    stats = {
        "method": "per-date cross-sectional rank-OLS residualization" if use_rank else "per-date OLS",
        "include_industry": bool(include_industry),
        "use_rank": bool(use_rank),
        "min_names": int(min_names),
        "scale": float(scale),
        "n_dates": int(len(n_used)),
        "mean_valid_names": float(np.mean(n_used)) if n_used else None,
        "min_valid_names": int(np.min(n_used)) if n_used else None,
        "max_valid_names": int(np.max(n_used)) if n_used else None,
    }
    return NeutralizeResult(values=out, stats=stats)


def _rolling_regression(
    y: np.ndarray,
    controls: list[np.ndarray],
    w: int,
    min_obs: int,
    *,
    ddof: int = 1,
    add_constant: bool = True,
    beta_only: bool = False,
) -> np.ndarray:
    """Trailing rolling OLS per symbol: slope (beta_only) or residual std.

    Valid rows require y and all controls finite; rows are time-aligned within
    the trailing window only (no future data). Returns NaN where the window has
    fewer than ``min_obs`` valid rows or degenerate design. Single-control
    regressions use a vectorised closed-form solution over symbols per day;
    multiple controls fall back to per-symbol lstsq.
    """
    n_days, n_syms = y.shape
    out = np.full((n_days, n_syms), np.nan, dtype=np.float64)
    k = len(controls)
    need = max(int(min_obs), k + (2 if add_constant else 1) if not beta_only else 3)
    if k == 1:
        x = controls[0]
        for t in range(w - 1, n_days):
            yw = y[t - w + 1: t + 1]
            xw = x[t - w + 1: t + 1]
            ok = np.isfinite(yw) & np.isfinite(xw)
            cnt = ok.sum(axis=0)
            if not np.any(cnt >= need):
                continue
            n = np.maximum(cnt, 1)
            yz = np.where(ok, yw, 0.0)
            xz = np.where(ok, xw, 0.0)
            my = yz.sum(axis=0) / n
            mx = xz.sum(axis=0) / n
            dy = np.where(ok, yw - my[None, :], 0.0)
            dx = np.where(ok, xw - mx[None, :], 0.0)
            sxy = (dx * dy).sum(axis=0)
            sxx = (dx * dx).sum(axis=0)
            if beta_only:
                v = np.where(sxx > 1e-18, sxy / np.where(sxx > 1e-18, sxx, 1.0), np.nan)
                out[t] = np.where((cnt >= need) & (sxx > 1e-18), v, np.nan)
            else:
                slope = np.where(sxx > 1e-18, sxy / np.where(sxx > 1e-18, sxx, 1.0), 0.0)
                intercept = my - slope * mx
                resid = np.where(ok, yw - (intercept[None, :] + slope[None, :] * xw), 0.0)
                sse = (resid ** 2).sum(axis=0)
                denom = cnt - (2 if add_constant else 1) - ddof
                with np.errstate(divide="ignore", invalid="ignore"):
                    val = np.where((cnt >= need) & (denom > 0), np.sqrt(np.maximum(sse / np.maximum(denom, 1), 0.0)), np.nan)
                if not add_constant:
                    # without intercept: centred residuals are wrong formula; fall back below for rare case
                    val = np.full(n_syms, np.nan)
                out[t] = val
        if add_constant or beta_only:
            return out
        out = np.full((n_days, n_syms), np.nan, dtype=np.float64)
    for t in range(w - 1, n_days):
        yw = y[t - w + 1 : t + 1]
        cw = [c[t - w + 1 : t + 1] for c in controls]
        for c in range(n_syms):
            yy = yw[:, c]
            ok = np.isfinite(yy)
            for cc in cw:
                ok &= np.isfinite(cc[:, c])
            n_ok = int(ok.sum())
            if n_ok < need:
                continue
            yv = yy[ok].astype(np.float64)
            if beta_only:
                xv = cw[0][ok, c].astype(np.float64)
                if add_constant:
                    xv = xv - xv.mean()
                    yv = yv - yv.mean()
                vx = float(np.dot(xv, xv))
                if vx <= 1e-18:
                    continue
                out[t, c] = float(np.dot(xv, yv) / vx)
                continue
            cols = []
            if add_constant:
                cols.append(np.ones(n_ok, dtype=np.float64))
            for cc in cw:
                cols.append(cc[ok, c].astype(np.float64))
            X = np.column_stack(cols)
            if X.shape[1] >= n_ok:
                continue
            beta, *_ = np.linalg.lstsq(X, yv, rcond=None)
            resid = yv - X @ beta
            denom = n_ok - (X.shape[1] if add_constant else 0) - ddof
            if denom <= 0:
                continue
            out[t, c] = float(np.sqrt(max(float(np.dot(resid, resid)) / denom, 0.0)))
    return out


# ---------------------------------------------------------------- evaluator
class Evaluator:
    def __init__(
        self, ctx: EvalContext, feature_arrays: dict[str, np.ndarray] | None = None,
        eligibility: np.ndarray | None = None,
    ):
        self.ctx = ctx
        self.feature_arrays = feature_arrays or {}
        self.eligibility = eligibility
        self._node_cache: dict[str, np.ndarray | float] = {}
        self.industry: np.ndarray | None = None

    def eval(self, ast: dict[str, Any]) -> np.ndarray | float:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            return self._eval(_validate_ast(ast))

    def _eval(self, node: dict[str, Any]) -> np.ndarray | float:
        key = canonical_expression(node)
        if key in self._node_cache:
            return self._node_cache[key]
        op = node["op"]
        if op == "const":
            res: np.ndarray | float = float(node["value"])
            self._node_cache[key] = res
            return res
        if op == "field":
            arr = self.ctx.field(node["name"])
            self._node_cache[key] = arr
            return arr
        if op == "feature_ref":
            name = str(node["name"])
            if name not in self.feature_arrays:
                raise ExpressionError(
                    f"feature reference {name!r} was not evaluated before use", code="E_UNDEFINED_FEATURE"
                )
            arr = self.feature_arrays[name]
            self._node_cache[key] = arr
            return arr
        kwargs = node.get("kwargs") or {}
        if op == "existing_factor":
            arr = self.ctx.existing_factor(str(kwargs["factor"]), min_observations=kwargs.get("min_observations"))
            self._node_cache[key] = arr
            return arr
        args = [self._eval(a) for a in node.get("args", [])]
        kw = kwargs
        res = self._call(op, args, kw)
        self._node_cache[key] = res
        return res

    def _arr(self, x: np.ndarray | float) -> np.ndarray:
        return _as_array(x, self.ctx.n_days, self.ctx.n_syms)

    def _call(self, op: str, args: list[Any], kw: dict[str, Any]) -> np.ndarray | float:
        if op == "add":
            out = args[0]
            for a in args[1:]:
                out = _apply_binary(out, a, lambda x, y: x + y)
            return out
        if op == "multiply":
            out = args[0]
            for a in args[1:]:
                out = _apply_binary(out, a, lambda x, y: x * y)
            return out
        if op == "subtract":
            return _apply_binary(args[0], args[1], lambda x, y: x - y)
        if op == "divide":
            return _apply_binary(args[0], args[1], lambda x, y: np.where(y != 0, x / y, np.nan))
        if op == "negate":
            return _apply_unary(args[0], lambda x: -x)
        if op == "log":
            return _apply_unary(args[0], lambda x: np.where(x > 0, np.log(x), np.nan))
        if op == "abs":
            return _apply_unary(args[0], lambda x: np.abs(x))
        if op == "sign":
            return _apply_unary(args[0], lambda x: np.sign(x))
        if op == "clip":
            lo, hi = kw.get("low"), kw.get("high")
            if lo is None and hi is None:
                raise ExpressionError("clip requires low and/or high")

            def _clip(x: np.ndarray) -> np.ndarray:
                y = x.copy()
                if lo is not None:
                    y = np.where(y < lo, lo, y)
                if hi is not None:
                    y = np.where(y > hi, hi, y)
                return y

            return _apply_unary(args[0], _clip)
        if op == "power":
            return _apply_binary(args[0], args[1], lambda x, y: np.power(x, y))
        if op == "conditional":
            cond = self._arr(args[0])
            a = self._arr(args[1])
            b = self._arr(args[2])
            out = np.where(cond > 0, a, b)
            return np.where(np.isfinite(out), out, np.nan)
        if op == "maximum":
            return _apply_binary(args[0], args[1], np.fmax)
        if op == "minimum":
            return _apply_binary(args[0], args[1], np.fmin)
        if op == "lag":
            x = self._arr(args[0])
            n = int(kw.get("n", 1))
            out = np.full_like(x, np.nan)
            if n < x.shape[0]:
                out[n:] = x[: -n]
            return out
        if op == "delta":
            x = self._arr(args[0])
            n = int(kw.get("n", 1))
            lag = np.full_like(x, np.nan)
            if n < x.shape[0]:
                lag[n:] = x[: -n]
            with np.errstate(invalid="ignore"):
                out = x - lag
            return np.where(np.isfinite(out), out, np.nan)
        if op == "pct_change":
            x = self._arr(args[0])
            n = int(kw.get("n", 1))
            lag = np.full_like(x, np.nan)
            if n < x.shape[0]:
                lag[n:] = x[: -n]
            with np.errstate(divide="ignore", invalid="ignore"):
                out = np.where((lag > 0) & np.isfinite(x), x / lag - 1.0, np.nan)
            return out
        if op in _TIME_SERIES_FUNCS:
            x = self._arr(args[0])
            w = int(kw.get("window"))
            min_obs = int(kw.get("min_observations") or w)
            if op == "rolling_mean":
                return _cumsum_rolling(x, w, min_obs, mode="mean")
            if op == "rolling_sum":
                return _cumsum_rolling(x, w, min_obs, mode="sum")
            if op == "rolling_std":
                return _cumsum_rolling(x, w, min_obs, mode="std", ddof=int(kw.get("ddof", 1)))
            if op == "rolling_min":
                return _rolling_median_min_max(x, w, min_obs, "min")
            if op == "rolling_max":
                return _rolling_median_min_max(x, w, min_obs, "max")
            if op == "rolling_median":
                return _rolling_median_min_max(x, w, min_obs, "median")
            if op == "rolling_rank":
                return _rolling_rank(x, w, min_obs)
            if op == "rolling_corr":
                y = self._arr(args[1])
                return _rolling_corr_cov(x, y, w, min_obs, ddof=0, corr=True)
            if op == "rolling_cov":
                y = self._arr(args[1])
                return _rolling_corr_cov(x, y, w, min_obs, ddof=int(kw.get("ddof", 1)), corr=False)
            if op == "rolling_skew":
                return _rolling_moments(x, w, min_obs, kurt=False)
            if op == "rolling_kurtosis":
                return _rolling_moments(x, w, min_obs, kurt=True)
            if op == "exponential_mean":
                return _ewm(x, w, min_obs)
            if op == "rolling_beta":
                y2 = self._arr(args[1])
                return _rolling_regression(x, [y2], w, min_obs, beta_only=True)
            if op == "rolling_residual_std":
                ctrls = [self._arr(a) for a in args[1:]]
                return _rolling_regression(
                    x, ctrls, w, min_obs, ddof=int(kw.get("ddof", 1)),
                    add_constant=bool(kw.get("add_constant", True)),
                )
        if op in _CROSS_SECTION_FUNCS:
            x = self._arr(args[0]).copy()
            if op == "rank":
                return _cross_section_apply(x, _rank01_row)
            if op == "percentile":
                return _cross_section_apply(x, _rank01_row) * 100.0
            if op in ("zscore", "normalize"):
                mn = int(kw.get("min_names", 2))
                return _cross_section_apply(x, lambda r: _cs_zscore(r, mn))
            if op == "winsorize":
                lo, hi = float(kw.get("lower", 0.01)), float(kw.get("upper", 0.99))
                return _cross_section_apply(x, lambda r: _cs_winsorize(r, lo, hi))
            if op == "quantile_group":
                g = int(kw.get("groups", 10))
                return _cross_section_apply(x, lambda r: _cs_quantile_group(r, g))
            if op == "group_rank":
                grp = self._arr(args[1])
                out = np.full_like(x, np.nan)
                for t in range(x.shape[0]):
                    out[t] = _cs_group_rank(x[t], grp[t])
                return out
            if op in ("neutralize", "residualize"):
                controls: list[np.ndarray] = []
                include_industry = bool(kw.get("include_industry", False))
                for a in args[1:]:
                    if isinstance(a, dict) and a.get("op") == "field" and a.get("name") == "industry":
                        include_industry = True
                    else:
                        arr = self._arr(self._eval(a)) if not isinstance(a, np.ndarray) else a
                        if not isinstance(a, np.ndarray) and isinstance(a, (int, float)):
                            raise ExpressionError("neutralize control must be a series")
                        controls.append(np.asarray(arr, dtype=np.float64))
                res = neutralize_arrays(
                    x, controls, panel=self.ctx.panel, include_industry=include_industry,
                    use_rank=bool(kw.get("rank", True)), min_names=int(kw.get("min_names", 50)),
                    scale=float(kw.get("scale", 100.0)), eligibility=self.eligibility,
                )
                return res.values
            if op == "industry_neutralize":
                res = neutralize_arrays(
                    x, [], panel=self.ctx.panel, include_industry=True,
                    use_rank=bool(kw.get("rank", True)), min_names=int(kw.get("min_names", 50)),
                    scale=float(kw.get("scale", 100.0)), eligibility=self.eligibility,
                )
                return res.values
            if op == "market_cap_neutralize":
                field_name = str(kw.get("field", "log_market_cap"))
                cap = self.ctx.field(field_name)
                res = neutralize_arrays(
                    x, [cap], panel=self.ctx.panel, include_industry=False,
                    use_rank=bool(kw.get("rank", True)), min_names=int(kw.get("min_names", 50)),
                    scale=float(kw.get("scale", 100.0)), eligibility=self.eligibility,
                )
                return res.values
        raise ExpressionError(f"function {op!r} not implemented", code="E_UNSUPPORTED_CAPABILITY")


def evaluate_dense(
    ast: dict[str, Any], panel: Any, *, feature_arrays: dict[str, np.ndarray] | None = None,
    eligibility: np.ndarray | None = None,
) -> np.ndarray:
    """Evaluate AST on the full daily panel; returns float64 [n_days, n_syms].

    ``feature_arrays`` supplies already-evaluated arrays for ``feature_ref`` nodes
    (composed features are evaluated in dependency order and reopened here, so
    common subexpressions cost nothing extra and stay truncation-safe).
    ``eligibility`` optionally restricts cross-sectional neutralization to the
    universe-eligible mask [n_days, n_syms] (None keeps legacy all-finite behavior).
    """
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        ev = Evaluator(EvalContext(panel), feature_arrays=feature_arrays, eligibility=eligibility)
        out = ev.eval(ast)
    return _as_array(out, panel.n_days, panel.n_syms)


def evaluate_at_rows(
    ast: dict[str, Any], panel: Any, rows: np.ndarray | list[int],
    *, feature_arrays: dict[str, np.ndarray] | None = None,
    eligibility: np.ndarray | None = None,
) -> np.ndarray:
    """Evaluate AST and sample the requested daily rows (signal dates)."""
    dense = evaluate_dense(ast, panel, feature_arrays=feature_arrays, eligibility=eligibility)
    idx = np.asarray(rows, dtype=np.int64)
    return dense[idx]


__all__ = [
    "EXPRESSION_VERSION",
    "FIELDS",
    "FUNCTIONS",
    "EvalContext",
    "Evaluator",
    "ExpressionError",
    "canonical_expression",
    "collect_feature_refs",
    "evaluate_at_rows",
    "evaluate_dense",
    "expand_feature_refs",
    "expression_deps",
    "expression_hash",
    "feature_dependency_order",
    "normalize_expression",
    "neutralize_arrays",
    "parse_expression",
]
