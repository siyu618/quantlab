"""Phase 3.2 implementation-fingerprint and cache-invalidation tests (synthetic TEST DATA)."""

from __future__ import annotations

import datetime as dt
import json
import subprocess
from pathlib import Path

import pytest

from quantlab.config import Settings
from quantlab.experiments.batch import BatchContext, BatchJobRunner, BatchTask
from quantlab.experiments.fingerprint import (
    compute_implementation_fingerprint,
    git_state,
    is_documentation_path,
    merge_shard_records,
)
from quantlab.portfolio.config import PortfolioConfig
from quantlab.storage.store import DataStore
from tests.helpers import seed_portfolio_synthetic_store


def _store(tmp_path: Path):
    store = DataStore(
        Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts")
    )
    store.init()
    seed_portfolio_synthetic_store(store)
    return store


def _tasks(start: dt.date, end: dt.date):
    cfg = PortfolioConfig(
        start_date=start,
        end_date=end,
        strategy="random_selection",
        random_seed=3,
        top_n=2,
        rebalance="weekly",
        cash_buffer=0.01,
        max_weight=0.5,
        benchmark_index="000300",
        markets=("SH", "SZ"),
        warmup_calendar_days=60,
        delisted_policy="settle_last_close",
    )
    return [BatchTask(run_id="r0", config=cfg, seed=3)]


def test_fingerprint_deterministic_and_docs_ignored() -> None:
    base = compute_implementation_fingerprint(git_commit="abc", git_dirty_fingerprint="clean")
    again = compute_implementation_fingerprint(git_commit="abc", git_dirty_fingerprint="clean")
    assert base.fingerprint == again.fingerprint
    # A different commit SHA alone (e.g. docs-only commit) must not change it.
    other_commit = compute_implementation_fingerprint(
        git_commit="def", git_dirty_fingerprint="clean"
    )
    assert other_commit.fingerprint == base.fingerprint
    assert other_commit.git_commit == "def"
    assert base.to_dict()["engine_hash"] == other_commit.engine_hash
    # Documentation content overrides do not affect the fingerprint.
    docs = compute_implementation_fingerprint(
        overrides={
            "docs/PHASE3_2_RESULTS.md": "changed docs",
            "README.md": "changed readme",
            "skills/quant-research/SKILL.md": "changed skill",
        },
        git_commit="abc",
        git_dirty_fingerprint="clean",
    )
    assert docs.fingerprint == base.fingerprint
    assert is_documentation_path("docs/PHASE3_2_PROGRESS.md")
    assert is_documentation_path("README.md")
    assert not is_documentation_path("src/quantlab/portfolio/engine.py")


def test_fingerprint_changes_for_strategy_execution_engine_factor_and_deps() -> None:
    base = compute_implementation_fingerprint(git_commit="abc", git_dirty_fingerprint="clean")

    def fp_with(path: str, content: str = "# modified implementation\n"):
        return compute_implementation_fingerprint(
            overrides={path: content},
            git_commit="abc",
            git_dirty_fingerprint="clean",
        )

    # strategy implementation change
    strat = fp_with("src/quantlab/strategies/registry.py")
    assert strat.fingerprint != base.fingerprint
    assert strat.strategy_hash != base.strategy_hash
    assert strat.engine_hash == base.engine_hash

    # trading-cost (execution) implementation change
    costs = fp_with("src/quantlab/execution/costs.py")
    assert costs.fingerprint != base.fingerprint
    assert costs.execution_hash != base.execution_hash
    assert costs.strategy_hash == base.strategy_hash

    # matching/engine implementation change
    engine = fp_with("src/quantlab/portfolio/engine.py")
    assert engine.fingerprint != base.fingerprint
    assert engine.engine_hash != base.engine_hash

    # factor implementation change
    factor = fp_with("src/quantlab/factors/compute_engine.py")
    assert factor.fingerprint != base.fingerprint
    assert factor.factor_hash != base.factor_hash

    # dependency version change
    dep = compute_implementation_fingerprint(
        dependency_overrides={"polars": "9.9.9"},
        git_commit="abc",
        git_dirty_fingerprint="clean",
    )
    assert dep.fingerprint != base.fingerprint
    assert dep.dependency_hash != base.dependency_hash

    # dirty code changes
    dirty = compute_implementation_fingerprint(
        overrides={"src/quantlab/portfolio/selection.py": "# dirty"},
        git_commit="abc",
        git_dirty_fingerprint="clean",
    )
    assert dirty.fingerprint != base.fingerprint
    assert dirty.strategy_hash != base.strategy_hash


