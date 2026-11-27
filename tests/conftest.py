from pathlib import Path

import pytest

import agent.workflows as workflows


DEMO_DATA = Path(__file__).resolve().parents[1] / "data" / "demo"


@pytest.fixture(autouse=True)
def use_synthetic_data(monkeypatch):
    monkeypatch.setenv("SANKALP_DATA_DIR", str(DEMO_DATA))
    workflows._default_dataset.cache_clear()
    workflows._default_workflow.cache_clear()
    yield
    workflows._default_dataset.cache_clear()
    workflows._default_workflow.cache_clear()
