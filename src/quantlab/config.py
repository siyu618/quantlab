"""Runtime settings."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _default_data_dir() -> Path:
    return Path(os.environ.get("QUANTLAB_DATA_DIR", "data"))


def _default_artifacts_dir() -> Path:
    return Path(os.environ.get("QUANTLAB_ARTIFACTS_DIR", "artifacts"))


@dataclass
class Settings:
    data_dir: Path = None  # type: ignore[assignment]
    artifacts_dir: Path = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.data_dir is None:
            self.data_dir = _default_data_dir()
        if self.artifacts_dir is None:
            self.artifacts_dir = _default_artifacts_dir()
        self.data_dir = Path(self.data_dir).expanduser().resolve()
        self.artifacts_dir = Path(self.artifacts_dir).expanduser().resolve()

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def standardized_dir(self) -> Path:
        return self.data_dir / "standardized"

    @property
    def versions_dir(self) -> Path:
        return self.data_dir / "versions"

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports"

    @property
    def meta_db_path(self) -> Path:
        return self.data_dir / "meta.sqlite"

    @property
    def duckdb_path(self) -> Path:
        return self.data_dir / "quantlab.duckdb"