def test_git_dirty_state_ignores_docs_only_edits(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    (repo / "src").mkdir(parents=True)
    (repo / "docs" / "a.md").write_text("doc", encoding="utf-8")
    (repo / "src" / "code.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "README.md").write_text("readme", encoding="utf-8")
    for args in (
        ["git", "init", "-q"],
        ["git", "config", "user.email", "test@example.com"],
        ["git", "config", "user.name", "test"],
        ["git", "add", "."],
        ["git", "commit", "-q", "-m", "init"],
    ):
        subprocess.run(args, cwd=str(repo), check=True, capture_output=True)
    clean = git_state(repo)
    assert clean["git_dirty"] is False
    assert clean["git_dirty_fingerprint"] == "clean"
    # docs-only change
    (repo / "docs" / "a.md").write_text("changed doc", encoding="utf-8")
    (repo / "README.md").write_text("changed readme", encoding="utf-8")
    docs_dirty = git_state(repo)
    assert docs_dirty["git_dirty"] is False
    assert docs_dirty["git_dirty_fingerprint"] == "clean"
    # code change
    (repo / "src" / "code.py").write_text("x = 2\n", encoding="utf-8")
    code_dirty = git_state(repo)
    assert code_dirty["git_dirty"] is True
    assert code_dirty["git_dirty_fingerprint"] != "clean"
    assert code_dirty["git_dirty_files"] == ["src/code.py"]
    untracked = repo / "src" / "new.py"
    untracked.write_text("y = 3\n", encoding="utf-8")
    dirty2 = git_state(repo)
    assert "src/new.py" in dirty2["git_dirty_files"]
    assert dirty2["git_dirty_fingerprint"] != code_dirty["git_dirty_fingerprint"]


def test_batch_reuses_same_code_and_reruns_after_strategy_edit(tmp_path: Path) -> None:
    store = _store(tmp_path)
    start, end = dt.date(2024, 3, 1), dt.date(2024, 6, 25)
    ctx = BatchContext(
        store, start_date=start, end_date=end, warmup_calendar_days=60, benchmark_index="000300"
    )
    out = tmp_path / "out"
    fp1 = compute_implementation_fingerprint(git_commit="abc", git_dirty_fingerprint="clean")
    logs: list[str] = []
    r1 = BatchJobRunner(
        ctx, out, "job", spec_hash="s", log=logs.append, implementation_fingerprint=fp1
    ).run(_tasks(start, end), force=True)
    assert r1[0]["status"] == "ok"
    assert r1[0]["implementation_fingerprint"] == fp1.fingerprint
    assert r1[0]["strategy_hash"] == fp1.strategy_hash
    meta = json.loads((out / "job" / "meta.json").read_text(encoding="utf-8"))
    assert meta["implementation_fingerprint"] == fp1.fingerprint
    assert meta["engine_hash"] == fp1.engine_hash
    assert meta["git_commit"] == "abc"

    # Same code (and same docs) -> reused, no recomputation.
    logs2: list[str] = []
    r2 = BatchJobRunner(
        ctx, out, "job", spec_hash="s", log=logs2.append, implementation_fingerprint=fp1
    ).run(_tasks(start, end))
    assert r2[0]["elapsed_seconds"] == r1[0]["elapsed_seconds"]
    lines_after_reuse = [
        line
        for line in (out / "job" / "results.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(lines_after_reuse) == 1
    assert json.loads(lines_after_reuse[0])["implementation_fingerprint"] == fp1.fingerprint

    # Strategy implementation changed -> old record invalidated and recomputed.
    fp2 = compute_implementation_fingerprint(
        overrides={"src/quantlab/strategies/registry.py": "# strategy edit\n"},
        git_commit="abc",
        git_dirty_fingerprint="clean",
    )
    assert fp2.fingerprint != fp1.fingerprint
    logs3: list[str] = []
    r3 = BatchJobRunner(
        ctx, out, "job", spec_hash="s", log=logs3.append, implementation_fingerprint=fp2
    ).run(_tasks(start, end))
    assert r3[0]["implementation_fingerprint"] == fp2.fingerprint
    assert r3[0]["strategy_hash"] == fp2.strategy_hash
    assert any("implementation fingerprint changed" in line for line in logs3)
    meta2 = json.loads((out / "job" / "meta.json").read_text(encoding="utf-8"))
    assert meta2["implementation_fingerprint"] == fp2.fingerprint
    assert meta2["implementation_history"][0]["fingerprint"] == fp1.fingerprint


@pytest.mark.parametrize(
    "file,group",
    [
        ("src/quantlab/strategies/registry.py", "strategy_hash"),
        ("src/quantlab/execution/costs.py", "execution_hash"),
        ("src/quantlab/portfolio/engine.py", "engine_hash"),
    ],
)
def test_batch_cache_invalidates_for_strategy_cost_and_engine_edits(
    tmp_path: Path, file: str, group: str
) -> None:
    store = _store(tmp_path)
    start, end = dt.date(2024, 3, 1), dt.date(2024, 6, 25)
    ctx = BatchContext(
        store, start_date=start, end_date=end, warmup_calendar_days=60, benchmark_index="000300"
    )
    out = tmp_path / "out"
    fp1 = compute_implementation_fingerprint(git_commit="abc", git_dirty_fingerprint="clean")
    r1 = BatchJobRunner(
        ctx, out, "job", spec_hash="s", log=lambda *_: None, implementation_fingerprint=fp1
    ).run(_tasks(start, end), force=True)
    fp2 = compute_implementation_fingerprint(
        overrides={file: "# changed\n"}, git_commit="abc", git_dirty_fingerprint="clean"
    )
    assert getattr(fp2, group) != getattr(fp1, group)
    r2 = BatchJobRunner(
        ctx, out, "job", spec_hash="s", log=lambda *_: None, implementation_fingerprint=fp2
    ).run(_tasks(start, end))
    assert r2[0]["implementation_fingerprint"] != r1[0]["implementation_fingerprint"]
    assert r2[0][group] != r1[0][group]
    status = json.loads((out / "job" / "status.json").read_text(encoding="utf-8"))
    assert status["skipped_existing"] == 0


def test_batch_cache_invalidates_when_input_data_changes(tmp_path: Path) -> None:
    store = _store(tmp_path)
    start, end = dt.date(2024, 3, 1), dt.date(2024, 6, 25)
    ctx = BatchContext(
        store, start_date=start, end_date=end, warmup_calendar_days=60, benchmark_index="000300"
    )
    out = tmp_path / "out"
    fp = compute_implementation_fingerprint(git_commit="abc", git_dirty_fingerprint="clean")
    BatchJobRunner(
        ctx, out, "job", spec_hash="s", log=lambda *_: None, implementation_fingerprint=fp
    ).run(_tasks(start, end), force=True)

    class _ChangedCtx:
        """Proxy with a different data_version (input data changed)."""

        def __init__(self, inner: BatchContext) -> None:
            self._inner = inner
            self.data_version = "dv_changed"
            self.start_date = inner.start_date
            self.end_date = inner.end_date
            self.warmup_calendar_days = inner.warmup_calendar_days

        def run_backtest(self, *a, **kw):
            return self._inner.run_backtest(*a, **kw)

    from quantlab.errors import QuantlabError

    with pytest.raises(QuantlabError, match="data_version changed"):
        BatchJobRunner(
            _ChangedCtx(ctx), out, "job", spec_hash="s", log=lambda *_: None,
            implementation_fingerprint=fp,
        ).run(_tasks(start, end))
    # A fresh job directory under new data runs and records the new version.
    r_new = BatchJobRunner(
        _ChangedCtx(ctx), out, "job_changed", spec_hash="s", log=lambda *_: None,
        implementation_fingerprint=fp,
    ).run(_tasks(start, end), force=True)
    assert r_new[0]["data_version"] == "dv_changed"


def test_shard_merge_rejects_mixed_implementation_versions() -> None:
    ok_a = [
        {"run_id": "a", "status": "ok", "implementation_fingerprint": "fp1", "data_version": "dv1"}
    ]
    ok_b = [
        {"run_id": "b", "status": "ok", "implementation_fingerprint": "fp1", "data_version": "dv1"}
    ]
    merged = merge_shard_records([ok_a, ok_b], expected_fingerprint="fp1", data_version="dv1")
    assert [r["run_id"] for r in merged] == ["a", "b"]
    ok_c = [
        {"run_id": "c", "status": "ok", "implementation_fingerprint": "fp2", "data_version": "dv1"}
    ]
    with pytest.raises(ValueError, match="different implementation fingerprints"):
        merge_shard_records([ok_a, ok_c])
    with pytest.raises(ValueError, match="!= expected"):
        merge_shard_records([ok_b], expected_fingerprint="fp2")
    mixed_dv = [
        {"run_id": "d", "status": "ok", "implementation_fingerprint": "fp1", "data_version": "dv2"}
    ]
    with pytest.raises(ValueError, match="data_version"):
        merge_shard_records([ok_a, mixed_dv], data_version="dv1")
    # failed records do not block a merge
    failed = [{"run_id": "e", "status": "failed", "implementation_fingerprint": "fpX"}]
    assert len(merge_shard_records([ok_a, failed])) == 1
