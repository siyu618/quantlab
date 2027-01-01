# research-report (QuantLab reference skill)

**When to use:** regenerating deterministic reports from saved artifacts, inspecting
report sections/headline/quality gate compactly, or exporting Markdown/HTML/JSON.

**Prerequisites:** completed study artifacts (`lab backtest run` or registered V2 study).
The full `report.json` can be multi-megabyte — use `inspect` instead of dumping it.

**Discover tools:**
```bash
uv run quantlab lab report --help
uv run quantlab research report --help
```

**Executed examples**
```bash
uv run quantlab lab report inspect --id my_low_vol --json
uv run quantlab lab report inspect --id my_low_vol --section conclusion --json
uv run quantlab lab report export --id my_low_vol --format all --json
uv run quantlab lab report export --id my_low_vol --format json --full --output report.full.json --json
uv run quantlab lab report generate --id my_low_vol --json
```

**Steps**
1. `lab report inspect --id <id> --json` → compact headline metrics, executive summary,
   conclusion, hypotheses, quality gate summary, acceptance, failed experiments,
   limitations, section names, artifact paths.
2. Request a specific safe section with `--section <key>` (large series sections blocked;
   use export).
3. `lab report export --format markdown|html|json|all` writes to
   `artifacts/research/<id>/reports/` (or `--output`); default JSON is a compact summary,
   `--full` copies the complete report JSON.
4. `lab report generate --id <id> [--output path.{html,md,json}] --json` regenerates
   deterministic report artifacts from saved artifacts (byte-identical regeneration; no
   backtest rerun); `--output` writes the requested format by extension (never overwritten
   by the JSON envelope).

**Input/output:** JSON envelope with `run_id`, `data_version`, `metrics`, `warnings`,
`artifacts`, `next_actions` plus `report`/`export`.

**Common errors / recovery**
- `E_ARTIFACT_MISSING` (report.json absent) → run/finish the study first: `lab backtest
  results --id <id> --json`, then `lab report generate --id <id> --json`.
- Unknown section → inspect `sections` list in compact output.
- Large section error → use `lab report export --format json --full`.

**Content expectations:** report must state research_id, data_version, period,
research_stage (EXPLORATORY), costs, benchmarks, controls, robustness, bias findings,
failed experiments, multiple-testing limits and uncertainties; never claim a tradable
strategy from exploratory historical evidence or omit negative results.

**Prohibitions:** do not hand-edit report JSON to change metrics; do not delete failed
experiments/limitations; do not present synthetic TEST DATA as real evidence.

**Completion:** report paths + headline/findings + limitations summarized for the user.
