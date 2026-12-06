from fastapi.testclient import TestClient
from unittest.mock import patch


def test_removed_warehouse_and_shopping_endpoints_are_unavailable():
    with patch("os.makedirs"), patch("fastapi.staticfiles.StaticFiles"):
        from app.main import app
    client = TestClient(app)
    assert client.post("/api/warehouse/receipt").status_code == 404
    assert client.get("/api/warehouse/items").status_code == 404
    assert client.get("/api/menus/1/shopping-list").status_code == 404
    assert client.get("/api/settings/warehouse/product-synonyms").status_code == 404
