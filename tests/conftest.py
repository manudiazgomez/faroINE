import pytest


@pytest.fixture(autouse=True)
def no_real_series_index(monkeypatch, tmp_path):
    """Tests get an empty series index unless they pass one, whatever the committed file holds."""
    monkeypatch.setenv("FAROINE_SERIES_INDEX", str(tmp_path / "none.sqlite"))
