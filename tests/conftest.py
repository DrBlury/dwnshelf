from __future__ import annotations

from pathlib import Path

import pytest
from sample_profiles import SAMPLE_PROFILES

from dwnshelf.config import Config
from dwnshelf.db import Database


@pytest.fixture
def config(tmp_path: Path) -> Config:
    value = Config(
        data_dir=tmp_path / "data",
        library_dir=tmp_path / "library",
        database_path=tmp_path / "data" / "test.sqlite3",
        source_profiles=SAMPLE_PROFILES,
        worker_enabled=False,
        scan_on_start=False,
    )
    value.ensure_directories()
    return value


@pytest.fixture
def database(config: Config) -> Database:
    value = Database(config.database_path)
    value.initialize()
    return value
