from pathlib import Path

import pytest
import yaml


@pytest.fixture
def config() -> dict:
    with open(Path(__file__).resolve().parents[1] / "config.yaml", encoding="utf-8") as handle:
        return yaml.safe_load(handle)
