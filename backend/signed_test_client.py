"""Existing domain tests inject only identity. Real signatures are tested separately."""
import re
from unittest.mock import patch
from fastapi.testclient import TestClient as FastAPIClient


class TestClient(FastAPIClient):
    def request(self, method, url, **kwargs):
        path = str(url).split("?")[0]
        uid = (kwargs.get("json") or {}).get("telegram_id")
        if uid is None and re.search(r"/-?\d+$", path):
            uid = path.rsplit("/", 1)[1]
        with patch("telegram_auth.principal", return_value={"id": uid}), patch("telegram_auth.limit"):
            return super().request(method, url, **kwargs)
