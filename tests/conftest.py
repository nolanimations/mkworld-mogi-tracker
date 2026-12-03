import pytest


@pytest.fixture(autouse=True)
def _own_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("MKW_TRACKER_DATA_DIR", str(tmp_path / "data"))
