from functools import partialmethod

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def use_local_api_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """Send the Host header a local browser sends, not the client's "testserver"."""
    monkeypatch.setattr(
        TestClient,
        "__init__",
        partialmethod(TestClient.__init__, base_url="http://127.0.0.1:8000"),
    )
