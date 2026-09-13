import io
import time

from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.main import create_app


def test_api_import_run_and_export(tmp_path):
    client = TestClient(create_app(tmp_path / "app.db"))
    profile_response = client.post("/api/profiles", json={"name": "executor", "role": "executor", "model": "demo-model", "base_url": "https://example.com/v1", "request_path": "chat/completions", "api_key": "secret"})
    assert profile_response.status_code == 200, profile_response.text
    assert client.get("/api/profiles").json()["items"][0]["name"] == "executor"

    markdown = """# fixture\n### 11. 需求闭环\n| 分数 | 判定标准 |\n| 0 | 无 |\n| 1 | 差 |\n| 2 | 可用 |\n| 3 | 好 |\n| 4 | 完整 |\n### 17. 事实性问题\n| 分数 | 判定标准 |\n| 0 | 错 |\n| 1 | 差 |\n| 2 | 可用 |\n| 3 | 好 |\n| 4 | 对 |\n"""
    checklist_response = client.post("/api/checklists/import", files={"file": ("rules.md", markdown.encode(), "text/markdown")}, data={"category": "knowledge_qa"})
    assert checklist_response.status_code == 200
    checklist_id = checklist_response.json()["preview"]["id"]
    extra_checklist_response = client.post("/api/checklists/import", files={"file": ("extra.md", markdown.encode(), "text/markdown")}, data={"category": "cultural_creation"})
    assert extra_checklist_response.status_code == 200
    extra_checklist_id = extra_checklist_response.json()["preview"]["id"]
    checklists_response = client.get("/api/imports/checklists")
    assert any(item["id"] == checklist_id for item in checklists_response.json()["items"])
    assert client.delete(f"/api/imports/checklists/{extra_checklist_id}").status_code == 200

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["case_id", "category", "query", "answer"])
    sheet.append(["c1", "知识问答", "你好", "你好，世界"])
    stream = io.BytesIO()
    workbook.save(stream)
    dataset_response = client.post("/api/datasets/import", files={"file": ("cases.xlsx", stream.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert dataset_response.status_code == 200, dataset_response.text
    dataset_id = dataset_response.json()["id"]
    extra_workbook = Workbook()
    extra_sheet = extra_workbook.active
    extra_sheet.append(["case_id", "category", "query", "answer"])
    extra_sheet.append(["c2", "知识问答", "再见", "再见"])
    extra_stream = io.BytesIO()
    extra_workbook.save(extra_stream)
    extra_dataset_response = client.post("/api/datasets/import", files={"file": ("extra_cases.xlsx", extra_stream.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert extra_dataset_response.status_code == 200
    extra_dataset_id = extra_dataset_response.json()["id"]
    datasets_response = client.get("/api/imports/datasets")
    assert any(item["id"] == dataset_id and item["case_count"] == 1 for item in datasets_response.json()["items"])
    assert client.delete(f"/api/imports/datasets/{extra_dataset_id}").status_code == 200

    run_response = client.post("/api/runs", json={"dataset_id": dataset_id, "config": {"provider": "demo"}})
    assert run_response.status_code == 200, run_response.text
    run_id = run_response.json()["id"]
    assert client.post(f"/api/runs/{run_id}/start").status_code == 200
    for _ in range(20):
        payload = client.get(f"/api/runs/{run_id}").json()
        if payload["status"] in {"completed", "completed_with_warnings", "failed"}:
            break
        time.sleep(0.02)
    assert payload["status"] == "completed"
    assert "case_results" not in payload
    assert payload["progress"]["completed_cases"] == 1
    export_response = client.post(f"/api/runs/{run_id}/exports")
    assert export_response.status_code == 200
    for _ in range(30):
        export_payload = client.get(f"/api/runs/{run_id}/exports").json()
        if export_payload["status"] == "completed":
            break
        time.sleep(0.02)
    assert export_payload["status"] == "completed"
    download_response = client.get(f"/api/exports/{run_id}/download")
    assert download_response.status_code == 200
    assert download_response.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert client.delete(f"/api/imports/checklists/{checklist_id}").status_code == 409
    assert client.delete(f"/api/imports/datasets/{dataset_id}").status_code == 409

