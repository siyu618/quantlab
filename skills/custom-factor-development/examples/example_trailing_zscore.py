"""Generic SDK example factor (synthetic TEST DATA usage only).

Illustrates the CustomFactor contract with a trailing z-score of an input field.
Copy the pattern into a research workspace ``factors/<factor_id>/factor.py``; do not
copy this file's metadata verbatim (choose a unique factor_id, version, fields and
parameters). This example contains no factor-specific research conclusion.

Run/inspect only through the documented skill workflow; execution in a workspace
requires explicit review approval.
"""

from __future__ import annotations

import numpy as np

from quantlab.lab.custom_factor import CustomFactor, FactorContext, FactorData


class Factor(CustomFactor):
    factor_id = "example_trailing_zscore"
    factor_name = "Example trailing z-score"
    factor_version = "1.0.0"
    description = "Synthetic TEST DATA example: trailing z-score of an input field over a window"
    mathematical_definition = "(x_t - mean(x over trailing window)) / std(x over trailing window, ddof=1)"
    required_fields = ("close",)
    lookback = 10
    frequency = "daily"
    parameters = {"window": 10, "min_observations": 5}
    direction = "two_sided"
    source_type = "USER_DEFINED"
    source_reference = "skills/custom-factor-development/examples"
    author_type = "platform"

    def validate_parameters(self, parameters):
        params = dict(self.parameters)
        params.update(parameters or {})
        w = int(params.get("window", 10))
        m = int(params.get("min_observations", max(2, w // 2)))
        if w < 2:
            raise ValueError("window must be >= 2")
        if m < 2 or m > w:
            raise ValueError("min_observations must be in [2, window]")
        return {"window": w, "min_observations": m}

    def compute(self, data: FactorData, context: FactorContext) -> np.ndarray:
        params = context.parameters
        w = int(params.get("window", 10))
        m = int(params.get("min_observations", 5))
        x = data.field("close")
        n, k = x.shape
        out = np.full((n, k), np.nan, dtype=np.float64)
        # strictly trailing loop over calendar rows; never reads rows > t
        for t in range(w - 1, n):
            win = x[t - w + 1 : t + 1]
            cnt = np.isfinite(win).sum(axis=0)
            with np.errstate(invalid="ignore", divide="ignore"):
                mean = np.nanmean(win, axis=0)
                std = np.nanstd(win, axis=0, ddof=1)
                z = (x[t] - mean) / std
            out[t] = np.where((cnt >= m) & np.isfinite(z) & (std > 0), z, np.nan)
        return out
