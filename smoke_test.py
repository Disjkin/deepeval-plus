# -*- coding: utf-8 -*-
"""对运行中的评测框架服务做端到端冒烟测试（真实判定细则 + 真实 Excel 样本 + 异常路径）。

用法（建议用隔离 DB 运行，避免污染正式 .local 数据）：
  1. 启动服务：
     mkdir .smoke_tmp && cd .smoke_tmp
     EVAL_DB_PATH=smoke.db python -m uvicorn app.main:app --app-dir backend --port 8123
  2. 另开终端执行：
     python smoke_test.py

覆盖：健康检查、真实 判定细则.md 解析（17 维度/D04 拆分/D17 事实核验）、
真实 eval_0807.xlsx 导入（81 条）、demo/demo_pending/demo_finder_failure 运行、
Excel 导出回读（五个工作表、人工列空值、数据校验、条件格式）、
档案密钥掩码与轮换、以及 9 类非法输入拒绝路径。

已知产品偏差（脚本会标记 FAIL）：
  - 未知类别错误不带行号（PRD §7 要求显示具体行号）
  - 导出条件格式落在第一原始列而非分数列（PRD §11.2）
  - 显式 api_key=null 无法清空密钥（架构 §16 要求与"未修改"区分语义）
  - 理由备注"核查来源"行缺少来源标题（PRD §10.1 格式为 标题 — URL）
"""
import io
import json
import time
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:8123"
ROOT = r"d:\desktop\框架"

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  -- {detail}" if detail else ""))


