import json
import sqlite3

from fastapi.testclient import TestClient

from app.main import create_app


def test_framework_profile_key_is_stored_server_side_and_masked(tmp_path):
    client = TestClient(create_app(tmp_path / "framework.db"))
    response = client.post("/api/profiles", json={
        "name": "executor-test", "role": "executor", "base_url": "https://model.example/v1", "model": "model-a", "api_key": "sk-secret-value",
    })
    assert response.status_code == 200
    payload = response.json()
    assert payload["api_key_configured"] is True
    assert payload["api_key_masked"] != "sk-secret-value"
    assert "api_key" not in payload
    listed = client.get("/api/profiles").json()["items"]
    assert "sk-secret-value" not in json.dumps(listed, ensure_ascii=False)
    with sqlite3.connect(tmp_path / "framework.db") as db:
        stored = db.execute("SELECT payload FROM service_profiles").fetchone()[0]
    assert "sk-secret-value" not in stored
    assert "sk-secret-value" in (tmp_path / "secrets.json").read_text(encoding="utf-8")

