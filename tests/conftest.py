"""Shared pytest fixtures."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import polars as pl
import pytest

from quantlab.config import Settings
from quantlab.storage.store import DataStore
from tests.helpers import n_business_days


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data", artifacts_dir=tmp_path / "artifacts")


@pytest.fixture
def store(settings: Settings) -> DataStore:
    s = DataStore(settings)
    s.init()
    return s


@pytest.fixture
def dates_60() -> list[dt.date]:
    return n_business_days(dt.date(2024, 1, 2), 60)


@pytest.fixture(autouse=True)
def _small_polars_config() -> None:
    pl.Config.set_tbl_rows(20)
    pl.Config.set_tbl_cols(12)
