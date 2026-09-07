from __future__ import annotations

import asyncio
import os
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from .domain.models import Category, Run, RunConfig, RunStatus
from .domain.scoring import attach_evidence_to_findings, deduplicate_findings, enrich_findings_with_rationale
from .providers.chat_completions import ChatCompletionsProvider
from .providers.model_evaluation import ChatCompletionsEvaluationProvider
from .providers.volcengine_search import VolcengineWebSearchProvider
from .services.checklist_service import parse_checklist
from .services.evaluation import EvaluationRunner
from .services.doubao_evidence_service import DoubaoEvidenceService
from .services.export import export_run
from .services.imports import import_xlsx
from .services.profiles import ProfileCreate, ProfilePatch, ProfileStore, ServiceProfile
from .storage.sqlite import SQLiteStore
from .ui import INDEX_HTML


class RunCreateRequest(BaseModel):
    dataset_id: str
    checklist_version_ids: dict[Category, str] | None = None
    config: RunConfig = Field(default_factory=RunConfig)


class SearchConfigRequest(BaseModel):
    base_url: str = "https://open.feedcoopapi.com/search_api/web_search"
    api_key: str | None = None


class SearchTestRequest(BaseModel):
    query: str = "美元兑人民币汇率 中间价 今日"


def _repair_run_for_output(run: Run) -> Run:
    """兼容历史运行：补齐空理由，并过滤已被执行者发现的重复问题。"""
    repaired_results = []
    for result in run.case_results:
        executor = result.executor
        finder = result.finder
        if executor:
            executor_findings = attach_evidence_to_findings(
                enrich_findings_with_rationale(executor.items, executor.findings),
                result.evidence,
            )
            executor = executor.model_copy(update={"findings": executor_findings})
        if finder:
            finder_findings = attach_evidence_to_findings(
                enrich_findings_with_rationale(finder.items, finder.findings),
                result.evidence,
            )
            finder = finder.model_copy(update={"findings": finder_findings})
        updates = {"executor": executor, "finder": finder}
        if executor and finder:
            added, _ = deduplicate_findings(executor.findings, finder.findings)
            new_min = min((finding.score for finding in added), default=None)
            scores = [score for score in (executor.score, new_min) if score is not None]
            updates.update(
                finder_new_issue_min_score=new_min,
                finder_suggested_score=min(scores) if scores else None,
                finder=finder.model_copy(update={"findings": added}),
            )
        repaired_results.append(result.model_copy(update=updates))
    return run.model_copy(update={"case_results": repaired_results})