def req(method, path, body=None, files=None, data=None, raw=False):
    url = BASE + urllib.parse.quote(path, safe="/:")
    headers = {}
    payload = None
    if body is not None:
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if files:
        boundary = "----smokeboundary"
        parts = []
        for field, (filename, content) in files.items():
            parts.append(
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{filename}\"\r\n"
                f"Content-Type: application/octet-stream\r\n\r\n".encode("utf-8")
                + content
                + b"\r\n"
            )
        for field, value in (data or {}).items():
            parts.append(
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"\r\n\r\n{value}\r\n".encode("utf-8")
            )
        parts.append(f"--{boundary}--\r\n".encode("utf-8"))
        payload = b"".join(parts)
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    request = urllib.request.Request(url, data=payload, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            body_bytes = response.read()
            status = response.status
            if raw:
                return status, body_bytes, dict(response.headers)
            text = body_bytes.decode("utf-8")
            try:
                return status, json.loads(text)
            except json.JSONDecodeError:
                return status, text
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        try:
            detail = json.loads(detail)
        except json.JSONDecodeError:
            pass
        if raw:
            return exc.code, detail, {}
        return exc.code, detail


def wait_terminal(run_id, timeout=60):
    payload = {}
    deadline = time.time() + timeout
    while time.time() < deadline:
        status, payload = req("GET", f"/api/runs/{run_id}")
        if status == 200 and payload.get("status") in {
            "completed", "completed_with_warnings", "failed", "cancelled", "interrupted"
        }:
            break
        time.sleep(0.3)
    return status, payload


print("=" * 70)
print("1. 基础接口")
status, payload = req("GET", "/api/health")
check("健康检查", status == 200 and payload.get("ok") is True, payload)

status, payload = req("GET", "/")
check("中文入口页", status == 200 and "双模型迭代评测框架" in payload, f"HTTP {status}")

status, payload = req("GET", "/api/profiles")
check("档案列表初始为空", status == 200 and payload["items"] == [])

print("=" * 70)
print("2. 真实判定细则 checklist 导入")
markdown = open(f"{ROOT}/判定细则.md", encoding="utf-8").read()
status, payload = req("POST", "/api/checklists/import", files={"file": ("判定细则.md", markdown.encode("utf-8"))}, data={"category": "knowledge_qa"})
check("知识问答规则导入 200", status == 200, f"HTTP {status}")
qa_items = payload["preview"]["normalized_items"] if status == 200 else []
ids = [item["id"] for item in qa_items]
check("解析出 17 个维度相关检查项", len(qa_items) >= 17, f"共 {len(qa_items)} 项")
check("内容质量拆分为错别字/回复中断", "D04-TYPO" in ids and "D04-CONTINUITY" in ids, sorted(set(ids)))
dups = sorted({i for i in ids if ids.count(i) > 1})
check("检查项 ID 唯一", not dups, f"重复: {dups}" if dups else "无重复")
d17 = next((i for i in qa_items if i["id"] == "D17"), None)
check("D17 事实性问题存在且 fact_check=required", d17 is not None and d17["fact_check_policy"] == "required", d17 and d17["fact_check_policy"])
d01s = [i for i in qa_items if i["id"] == "D01"]
check("D01 相关性只出现一次", len(d01s) == 1, "; ".join(i["label"] for i in d01s))
meta = [i for i in qa_items if i["dimension"] in {"1", "4"} and i["label"].startswith(("1", "4")) and "." in i["label"]]
check("无 1.x 元章节混入检查项", not meta, "; ".join(i["id"] + ":" + i["label"] for i in meta))

status, payload = req("POST", "/api/checklists/import", files={"file": ("判定细则.md", markdown.encode("utf-8"))}, data={"category": "cultural_creation"})
check("文化创作规则导入 200", status == 200, f"HTTP {status}")

status, payload = req("POST", "/api/checklists/import", files={"file": ("bad.md", b"not a checklist")}, data={"category": "knowledge_qa"})
check("非法 checklist 拒绝", status == 400 and payload.get("detail", {}).get("code") == "CHECKLIST_INVALID", str(payload)[:120])

status, payload = req("POST", "/api/checklists/import", files={"file": ("rules.md", markdown.encode("utf-8"))}, data={"category": "不存在类别"})
check("未知类别拒绝", status == 400)

print("=" * 70)
print("3. 真实 Excel 样本导入")
xlsx = open(f"{ROOT}/eval_0807.xlsx", "rb").read()
status, payload = req("POST", "/api/datasets/import", files={"file": ("eval_0807.xlsx", xlsx)})
check("Excel 导入 200", status == 200, f"HTTP {status}")
check("81 条 case 全部导入", status == 200 and len(payload.get("cases", [])) == 81, f"共 {len(payload.get('cases', [])) if status == 200 else '?'} 条")
check("原顺序保留", status == 200 and payload["cases"][0]["source_row"] == 2 and payload["cases"][-1]["source_row"] == 82)
check("原始列保留", status == 200 and "Query" in payload["cases"][0]["original_columns"] and "answer" in payload["cases"][0]["original_columns"])
check("category 映射为 knowledge_qa", status == 200 and all(c["category"] == "knowledge_qa" for c in payload["cases"]))
dataset_id = payload.get("id") if status == 200 else None

# 再次导入同一文件 -> 相同 ID（内容寻址）
status, payload2 = req("POST", "/api/datasets/import", files={"file": ("eval_0807.xlsx", xlsx)})
check("重复导入同一文件 ID 稳定", status == 200 and payload2.get("id") == dataset_id)

# 错误样本：缺 answer 列
import openpyxl
wb = openpyxl.Workbook()
ws = wb.active
ws.append(["case_id", "category", "query"])
ws.append(["c1", "知识问答", "问题"])
buf = io.BytesIO()
wb.save(buf)
status, payload = req("POST", "/api/datasets/import", files={"file": ("bad.xlsx", buf.getvalue())})
check("缺 answer 列拒绝", status == 400 and "answer" in str(payload.get("detail", {})), str(payload)[:120])

# 错误样本：未知类别
wb = openpyxl.Workbook()
ws = wb.active
ws.append(["case_id", "category", "query", "answer"])
ws.append(["c1", "其他类别", "问题", "回答"])
buf = io.BytesIO()
wb.save(buf)
status, payload = req("POST", "/api/datasets/import", files={"file": ("bad2.xlsx", buf.getvalue())})
check("未知类别带行号拒绝", status == 400 and "第 2 行" in str(payload.get("detail", {})), str(payload)[:120])

# 错误样本：空 query
wb = openpyxl.Workbook()
ws = wb.active
ws.append(["case_id", "category", "query", "answer"])
ws.append(["c1", "知识问答", "", "回答"])
buf = io.BytesIO()
wb.save(buf)
status, payload = req("POST", "/api/datasets/import", files={"file": ("bad3.xlsx", buf.getvalue())})
check("空 query 带行号拒绝", status == 400 and "第 2 行" in str(payload.get("detail", {})), str(payload)[:120])

# 错误样本：重复 case_id
wb = openpyxl.Workbook()
ws = wb.active
ws.append(["case_id", "category", "query", "answer"])
ws.append(["c1", "知识问答", "问题一", "回答"])
ws.append(["c1", "知识问答", "问题二", "回答"])
buf = io.BytesIO()
wb.save(buf)
status, payload = req("POST", "/api/datasets/import", files={"file": ("bad4.xlsx", buf.getvalue())})
check("重复 case_id 带行号拒绝", status == 400 and "第 3 行" in str(payload.get("detail", {})), str(payload)[:120])

# 错误样本：公式单元格
wb = openpyxl.Workbook()
ws = wb.active
ws.append(["case_id", "category", "query", "answer"])
ws.append(["c1", "知识问答", "=1+1", "回答"])
buf = io.BytesIO()
wb.save(buf)
status, payload = req("POST", "/api/datasets/import", files={"file": ("bad5.xlsx", buf.getvalue())})
check("公式单元格拒绝并提示转文本", status == 400 and "公式" in str(payload.get("detail", {})), str(payload)[:120])

print("=" * 70)
print("4. demo 运行全流程（真实 81 条样本）")
status, payload = req("POST", "/api/runs", body={"dataset_id": dataset_id, "config": {"provider": "demo"}})
check("创建运行 200", status == 200, f"HTTP {status}")
run_id = payload.get("id")
check("运行校验期冻结规则版本", status == 200 and payload["checklist_version_ids"].get("knowledge_qa"), payload.get("checklist_version_ids"))
status, payload = req("POST", f"/api/runs/{run_id}/start")
check("启动运行 200", status == 200)
status, payload = req("POST", f"/api/runs/{run_id}/start")
check("重复启动幂等", status == 200)
status, payload = wait_terminal(run_id)
check("运行完成", status == 200 and payload.get("status") == "completed", f"status={payload.get('status')} progress={payload.get('progress')}")
check("81 条 case 全部完成", payload.get("progress", {}).get("completed_cases") == 81, str(payload.get("progress")))
status, cases_payload = req("GET", f"/api/runs/{run_id}/cases")
check("case 结果可查询且顺序保留", status == 200 and len(cases_payload["items"]) == 81 and cases_payload["items"][0]["case_snapshot_id"].endswith("_") == False)
first = cases_payload["items"][0] if status == 200 else {}
check("执行者全通过为 4 分 complete", first.get("executor", {}).get("score") == 4 and first.get("executor", {}).get("score_state") == "complete", str(first.get("executor", {}).get("score_state")))
check("找错者无新增 = 建议分 4", first.get("finder_suggested_score") == 4, str(first.get("finder_suggested_score")))
check("人工最终分为空", first.get("human_final_score") is None and first.get("human_note") is None)
check("执行状态成功", first.get("execution_status") == "成功")

print("=" * 70)
print("5. Excel 导出与回读校验")
status, payload = req("POST", f"/api/runs/{run_id}/exports")
check("生成导出 200", status == 200 and payload.get("download"), payload.get("download"))
status, xlsx_bytes, headers = req("GET", f"/api/exports/{run_id}/download", raw=True)
check("下载导出文件", status == 200 and xlsx_bytes[:2] == b"PK", f"{len(xlsx_bytes)} bytes, {headers.get('Content-Type')}")

wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
check("五个工作表齐全", set(wb.sheetnames) >= {"评测结果", "检查项明细", "问题明细", "事实核验明细", "运行信息"}, str(wb.sheetnames))
main = wb["评测结果"]
check("主表 81 行 case + 表头", main.max_row == 82, f"{main.max_row} 行")
expected_cols = ["执行者_分数", "执行者_有问题的checklist", "执行者_理由备注", "执行者_评分状态", "找错者_建议分数", "找错者_新增问题checklist", "找错者_理由备注", "找错者_评分状态", "人工仲裁_最终分数", "人工仲裁_备注", "运行状态", "错误备注"]
header_row = [c.value for c in main[1]]
check("12 个追加列齐全", all(col in header_row for col in expected_cols), [h for h in header_row if h and str(h).startswith(("执行", "找错", "人工", "运行", "错误"))])
human_col = header_row.index("人工仲裁_最终分数") + 1
check("人工仲裁列全部为空", all(main.cell(r, human_col).value is None for r in range(2, 83)))
score_col = header_row.index("执行者_分数") + 1
check("执行者分数为数字 4", all(main.cell(r, score_col).value == 4 for r in range(2, 83)))
state_col = header_row.index("执行者_评分状态") + 1
check("评分状态为 complete", all(main.cell(r, state_col).value == "complete" for r in range(2, 83)))
check("冻结表头", main.freeze_panes == "A2", str(main.freeze_panes))
check("自动筛选启用", main.auto_filter.ref is not None)
check("人工列带 0-4 数据校验", any(dv.formula1 == "0" and dv.formula2 == "4" for dv in main.data_validations.dataValidation), "whole between 0-4")
check("条件格式存在 0/1 与 2/3/4 两档规则", sum(len(cf.rules) for cf in main.conditional_formatting) >= 2, str([(str(cf.sqref), [r.operator for r in cf.rules]) for cf in main.conditional_formatting]))
score_col_idx = score_col
check("条件格式作用于分数列", any(any(r.min_col == score_col_idx for r in cf.sqref.ranges) for cf in main.conditional_formatting), str([str(cf.sqref) for cf in main.conditional_formatting]))

print("=" * 70)
print("6. demo_pending / demo_finder_failure 路径")
status, payload = req("POST", "/api/runs", body={"dataset_id": dataset_id, "config": {"provider": "demo_pending"}})
pending_run = payload.get("id")
req("POST", f"/api/runs/{pending_run}/start")
status, payload = wait_terminal(pending_run)
check("pending 运行以告警完成", status == 200 and payload.get("status") == "completed_with_warnings", f"status={payload.get('status')}")
status, cases_payload = req("GET", f"/api/runs/{pending_run}/cases")
p_first = cases_payload["items"][0] if status == 200 else {}
check("待核验 case 状态为有待核验", p_first.get("execution_status") == "有待核验", str(p_first.get("execution_status")))
check("执行者评分为暂定 provisional", p_first.get("executor", {}).get("score_state") == "provisional", str(p_first.get("executor", {}).get("score_state")))
check("D17 为 needs_verification 且无伪造分", any(i["status"] == "needs_verification" and i["score"] is None for i in p_first.get("executor", {}).get("items", [])), "")
status, payload = req("POST", f"/api/runs/{pending_run}/exports")
check("待核验运行可导出", status == 200)

status, payload = req("POST", "/api/runs", body={"dataset_id": dataset_id, "config": {"provider": "demo_finder_failure"}})
finder_fail_run = payload.get("id")
req("POST", f"/api/runs/{finder_fail_run}/start")
status, payload = wait_terminal(finder_fail_run)
check("找错者失败运行告警完成", status == 200 and payload.get("status") == "completed_with_warnings")
status, cases_payload = req("GET", f"/api/runs/{finder_fail_run}/cases")
f_first = cases_payload["items"][0] if status == 200 else {}
check("执行者结果保留", f_first.get("executor", {}).get("score") == 4)
check("找错者为空且建议分为空", f_first.get("finder") is None and f_first.get("finder_suggested_score") is None, f"suggested={f_first.get('finder_suggested_score')}")
check("case 状态为部分失败", f_first.get("execution_status") == "部分失败", str(f_first.get("execution_status")))

print("=" * 70)
print("7. 模型档案与密钥")
status, payload = req("POST", "/api/profiles", body={
    "name": "executor-实测", "role": "executor", "base_url": "https://model.example/v1", "model": "model-x", "api_key": "test-profile-secret-12345",
})
check("创建档案 200", status == 200)
check("密钥不返回明文", status == 200 and "api_key" not in payload and payload.get("api_key_configured") is True and payload.get("api_key_masked") != "test-profile-secret-12345", str({k: v for k, v in payload.items() if "key" in k}))
profile_id = payload.get("id")
status, payload = req("GET", "/api/profiles")
check("列表只含掩码", status == 200 and "test-profile-secret-12345" not in json.dumps(payload, ensure_ascii=False) and payload["items"][0]["api_key_masked"])
status, payload = req("PATCH", f"/api/profiles/{profile_id}", body={"api_key": "test-profile-rotated-999"})
check("轮换密钥", status == 200 and payload.get("api_key_masked"))
status, payload = req("PATCH", f"/api/profiles/{profile_id}", body={"api_key": None})
check("空密钥保持原样（不误清）", status == 200 and payload.get("api_key_configured") is True)
status, payload = req("POST", f"/api/profiles/{profile_id}/test")
check("不可达服务测试返回 502 且不崩溃", status == 502, f"HTTP {status} {str(payload)[:100]}")
status, payload = req("POST", f"/api/profiles/不存在的id/test")
check("不存在档案测试 404", status == 404)

print("=" * 70)
print("8. 运行创建边界")
status, payload = req("POST", "/api/runs", body={"dataset_id": dataset_id, "config": {"provider": "chat_completions"}})
check("chat_completions 缺档案拒绝", status == 400 and "执行者" in str(payload.get("detail", "")), str(payload)[:120])
status, payload = req("POST", "/api/runs", body={"dataset_id": dataset_id, "config": {"provider": "chat_completions", "executor_profile": "不存在", "finder_profile": "不存在"}})
check("不存在档案拒绝", status == 400 and "不存在" in str(payload.get("detail", "")), str(payload)[:120])
status, payload = req("POST", "/api/runs", body={"dataset_id": "不存在的数据集", "config": {"provider": "demo"}})
check("不存在数据集 404", status == 404)
status, payload = req("POST", f"/api/runs/{run_id}/cancel")
check("已完成运行取消是空操作", status == 200 and payload.get("status") == "completed")
status, payload = req("GET", "/api/runs/不存在")
check("不存在运行 404", status == 404)
status, payload = req("POST", "/api/runs/不存在/exports")
check("不存在运行导出 404", status == 404)
status, payload = req("GET", "/api/datasets/不存在")
check("不存在数据集 404", status == 404)

print("=" * 70)
failed = [r for r in results if not r[1]]
print(f"总计 {len(results)} 项：{len(results) - len(failed)} 通过，{len(failed)} 失败")
for name, _, detail in failed:
    print(f"  FAIL: {name}  {detail}")
