import json
import sqlite3

from fastapi.testclient import TestClient

from app.main import create_app


def test_framework_profile_key_is_stored_server_side_and_masked(tmp_path):
    client = TestClient(create_app(tmp_path / "framework.db"))
    response = client.post("/api/profiles", json={
        "name": "executor-test", "role": "executor", "base_url": "https://model.example/v1", "model": "model-a", "api_key": "test-profile-secret-value",
    })
    assert response.status_code == 200
    payload = response.json()
    assert payload["api_key_configured"] is True
    assert payload["api_key_masked"] != "test-profile-secret-value"
    assert payload["base_url_configured"] is True
    assert payload["base_url_masked"] == "https://***"
    assert payload["base_url"] == "https://model.example/v1"
    assert "api_key" not in payload
    listed = client.get("/api/profiles").json()["items"]
    assert "test-profile-secret-value" not in json.dumps(listed, ensure_ascii=False)
    assert listed[0]["base_url"] == "https://model.example/v1"
    with sqlite3.connect(tmp_path / "framework.db") as db:
        stored = db.execute("SELECT payload FROM service_profiles").fetchone()[0]
    assert "test-profile-secret-value" not in stored
    assert "https://model.example/v1" not in stored
    env_text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "test-profile-secret-value" in env_text
    assert "https://model.example/v1" in env_text
    assert "EVAL_PROFILE_" in env_text