def create_app(db_path: str | Path | None = None) -> FastAPI:
    app = FastAPI(title="双模型迭代评测框架", version="0.1.0")
    app.state.store = SQLiteStore(db_path or os.getenv("EVAL_DB_PATH", ".local/app.db"))
    app.state.profiles = ProfileStore(db_path or os.getenv("EVAL_DB_PATH", ".local/app.db"))
    app.state.model_semaphore = asyncio.Semaphore(2)
    app.state.tasks = {}
    app.state.exports = {}

    @app.get("/", response_class=HTMLResponse)
    async def home():
        return HTMLResponse(INDEX_HTML)

    @app.get("/api/health")
    async def health():
        return {"ok": True, "service": "evaluation-framework", "version": app.version}

    @app.get("/api/search-config")
    async def get_search_config():
        configured, masked = app.state.profiles.secrets.mask("doubao_search_api_key")
        return {
            "provider": "doubao_web_search",
            "base_url": "https://open.feedcoopapi.com/search_api/web_search",
            "api_key_configured": configured,
            "api_key_masked": masked,
        }

    @app.post("/api/search-config")
    async def save_search_config(request: SearchConfigRequest):
        if request.api_key is not None:
            app.state.profiles.save_secret("doubao_search_api_key", request.api_key)
        return await get_search_config()

    @app.post("/api/search-config/test")
    async def test_search_config(request: SearchTestRequest = SearchTestRequest()):
        key = app.state.profiles.secret_key("doubao_search_api_key") or ""
        provider = VolcengineWebSearchProvider(
            base_url="https://open.feedcoopapi.com/search_api/web_search",
            api_key=key,
            timeout_seconds=30,
        )
        try:
            hits = await provider.search(request.query, count=3)
            return {"ok": True, "provider": "doubao_web_search", "query": request.query, "count": len(hits), "results": [{"title": hit["title"], "url": hit["url"], "content_length": len(hit.get("content", ""))} for hit in hits]}
        except Exception as exc:
            raise HTTPException(502, {"code": "DOUBAO_SEARCH_FAILED", "message": str(exc)[:500]}) from exc

    @app.get("/api/profiles")
    async def list_profiles():
        return {"items": [profile.model_dump(mode="json") for profile in app.state.profiles.list()]}

    @app.post("/api/profiles")
    async def create_profile(request: ProfileCreate):
        values = request.model_dump(exclude={"api_key"})
        profile = ServiceProfile(**values)
        app.state.profiles.save(profile, api_key=request.api_key)
        return app.state.profiles.public(profile).model_dump(mode="json")

    @app.patch("/api/profiles/{profile_id}")
    async def update_profile(profile_id: str, request: ProfilePatch):
        profile = app.state.profiles.update(profile_id, request)
        if not profile:
            raise HTTPException(404, "模型配置不存在")
        return app.state.profiles.public(profile).model_dump(mode="json")

    @app.post("/api/profiles/{profile_id}/test")
    async def test_profile(profile_id: str):
        profile = app.state.profiles.get(profile_id)
        if not profile:
            raise HTTPException(404, "模型配置不存在")
        if profile.protocol != "chat_completions":
            raise HTTPException(400, "当前仅支持 chat_completions 协议")
        provider = ChatCompletionsProvider(
            base_url=profile.base_url,
            request_path=profile.request_path,
            model=profile.model,
            api_key=app.state.profiles.secret(profile.id),
            timeout_seconds=profile.timeout_seconds,
            max_output_tokens=profile.max_output_tokens,
            temperature=profile.temperature,
                    structured_output_mode=profile.structured_output_mode,
                    reasoning_effort=profile.reasoning_effort,
            extra_body=profile.extra_body,
            max_retries=profile.max_retries,
            request_semaphore=app.state.model_semaphore,
        )
        try:
            return await provider.test_connection()
        except Exception as exc:
            raise HTTPException(502, {"code": "PROFILE_CONNECTION_FAILED", "message": str(exc)[:500]}) from exc

    @app.get("/api/checklists")
    async def list_checklists():
        return {"items": [item.model_dump(mode="json") for item in app.state.store.list_checklists()]}

    @app.post("/api/checklists/import")
    async def import_checklist(file: UploadFile = File(...), category: str = Form(...)):
        try:
            version = parse_checklist((await file.read()).decode("utf-8-sig"), category=category, source_filename=file.filename or "checklist.md")
        except (UnicodeDecodeError, ValueError) as exc:
            raise HTTPException(400, detail={"code": "CHECKLIST_INVALID", "message": str(exc)}) from exc
        app.state.store.save_checklist(version)
        return {"preview": version.model_dump(mode="json"), "saved": True}

    @app.post("/api/datasets/import")
    async def import_dataset(file: UploadFile = File(...), sheet_name: str | None = Form(None), default_category: str | None = Form(None)):
        upload_dir = Path(".local/uploads")
        upload_dir.mkdir(parents=True, exist_ok=True)
        temp_path = upload_dir / f"upload_{Path(file.filename or 'cases.xlsx').name}"
        temp_path.write_bytes(await file.read())
        try:
            dataset = import_xlsx(temp_path, sheet_name=sheet_name, default_category=default_category)
        except ValueError as exc:
            raise HTTPException(400, detail={"code": "DATASET_INVALID", "message": str(exc)}) from exc
        app.state.store.save_dataset(dataset)
        return dataset.model_dump(mode="json")

    @app.get("/api/datasets/{dataset_id}")
    async def get_dataset(dataset_id: str):
        dataset = app.state.store.get_dataset(dataset_id)
        if not dataset:
            raise HTTPException(404, "数据集不存在")
        return dataset.model_dump(mode="json")

    @app.post("/api/runs")
    async def create_run(request: RunCreateRequest):
        dataset = app.state.store.get_dataset(request.dataset_id)
        if not dataset:
            raise HTTPException(404, "数据集不存在")
        available = app.state.store.latest_checklists()
        selected = {}
        for category in {case.category for case in dataset.cases}:
            checklist_id = (request.checklist_version_ids or {}).get(category)
            version = app.state.store.get_checklist(checklist_id) if checklist_id else available.get(category)
            if not version:
                raise HTTPException(400, f"缺少 {category.value} checklist")
            selected[category] = version.id
        if request.config.provider == "chat_completions":
            if not request.config.executor_profile or not request.config.finder_profile:
                raise HTTPException(400, "chat_completions 运行必须选择执行者和找错者模型配置")
            for profile_id in [request.config.executor_profile, request.config.finder_profile, request.config.precheck_profile]:
                if profile_id and not app.state.profiles.get(profile_id):
                    raise HTTPException(400, f"模型配置不存在: {profile_id}")
        run = Run(dataset_id=dataset.id, checklist_version_ids=selected, config=request.config, status=RunStatus.VALIDATED)
        app.state.store.save_run(run)
        return run.model_dump(mode="json")

    async def run_in_background(run_id: str):
        run = app.state.store.get_run(run_id)
        if not run:
            return
        try:
            dataset = app.state.store.get_dataset(run.dataset_id)
            if not dataset:
                run.status = RunStatus.FAILED
                run.errors.append("数据集不存在")
                app.state.store.save_run(run)
                return
            checklists = {category: app.state.store.get_checklist(checklist_id) for category, checklist_id in run.checklist_version_ids.items()}
            if any(value is None for value in checklists.values()):
                run.status = RunStatus.FAILED
                run.errors.append("规则快照不存在")
                app.state.store.save_run(run)
                return
            provider = None
            if run.config.provider == "chat_completions":
                executor_profile = app.state.profiles.get(run.config.executor_profile or "")
                finder_profile = app.state.profiles.get(run.config.finder_profile or "")
                precheck_profile = app.state.profiles.get(run.config.precheck_profile or "") if run.config.precheck_profile else None
                if not executor_profile or not finder_profile:
                    run.status = RunStatus.FAILED
                    run.errors.append("模型配置不存在")
                    app.state.store.save_run(run)
                    return

                def adapter(profile):
                    return ChatCompletionsProvider(
                        base_url=profile.base_url,
                        request_path=profile.request_path,
                        model=profile.model,
                        api_key=app.state.profiles.secret(profile.id),
                        timeout_seconds=profile.timeout_seconds,
                        max_output_tokens=profile.max_output_tokens,
                        temperature=profile.temperature,
                        structured_output_mode=profile.structured_output_mode,
                        reasoning_effort=profile.reasoning_effort,
                        extra_body=profile.extra_body,
                        max_retries=profile.max_retries,
                        request_semaphore=app.state.model_semaphore,
                    )

                provider = ChatCompletionsEvaluationProvider(
                    executor=adapter(executor_profile),
                    finder=adapter(finder_profile),
                    executor_model=executor_profile.model,
                    finder_model=finder_profile.model,
                    precheck=adapter(precheck_profile) if precheck_profile else None,
                    precheck_model=precheck_profile.model if precheck_profile else None,
                )

            evidence_service = None
            if run.config.search_enabled and run.config.search_provider == "doubao_web_search":
                evidence_service = DoubaoEvidenceService.from_config(
                    run.config,
                    app.state.profiles.secret_key("doubao_search_api_key") or "",
                )

            async def persist_progress(_result, _completed_count, _total_count):
                app.state.store.save_run(run)

            completed = await EvaluationRunner(provider=provider, evidence_service=evidence_service).run(
                run,
                dataset.cases,
                checklists,  # type: ignore[arg-type]
                on_case_complete=persist_progress,
            )
            app.state.store.save_run(completed)
        except Exception as exc:
            run.status = RunStatus.FAILED
            run.finished_at = datetime.now(timezone.utc)
            run.errors.append(f"运行启动/调度失败: {type(exc).__name__}: {str(exc)[:500]}")
            app.state.store.save_run(run)
        finally:
            app.state.tasks.pop(run_id, None)

    @app.post("/api/runs/{run_id}/start")
    async def start_run(run_id: str):
        run = app.state.store.get_run(run_id)
        if not run:
            raise HTTPException(404, "运行不存在")
        existing_task = app.state.tasks.get(run_id)
        if existing_task and not existing_task.done():
            return run.model_dump(mode="json")
        if run.status in {RunStatus.COMPLETED, RunStatus.COMPLETED_WITH_WARNINGS, RunStatus.RUNNING}:
            return run.model_dump(mode="json")
        run.status = RunStatus.RUNNING
        run.started_at = datetime.now(timezone.utc)
        app.state.store.save_run(run)
        app.state.tasks[run_id] = asyncio.create_task(run_in_background(run_id))
        return run.model_dump(mode="json")

    @app.post("/api/runs/{run_id}/cancel")
    async def cancel_run(run_id: str):
        run = app.state.store.get_run(run_id)
        if not run:
            raise HTTPException(404, "运行不存在")
        if run.status in {RunStatus.COMPLETED, RunStatus.COMPLETED_WITH_WARNINGS, RunStatus.FAILED, RunStatus.CANCELLED}:
            return run.model_dump(mode="json")
        task = app.state.tasks.get(run_id)
        if task and not task.done():
            task.cancel()
        run.status = RunStatus.CANCELLED
        run.finished_at = datetime.now(timezone.utc)
        run.errors.append("用户已取消运行；保留已完成 case 的结果。")
        app.state.store.save_run(run)
        return run.model_dump(mode="json")

    @app.get("/api/runs")
    async def list_runs():
        return {"items": [run.model_dump(mode="json") for run in app.state.store.list_runs()]}

    @app.get("/api/runs/{run_id}")
    async def get_run(run_id: str):
        run = app.state.store.get_run(run_id)
        if not run:
            raise HTTPException(404, "运行不存在")
        run = _repair_run_for_output(run)
        dataset = app.state.store.get_dataset(run.dataset_id)
        total = len(dataset.cases) if dataset else 0
        payload = run.model_dump(mode="json")
        payload["progress"] = {
            "total_cases": total,
            "completed_cases": len(run.case_results),
            "remaining_cases": max(0, total - len(run.case_results)),
            "percent": round((len(run.case_results) / total) * 100, 1) if total else 0,
        }
        return payload

    @app.get("/api/runs/{run_id}/cases")
    async def list_cases(run_id: str):
        run = app.state.store.get_run(run_id)
        if not run:
            raise HTTPException(404, "运行不存在")
        run = _repair_run_for_output(run)
        return {"items": [result.model_dump(mode="json") for result in run.case_results]}

    @app.post("/api/runs/{run_id}/exports")
    async def create_export(run_id: str):
        run = app.state.store.get_run(run_id)
        if not run:
            raise HTTPException(404, "运行不存在")
        dataset = app.state.store.get_dataset(run.dataset_id)
        if not dataset:
            raise HTTPException(404, "数据集不存在")
        if run.status in {RunStatus.RUNNING, RunStatus.QUEUED}:
            # 允许导出已完成部分，但明确提醒这是中途快照。
            run.errors.append("导出时运行尚未结束；本文件只包含当前已完成的 case。")
            app.state.store.save_run(run)
        output = Path(".local/exports") / f"{run.id}.xlsx"
        all_evidence = [evidence for case_result in run.case_results for evidence in case_result.evidence]
        export_run(run, dataset, output, evidence=all_evidence)
        app.state.exports[run.id] = output
        return {"run_id": run.id, "path": str(output), "download": f"/api/exports/{run.id}/download"}

    @app.get("/api/exports/{run_id}/download")
    async def download_export(run_id: str):
        path = app.state.exports.get(run_id) or Path(".local/exports") / f"{run_id}.xlsx"
        if not path.exists():
            raise HTTPException(404, "导出文件不存在")
        return FileResponse(path, filename=path.name, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    return app


_INDEX_HTML = """<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>双模型迭代评测框架</title><style>body{font-family:system-ui,sans-serif;max-width:1100px;margin:0 auto;padding:24px;background:#f7f8fa;color:#1f2937}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px}.card{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:16px}button{background:#1f4e78;color:#fff;border:0;border-radius:6px;padding:8px 12px;cursor:pointer}input,select{padding:8px;margin:4px;border:1px solid #d1d5db;border-radius:6px}pre{white-space:pre-wrap;background:#f3f4f6;padding:10px;border-radius:6px;max-height:360px;overflow:auto}</style></head><body><h1>双模型迭代评测框架</h1><p>导入 checklist、Excel，运行模拟评测并导出人工仲裁工作簿。</p><div class='grid'><section class='card'><h2>规则</h2><input id='cf' type='file' accept='.md'><select id='cat'><option value='knowledge_qa'>知识问答</option><option value='cultural_creation'>文化创作</option></select><button onclick='ic()'>导入</button><pre id='co'></pre></section><section class='card'><h2>数据</h2><input id='df' type='file' accept='.xlsx'><button onclick='id()'>导入</button><pre id='do'></pre></section><section class='card'><h2>运行</h2><input id='did' placeholder='数据集 ID'><select id='provider'><option>demo</option><option>demo_pending</option><option>demo_finder_failure</option></select><button onclick='cr()'>创建并启动</button><pre id='ro'></pre></section><section class='card'><h2>结果</h2><input id='rid' placeholder='运行 ID'><button onclick='rr()'>刷新</button><button onclick='ex()'>导出</button><pre id='eo'></pre></section></div><script>const j=(i,v)=>document.getElementById(i).textContent=typeof v==='string'?v:JSON.stringify(v,null,2);async function ic(){let f=cf.files[0],d=new FormData();d.append('file',f);d.append('category',cat.value);j('co',await (await fetch('/api/checklists/import',{method:'POST',body:d})).json())}async function id(){let f=df.files[0],d=new FormData();d.append('file',f);let v=await (await fetch('/api/datasets/import',{method:'POST',body:d})).json();j('do',v);if(v.id)did.value=v.id}async function cr(){let v=await (await fetch('/api/runs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({dataset_id:did.value,config:{provider:provider.value}})})).json();j('ro',v);if(v.id){rid.value=v.id;await fetch('/api/runs/'+v.id+'/start',{method:'POST'});rr()}}async function rr(){j('eo',await (await fetch('/api/runs/'+rid.value)).json())}async function ex(){j('eo',await (await fetch('/api/runs/'+rid.value+'/exports',{method:'POST'})).json())}</script></body></html>"""


app = create_app()
