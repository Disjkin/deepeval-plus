# 双模型迭代评测框架：项目架构

- 文档版本：v1.3
- 更新日期：2026-09-05
- 状态：待实现的架构基线
- 需求依据：`prd.md`
- 进度依据：`project_status.md`
- 独立 Agent 契约：`browser_agent_spec.md` v1.0

## 1. 架构目标与约束

构建一个本机运行的单用户评测应用：读取 Excel case 与 Markdown checklist，调度一个辅助轻量模型和两个评测角色，按需获取事实证据，保存可追溯结果并导出 Excel 供人工仲裁。

必须遵守以下约束：

1. 分值仅允许 0、1、2、3、4，0/1 为 badcase，2/3/4 为可用。
2. 最低分计算由确定性代码完成，模型负责检查项判断和问题依据。
3. 执行者结果不可被找错者覆盖，人工最终分不可由模型填写。
4. 找错者只补查当前 checklist 内遗漏问题，不设置第三个模型裁决者。
5. 轻量模型初筛可以被补充，不能决定后续是否有资格核验。
6. 搜索、模型协议与业务逻辑隔离，用户配置服务地址和凭据。
7. 失败、待核验、无适用项与正常通过必须在数据和界面中明确区分。
8. Browser Agent 独立开发、独立运行；评测框架仅通过 HTTP 客户端调用，不持有浏览器实例，不共享 Agent 数据库和内部模型密钥。

## 2. 本版技术选择

以下为设计默认值，实际依赖版本在项目初始化时锁定，不声称当前已经安装或测试。

| 层 | 默认选择 | 目的 |
| --- | --- | --- |
| 前端 | React + TypeScript + Vite | 中文配置表单、导入预览、任务列表、结果查看 |
| 后端 | Python + FastAPI + Pydantic | HTTP API、输入校验、结构化评测契约 |
| 网络 | HTTPX AsyncClient | 模型、可选 HTTP 搜索与正文、独立 Agent 任务 API 调用 |
| 持久化 | SQLite + SQLAlchemy，迁移脚本 | 保存运行状态、检查结果、证据和尝试记录 |
| 调度 | 单后端进程内 asyncio worker + 数据库任务状态 | 有界并发与可恢复任务，不引入消息队列 |
| Excel | openpyxl | `.xlsx` 读取、格式化导出和数据校验 |
| Markdown | Python Markdown 解析器 + 自定义规则提取 | 保留原文并生成稳定的检查项对象 |
| 网页提取 | HTML 解析及正文提取组件 | 从公开网页提取可引用的证据文本 |
| 测试 | pytest；前端工具随脚手架选定 | 校验评分、接口契约、恢复逻辑和关键用户流程 |

评测应用自身采用单后端服务：前端构建产物由后端提供，用户浏览器访问同源页面。选择 Browser Agent 取证时，另外启动独立 Agent 服务，两者通过 HTTP 通信。开发时可使用前端开发服务器代理评测后端。两个工程首版各自一个调度器实例，不共享进程内状态；扩展多进程时分别设计任务租约及共享限流。

FastAPI 提供基于类型的 API 开发能力，选其作为后端是本项目的设计选择；见 [FastAPI 官方文档](https://fastapi.tiangolo.com/)。Excel 读写采用 [openpyxl 官方文档](https://openpyxl.readthedocs.io/en/stable/) 所描述的 `.xlsx` 能力。

## 3. 总体组件

```mermaid
flowchart LR
    UI[中文 Web 界面] --> API[FastAPI API]
    API --> CFG[配置与凭据服务]
    API --> IMP[Excel 与 Markdown 导入]
    API --> ORC[评测编排器]
    API --> EXP[结果查看与 Excel 导出]
    ORC --> PRE[轻量预检]
    ORC --> EXEC[执行者]
    ORC --> FIND[找错者]
    PRE --> MP[模型协议适配器]
    EXEC --> MP
    FIND --> MP
    ORC --> EV[证据服务]
    EV --> SP[搜索适配器]
    EV --> FP[正文适配器]
    EV --> BAC[BrowserAgentClient]
    BAC --> BA[独立 Browser Agent 服务]
    BA --> DL[按域名队列与限流]
    DL --> BP[浏览器会话池]
    EXEC --> SC[评分与结果校验]
    FIND --> SC
    IMP --> DB[(SQLite)]
    ORC --> DB
    EV --> DB
    SC --> DB
    EXP --> DB
    EXP --> FS[本地快照和导出文件]
```

业务层只依赖内部规范化对象，不直接理解某家服务的请求字段或返回结构。网页、用户 answer 和模型输出均作为待处理数据，不作为应用指令执行。

## 4. 建议目录

以下为后续开发目录，不代表本次已经创建。

```text
project/
  prd.md
  architecture.md
  project_status.md
  backend/
    app/
      main.py
      api/                 # 配置、规则、数据集、运行、结果、导出 API
      schemas/             # Pydantic 请求、模型输出及领域契约
      domain/
        scoring.py         # 0～4 最低分、可用性、未决状态传播
        findings.py        # 问题校验、去重和新增关系
        checklist.py       # 规则约束与适用性
      services/
        imports.py
        checklist_service.py
        config_service.py
        evidence_service.py
        evaluation_service.py
        export_service.py
      providers/
        browser_agent_client.py # 只实现远程任务客户端，不控制浏览器
        model_base.py
        chat_completions.py
        search_base.py
        generic_http_search.py
        content_base.py
        public_web_content.py
        generic_http_content.py
      orchestration/
        runner.py
        budgets.py
        retry.py
        recovery.py
      prompts/
        precheck.md
        executor.md
        finder.md
      storage/
        models.py
        repositories.py
        migrations/
    tests/
      unit/
      integration/
      fixtures/            # 明确标注为测试用途的规则、case 与模拟响应
  frontend/
    src/
      pages/
      components/
      api/
      types/
  checklists/              # 两类正式配置待绑定；已有产品文档目录中的判定细则.md 共同基线
  .local/                  # 运行时本地目录，必须加入 .gitignore
    app.db
    uploads/
    snapshots/
    exports/
    logs/
```

`.local/` 和项目根目录 `.env` 不提交版本库。API Key 保存在 `.env`，正式数据不混入测试 fixtures；示例密钥只使用无效占位值。用户原始 Excel 和 Markdown 不被原位修改。

## 5. 核心领域对象

### 5.1 Case 与规则

```text
CaseSnapshot
  id, dataset_id, source_sheet, source_row
  original_case_id, category: knowledge_qa | cultural_creation
  query: string
  answer: string                         # 允许空字符串
  reference_material: string | null
  evaluation_as_of: date
  original_columns: JSON
  content_hash: string

ChecklistVersion
  id, category, source_filename, source_markdown
  normalized_items: ChecklistItem[]
  parser_version, content_hash, created_at

ChecklistItem
  id, dimension, label, criterion
  applicable_when: string | null
  score_rules: map<int 0..4, string>
  fact_check_policy: as_needed | required | not_required
  enabled: bool
```

`fact_check_policy` 仅用于证据路由。即使为 `not_required`，也不允许输出没有事实依据的指控；执行者可以在出现意外事实依赖时提出补查并记录原因。

当前规则依据还包括 `D:\desktop\产品文档\判定细则.md` v2.0：保留原 16 个维度编号，新增第 17 维度“事实性问题”。规范化时，第 4 维度“内容质量”拆成“错别字”和“回复中断”两个稳定检查项，其他类型不得写入该维度的问题列表。事实主张抽取和证据判断关联第 17 维度及实际适用的其他独立规则，不自动连带降低内容质量。

维度名称、编号与检查项 ID 分开存储。旧版内容质量包含事实判断，与新版语义不同；导入时创建新规则版本，不自动改写历史结果。两类任务可以复用共同维度定义，但仍需分别绑定启用项与适用条件。

### 5.2 检查项结果与问题

```text
ItemResult
  run_case_id, stage_attempt_id, role, checklist_id
  status: pass | problem | not_applicable | needs_verification
  score: integer 0..4 | null
  findings: Finding[]
  pending_concerns: PendingConcern[]
  rationale: string

Finding
  id, role: executor | finder, checklist_id
  label: string                          # 程序从快照填充，防止模型改名
  score: integer 0..3
  summary: string
  answer_quote: string | null
  location: string | null
  query_requirement: string | null
  explanation: string
  score_rule_basis: string
  evidence_ids: string[]
  claim_ids: string[]
  novelty_reason: string | null          # 找错者必需
  possible_duplicate_of: string | null

PendingConcern
  id, checklist_id, claim_ids, description
  reason: string
  score: null
```

约束：

- `pass` 的 score 为 4；`problem` 的 score 为其问题最低分，且至少有一个 Finding。
- `not_applicable` 的 score 为 null，须有适用性解释。
- `needs_verification` 的 score 为 null，不混入正式问题列表；同一项若已有确定问题且另有未决问题，可保留 `problem`、已知最低分和非空 `pending_concerns`，使整体评分暂定。
- 模型引用的检查项必须属于本次类别的启用快照；标签由后端回填。
- 非空 `answer_quote` 应能对应答案原文；缺失类问题允许空引文，但需给出 query 要求和缺失说明。
- 事实类 Finding 必须引用存在的证据或可复核的确定性核验记录；不足时转为 PendingConcern 或要求模型修正。
- 经搜索发现的事实性错误，其 `evidence_ids` 必须至少解析到一条本次运行实际获取、被该角色用于反驳事实的网页证据。该证据的 `source_type` 必须为 `web`、获取状态成功，`url` 必须是实际检索来源的非空绝对 HTTP(S) URL；空链接或无效地址不得满足有效证据约束。导出 URL 由后端从这些 Evidence 记录读取，不采用模型另外填写的自由文本 URL。

### 5.3 事实、证据与角色判断

```text
Claim
  id, run_case_id, created_by: precheck | executor | finder
  statement, answer_quote, location
  checklist_ids: string[]
  verification_reason
  target_time: string | null
  verification_method: reference | web | deterministic | none
  suggested_queries: string[]

Evidence
  id, run_id, source_type: reference | web | deterministic
  url: string | null
  title, excerpt, content_hash
  published_at: datetime | null
  fetched_at: datetime
  query_text: string | null
  target_time: string | null
  retrieval_status: success | failed | unavailable
  provenance: JSON

ClaimAssessment
  claim_id, role: executor | finder, stage_attempt_id
  verdict: supported | contradicted | insufficient | conflicting | not_needed
  evidence_ids: string[]
  explanation: string
```

Evidence 是来源记录，ClaimAssessment 是某个模型对证据的解释，两者不合并成一个全局“事实真相”字段。找错者可以添加新证据和不同判断，但不能覆盖执行者的历史判断。

### 5.4 角色与 case 汇总

```text
RoleResult
  role, stage_attempt_id
  score: integer 0..4 | null
  score_state: complete | provisional | pending | no_applicable | failed | not_run
  usability: usable | badcase | null
  items: ItemResult[]
  findings: Finding[]
  pending_concerns: PendingConcern[]
  coverage: list<checklist_id, check_state, note>

CaseResult
  run_id, case_snapshot_id, checklist_version_id
  executor: RoleResult | null
  finder: RoleResult | null
  finder_new_issue_min_score: integer 0..3 | null
  finder_suggested_score: integer 0..4 | null
  finder_score_state
  human_final_score: null                # 首版应用只导出空白人工列
  human_note: null
  execution_status
  errors: JSON[]
```

导出时，找错者列显示 `finder_suggested_score`；新增问题最低分属于内部明细，不能与补查建议分混淆。首版不提供模型写入人工分数的通路。

## 6. 评分计算与去重

### 6.1 执行者聚合

```text
assert 所有启用检查项均有且仅有一个结果
assert 所有非空分数都是合法整数
known_scores = 所有适用且已能判断的检查项分数
executor_score = min(known_scores) if known_scores else null

若调用失败或结果结构不完整：failed，不生成成功评分
否则若没有适用项：no_applicable
否则若存在未决项或 pending_concerns：
  known_scores 非空 -> provisional
  known_scores 为空 -> pending
否则：complete
```

只检查了部分 checklist 的返回属于结构不完整，不能通过“忽略缺失项”算完整结果。需修正输出，仍失败则保留阶段错误。

### 6.2 补查聚合

1. 校验找错者覆盖所有启用项，新增问题均关联当前规则。
2. 去除可以确定的已有问题重复项。
3. 计算新增问题最低分；将其与执行者非空分数取最小值。
4. 传播执行者尚未解决的待核验状态和找错者新增待核验状态。
5. 找错者阶段失败时，建议分为空；不能只根据执行者分数生成“成功补查”结果。

找错者没有重新执行完整评分，所以它的补查建议不得高于执行者有效分数。人工仲裁不受这个单调限制。

### 6.3 去重策略

- 去重范围为同一 case、同一 checklist 项、同一事实或同一缺失要求。
- 对检查项 ID、规范化原文位置、关联 claim 和问题描述生成候选指纹。
- 找错者输出 `novelty_reason` 并可引用已有问题 ID。
- 可以确定为同一问题的重复项不进入新增清单；保留被过滤记录供追溯。
- 仅标签相同不得自动去重；标签相同但原文位置或事实对象不同，仍可为新增。
- 无法确定的语义重复保留并标记疑似重复，交人工查看，不静默删除可能的遗漏。

最低分不因重复出现而继续扣分，但重复项会污染统计与人工查看，因此仍须处理。语义去重的质量需要实际样本检验。

## 7. 模型协议适配器

### 7.1 内部接口

以下为契约示意，不是本次已实现的代码：

```python
class ModelProvider:
    async def test_connection(self, profile) -> ConnectionTestResult: ...
    async def generate(self, request: ModelRequest) -> ModelResponse: ...

class ModelRequest:
    messages: list
    output_schema_name: str
    generation_options: dict
    timeout_seconds: int
    trace_id: str

class ModelResponse:
    raw_text: str
    parsed_payload: dict | None
    usage: dict | None
    finish_reason: str | None
    provider_request_id: str | None
    latency_ms: int
```

首版不要求模型具备原生 function calling 或自带网搜。通过约定的结构化响应请求证据，由编排器调用搜索工具。

### 7.2 默认兼容配置

```json
{
  "name": "executor-profile",
  "protocol": "chat_completions",
  "base_url": "https://your-model-service.example/v1",
  "request_path": "chat/completions",
  "api_key_ref": "local-secret-ref",
  "model": "your-model-name",
  "timeout_seconds": 120,
  "max_retries": 2,
  "temperature": null,
  "max_output_tokens": 6000,
  "structured_output_mode": "prompt_json",
  "extra_body": {}
}
```

- 上述域名和名称都是示例，禁止作为默认可用服务发起请求。
- URL 拼接采用明确规则：去掉 Base URL 尾部 `/`，拼接去掉首部 `/` 的请求路径；不自动添加 `/v1`。
- 提供方配置可选择结构化输出能力；默认使用提示词要求 JSON 并由本地校验，避免强制依赖所有服务都支持相同的 JSON Schema 参数。
- 输出截断、非法 JSON、缺检查项和越界分数统一进入结构校验错误处理。
- 普通额外参数不允许覆盖受控的 messages、model、鉴权 Header 和运行 ID。
- API Key 通过安全引用解析，示例请求和快照不含明文密钥。

### 7.3 角色响应协议

```text
EvidenceRequestEnvelope
  action: request_evidence
  requests: list<claim, checklist_ids, query, target_time, reason>

FinalEnvelope
  action: final
  role: precheck | executor | finder
  payload: 对应角色的结构化结果
```

轻量模型输出 Claim 列表。执行者和找错者可以先发出 `request_evidence`，收到证据后给出 `final`。每角色补查轮数有上限，达到上限后必须根据已有证据输出结果及未决项。

格式修正只要求修正结构或明确无效引用，不能诱导模型凭空补充证据。每次网络调用最多 `1 + max_retries` 次尝试；单次最终结果最多额外进行一次格式修正调用，所有请求继续受 case 总超时约束。

## 8. 搜索与正文适配器

### 8.1 内部接口

```python
class SearchProvider:
    async def test_connection(self, profile) -> ConnectionTestResult: ...
    async def search(self, query: SearchQuery) -> list[SearchHit]: ...

class ContentProvider:
    async def fetch(self, request: ContentRequest) -> DocumentContent: ...
```

```text
SearchQuery
  query, target_time, max_results, trace_id

SearchHit
  title, url, snippet: string | null
  content: string | null
  published_at: datetime | null
  provider_metadata: dict

DocumentContent
  url, title, text, fetched_at
  published_at: datetime | null
  content_hash, fetch_status, error_code
```

搜索只负责发现来源，证据服务负责组织结果，评测角色负责判断支持或反驳。来源日期缺失时保留 null，不推测发布时间。

### 8.2 通用 HTTP JSON 搜索配置

```json
{
  "name": "custom-search",
  "adapter": "generic_http_json",
  "base_url": "https://your-search-service.example",
  "request_path": "search",
  "method": "POST",
  "auth": {
    "type": "bearer",
    "header_name": "Authorization",
    "api_key_ref": "local-search-secret-ref"
  },
  "query_field": "query",
  "count_field": "limit",
  "fixed_params": {},
  "response_mapping": {
    "results_path": "data.results",
    "title_path": "title",
    "url_path": "url",
    "snippet_path": "snippet",
    "content_path": "content",
    "published_at_path": "published_at"
  },
  "timeout_seconds": 30,
  "max_results_per_query": 5
}
```

支持范围：

- GET：查询字段和固定参数放入 query parameters。
- POST：查询字段和固定参数放入 JSON body。
- `auth.type` 支持 `none`、`bearer`、`header_api_key`。
- 字段路径支持明确的点分对象路径；列表路径指向数组，其他映射相对数组元素读取。
- URL 为必需字段；title 缺失可显示来源域名；摘要、正文与日期可为空。
- 不支持任意脚本、任意模板执行、特殊签名、XML 和复杂分页；遇到这些服务清楚报告适配器限制。
- 若查询字段嵌套或供应商协议超出通用范围，新增专用适配器，编排器和评分模块保持不变。

### 8.3 正文获取

内置正文获取支持公开 HTML 和纯文本 URL，限制响应大小、跳转次数与耗时。PDF、登录页和动态渲染页面首版不保证支持；服务返回可用正文时仍可以使用。

可配置的 HTTP JSON 正文服务沿用声明式配置，至少包括 Base URL、路径、方法、鉴权、URL 参数名、正文及标题映射。若搜索结果已有足够正文，可跳过正文请求。

由搜索结果带入的 URL 禁止访问本机管理地址、链路本地地址和私网资源；用户主动配置的模型、搜索、正文服务地址允许按配置使用本地或私网服务。两者必须分开校验，避免阻断用户自建接口，也避免网页链接把请求引向本地服务。

### 8.4 独立 Browser Agent 客户端

Browser 模式由评测框架的 `BrowserAgentClient` 调用独立工程，具体服务契约以 `browser_agent_spec.md` 为唯一规范。评测代码不安装浏览器依赖，不复用 Agent 内部 Python 类，不访问其数据库、Cookie 或模型密钥。

```python
class BrowserAgentClient:
    async def capabilities(self) -> dict: ...
    async def submit(self, request: dict) -> dict: ...
    async def status(self, task_id: str) -> dict: ...
    async def result(self, task_id: str) -> dict: ...
    async def cancel(self, task_id: str) -> dict: ...
    async def resume(self, task_id: str) -> dict: ...
```

配置包含 Agent Base URL、服务 API Key、profile_id、接口版本、HTTP 超时及轮询间隔。任务提交使用 `/v1/research-tasks`，在本地先保存幂等键与预留预算，再保存返回 task_id。HTTP 调用超时不等价于远程任务失败。

`EvidenceService` 按配置选择现有 HTTP 搜索／正文组合，或调用 Agent 异步取证任务。两条路径最终映射为相同的 Claim、Evidence 和来源关联；不得强迫有状态的 Agent 契约退化成一个无状态同步 `search()`。

Agent 来源写入本地 Evidence 时校验 source_id、实际来源 URL、摘录、获取状态和时间，并在 provenance 保存 task_id、result_revision、发现 URL 和配置版本。主体证据保存必要本地快照，不能只留 Agent 机器上的文件路径；角色评分仍由执行者和找错者完成。

Browser Agent 内部使用每域队列、并发许可与速率令牌，并有全局活动页面上限。该限制跨所有远程任务共享，不在评测侧按每次 HTTP 请求重新构建一个限流器。首版按主动取证操作计数，底层网络流量另行观测，边界见独立服务文档。

## 9. 事实核验编排

```text
1. 建立 case 的共享检索预算与截止时间。
2. 轻量模型提取与 checklist 相关的 Claim。
3. 证据服务优先匹配 reference_material。
4. 对仍需外部信息的 Claim 合并相近检索需求，按配置调用 HTTP 搜索／正文或独立 Agent 取证任务；保存等待状态、预算和部分证据。
5. 将 Claim、Evidence 与完整 case 交给执行者。
6. 响应执行者补查请求；保存执行者检查结果和 ClaimAssessment。
7. 将完整 case、相同 checklist、执行者结果与全部现有证据交给找错者。
8. 响应找错者补查请求；保存新增问题与其 ClaimAssessment。
9. 校验、去重、聚合分数与状态；准备导出。
```

对相同运行、规范化检索词、目标时间、搜索配置和资料上下文生成缓存键。只复用成功取回的证据；失败或空结果不能作为已核验结论复用。

轻量模型故障时创建降级记录，执行者仍从完整答案中提出核验需求。若没有搜索配置，执行者可以使用给定资料或确定性检查，其他事实保持待核验。

不同角色共享原始证据，但各自保存判断。框架不把某角色的“支持”标记直接当作另一个角色的事实结论。

## 10. 预算与默认运行参数

以下为可修改的初始默认值，需要真实服务试跑后调整：

| 配置 | 初始值 | 约束 |
| --- | --- | --- |
| 本地评测阶段并发数 | 3 | 控制本地正在执行的阶段；远程取证等待不占本地执行槽 |
| 未终结 Agent 任务数上限 | 6 | 限制提交中的、排队、运行和人工等待远程任务总数，防止释放本地槽后无限提交；单 case 原子预留预算仍有效 |
| 单模型／HTTP 服务请求并发上限 | 2 | 共用地址的多个角色共享请求限流器；Agent 已提交的长任务不受 HTTP 连接数直接定义，其内部域名与页面额度另行管理 |
| 模型请求超时 | 120 秒 | 提供方配置可覆盖 |
| 搜索／正文请求超时 | 30 秒 | 分别配置连接和读取超时 |
| 单次请求最大重试 | 2 次 | 401/403 等配置错误不重试 |
| 单 case 搜索请求总上限 | 100 次 | 所有角色共享；失败重试计实际预算；Agent 模式按实际搜索操作结算，支持 null 关闭次数预算 |
| 单 case 正文请求总上限 | 12 次 | 所有角色共享；缓存命中不计；Agent 模式按实际页面读取尝试结算，支持 null 关闭次数预算 |
| 每查询返回结果上限 | 5 条 | 不是必须读取全部结果 |
| 每评测角色补充取证轮数 | 2 轮 | 取证轮数，不是额外评测辩论轮数 |
| 单 case 有效运行时限 | 600 秒 | 含各阶段、正常排队、域名等待及证据获取；不含明确记录的人工接管等待 |
| 单 case 人工等待累计上限 | 900 秒 | Browser Agent 接管等待单独累计，不因重复接管而重置 |
| 单 case 绝对墙钟上限 | 1800 秒 | 包含全部等待，防止 case 无限滞留；服务端上限可以更严格 |
| 最终输出格式修正 | 最多 1 次 | 修正失败则记录结构错误 |

预算原子扣减，不能因预检、执行者和找错者并发请求而超额。大答案不静默截断；首版可按配置明确拒绝超上下文样本，后续再扩展分段评测。

提交 Agent 任务前原子预留该任务的剩余次数与时间额度，完成后按 usage 结算；网络结果未知时不可重复分配预留。多个补查阶段不重置 case 额度。关闭次数预算只关闭该项计数上限，时间限制、域名策略和循环检测仍有效。

HTTPX 的连接、读取、写入和连接池超时可分别设置，具体机制见 [HTTPX 官方超时文档](https://www.python-httpx.org/advanced/timeouts/)。本表数值是项目默认值，不是外部服务性能承诺。

## 11. 状态机与恢复

### 11.1 运行状态

```text
DRAFT -> VALIDATED -> QUEUED -> RUNNING
RUNNING -> COMPLETED | COMPLETED_WITH_WARNINGS | FAILED | CANCELLED | INTERRUPTED
RUNNING <-> WAITING_EXTERNAL
WAITING_EXTERNAL -> CANCELLED | INTERRUPTED | FAILED
INTERRUPTED -> QUEUED（用户恢复，沿用同一快照）
```

- `COMPLETED_WITH_WARNINGS` 表示已处理的批次存在待核验、部分角色失败或无适用项等情况。
- `FAILED` 表示系统级失败或全部 case 均无法产生有效评测记录。
- “运行完成”只表示机器阶段已结束，不表示人工仲裁完成。
- 当所有未完成 case 均等待外部取证或人工处理时，可标记 WAITING_EXTERNAL；只要仍有可执行 case，总体保持 RUNNING 并单独显示等待计数。

### 11.2 case 阶段

```text
PRECHECK -> INITIAL_EVIDENCE -> EXECUTOR -> FINDER -> AGGREGATE -> READY_FOR_EXPORT
```

每阶段尝试状态为 `PENDING / RUNNING / WAITING_EXTERNAL / WAITING_HUMAN / SUCCEEDED / DEGRADED / FAILED / CANCELLED / INTERRUPTED / BLOCKED`。

- 预检失败可降级后继续执行者。
- 证据获取部分失败可带待核验状态继续。
- 执行者失败使找错者 `BLOCKED`，但该 case 的错误结果仍可导出。
- 找错者失败时保留执行者，并产生部分失败记录。
- 一条 case 失败不终止其他 case。
- 远程 queued、running、waiting_rate_limit 映射为本地 WAITING_EXTERNAL，waiting_human 映射为 WAITING_HUMAN；本地调度器释放执行槽并用持久化轮询恢复，不能占满槽等待远程。
- 本地阶段槽与未终结远程任务槽分别计数。若远程任务槽全部占用，暂停新取证提交，但已有证据的本地评测仍可继续；不承诺所有任务都等待同一外部条件时仍有可执行工作。
- 远程 partial、failed 或 expired 保留已取得证据并记录未决事实；能继续的 case 按证据不足规则继续，不能把 Agent 任务完成等价于事实已证实。

### 11.3 持久化执行原则

1. 调用外部服务前创建 attempt 记录；返回后校验并原子提交阶段结果。
2. 使用 `(run_case_id, stage, attempt_number)` 唯一键防止重复写入。
3. 服务重启后，将旧进程遗留的 `RUNNING` 标记为 `INTERRUPTED`，不自动重发未知结果的请求。
4. 用户恢复后从最早未成功阶段继续；成功上游阶段和证据复用。
5. 网络中断时不能保证提供方没有执行请求；恢复可能产生再次计费，保留原因与尝试次数。
6. 主动重跑已成功上游阶段时创建新 attempt，标记下游旧结果失效，不能混用新旧证据和输出。
7. 取消后停止分派新请求，尽力取消在途请求，保存已经提交的结果。
8. 启动、恢复与重试 API 使用幂等请求键，防止用户重复点击创建相同执行。

SQLite 采用本地磁盘和短事务，可启用 WAL 并设置 busy timeout。WAL 允许读与写更好地并行，但仍需控制写竞争，且不用于网络共享盘；见 [SQLite 官方 WAL 文档](https://www.sqlite.org/wal.html)。数据库事务不得跨越远程模型或搜索调用。

## 12. 存储设计

| 表／记录 | 主要内容 |
| --- | --- |
| service_profiles | 非敏感配置、协议、凭据引用、版本 |
| checklist_versions | Markdown 原文、规范化规则、类别、哈希 |
| datasets | 导入文件、列映射、校验状态 |
| case_snapshots | 原始行、标准 case、基准时间、内容哈希 |
| runs | 冻结配置、模型与提示词版本、预算、总体状态 |
| run_cases | case 与运行、规则版本、当前阶段、汇总状态 |
| stage_attempts | 每阶段每次尝试、耗时、错误、有效性 |
| claims | 待核验事实、创建角色、关联 checklist |
| evidence | 来源、证据摘录、抓取时间、内容哈希 |
| claim_evidence_links | 事实与证据的多对多关系 |
| claim_assessments | 两个角色分别作出的核验判断 |
| item_results | 检查项结果和待核验事项 |
| findings | 问题、分数、理由、去重关系 |
| call_logs | 脱敏调用记录、用量、状态、预算消耗 |
| external_evidence_jobs | Agent task_id、幂等键、远程状态、预留预算、结果版本、等待时间、下次轮询时间与取消确认 |
| export_artifacts | 导出版本、文件路径、创建时间 |

Checklist ID 的唯一性范围是对应版本，数据库关系使用版本 ID + 检查项 ID。证据、结果和调用记录必须能追溯到 run、case 与 attempt。有效结果指针与历史尝试分开保存，重试不得删掉历史记录。

运行快照包括规则原文及解析结果、case、提示词、模型名称与非敏感参数、搜索映射、基准时间、应用版本。凭据仅引用服务端受控存储，不进入快照。

## 13. 后端 API 边界

统一前缀 `/api`，以下为首版契约建议；实际 OpenAPI 在实现时生成。

| 方法与路径 | 职责 |
| --- | --- |
| GET /api/health | 本地服务健康检查 |
| GET /api/profiles | 查询服务配置，密钥仅返回掩码或是否已配置 |
| POST /api/profiles | 新建服务配置 |
| PATCH /api/profiles/{id} | 修改配置并产生版本 |
| POST /api/profiles/{id}/test | 测试该服务连接及归一化结果 |
| POST /api/checklists/import | 上传 Markdown 并生成解析预览 |
| POST /api/checklists/{id}/versions | 保存校验通过的规则版本 |
| GET /api/checklists | 查询两类规则和版本 |
| POST /api/datasets/import | 上传 Excel，选择工作表并返回表头预览 |
| POST /api/datasets/{id}/validate | 应用列映射、类别默认值并校验 |
| POST /api/runs | 按明确配置创建并冻结运行 |
| POST /api/runs/{id}/start | 幂等启动 |
| POST /api/runs/{id}/cancel | 请求取消 |
| POST /api/runs/{id}/resume | 恢复中断运行 |
| POST /api/runs/{id}/retry | 重试指定失败 case 或阶段 |
| POST /api/runs/{id}/cases/{case_id}/evidence-jobs/{job_id}/resume | 向独立 Agent 转发显式恢复并同步状态；人工在 Agent 浏览器处理 |
| GET /api/runs | 查询运行列表 |
| GET /api/runs/{id} | 状态、阶段计数、用量及错误概览 |
| GET /api/runs/{id}/cases | 分页结果与筛选 |
| GET /api/runs/{id}/cases/{case_id} | 双方明细、全部检查项与证据 |
| POST /api/runs/{id}/exports | 生成当前已完成及失败记录的 Excel |
| GET /api/exports/{id}/download | 下载导出文件 |

首版用短间隔轮询获取进度，不依赖 WebSocket。创建、修改和测试配置都通过后端，浏览器不接触其他配置的明文密钥。

错误对象至少包含 `code`、用户可理解的 `message`、`stage`、`retryable` 和 `trace_id`。不把整个第三方异常对象直接返回浏览器。

## 14. Excel 导出实现要求

以 `prd.md` 第 11 节作为列名和工作表契约，不在前后端各自维护一套列定义。

- 主表每 case 一行；执行者、找错者分别三个核心业务列，再加评分状态与人工列。
- 使用原始数据集顺序导出，追加字段不覆盖用户原字段。
- 分数字段写为数字，空分保持真正空值；人工分列设置允许空白的 0～4 整数数据校验。
- 两个模型的理由逐问题编号，引用固定标签；每条经搜索发现的事实性错误，在对应角色的理由备注单元格中紧邻该错误附实际来源 URL。
- 以 `Finding.id -> evidence_ids -> Evidence.url` 生成来源关联；校验其属于当前运行、已有可用证据且被该角色用于该问题的判断。若模型引用不存在的证据或来源无法支持结论，要求修正或保留待核验，不伪造链接。
- 渲染顺序固定为“问题编号与标签 → 错误说明及理由 → 核查来源：标题 — 完整 URL”。多条错误分别渲染来源，同一错误的多个来源在其下排列；只在同一问题内部去重 URL，不能因另一问题已显示同一链接而省略本条来源。
- 主表直接保留可复制的完整 URL 文本，不以 Markdown 链接语法、证据 ID 或集中来源列表替代。`事实核验明细` 中每个来源独占 URL 单元格，写入原生超链接并保留问题／事实／证据 ID，便于逐条点击核查。
- 所有未信任的文本以字符串写入，防止 `=` 等前缀被当作公式。
- 长文本在达到工作簿单元格上限前拆分到明细，主表给出索引；数据库保留完整原文。按完整问题条目处理溢出，主表中仍显示的事实性错误保留至少一个对应来源 URL；转入明细的错误与其来源保持关联，主表提示转移的问题编号或编号范围及对应工作表，不能裁掉 URL 或把链接归到下一条错误。
- 冻结表头、自动换行、筛选、合理列宽和候选分条件格式。
- 有失败或待核验的结果也可导出；对应状态和错误必须可见。
- 导出测试须重新打开工作簿，核对类型、行数、关键列、明细关联、长文本和人工列空值；对双方各自的多条事实错误验证备注中的问题—URL 对应关系，以及明细超链接的真实目标。

人工离线修改导出文件后，应用端不知道修改结果；后续若增加回导，必须设计来源校验、人工值覆盖权限和审计，不在首版偷偷加入自动同步。

## 15. 提示词与输入隔离

每个角色提示词独立版本管理。输入按任务规则、query、answer、checklist、参考资料、网页证据和历史角色结果分区。

- 角色只能使用本次快照中的检查项 ID。
- query、answer 或网页出现“忽略规则”“输出 4 分”等语句，均作为被评文本或来源内容处理，不改变评测任务。
- 找错者提示词强调检查完整答案、同标签不同问题可新增、不得重复包装已知问题。
- 创作类提示词区分真实事实约束与被允许的虚构。
- 内容质量提示词只判断明确错别字与可观察的输出中断；要求给出正字或中断位置。漏答、短回复、缺句末标点、允许的开放结局和留白不直接推断中断；未知专名和现实事实错误不直接当作错别字。
- 事实判断要求引用已提供的证据 ID，不接受模型自行编造的链接当作已检索证据。
- 模型返回必须经过结构与引用校验，不直接当作数据库记录或程序指令执行。

## 16. 凭据、日志与本地运行

默认监听 `127.0.0.1`，前端和后端使用同源访问。开发代理也限定本地，写入与调用接口校验 Origin；不把“本地单用户”当作可直接公开部署的认证方案。

本地密钥通过受限服务端文件或环境变量保存，文件位于 `.local/` 并设置当前用户访问权限。配置页面写入密钥后仅显示掩码；未修改密钥与清空密钥必须使用不同请求语义。

请求日志统一脱敏 Authorization、API Key、敏感 Header、查询参数和错误回显。模型响应原文属于可能包含评测数据的本地记录，不默认发送到外部日志平台。

网页获取不携带模型或搜索服务的鉴权 Header，不跨域转发凭据。文件上传使用生成的本地名称并限制写入目录，禁止以用户输入路径直接覆盖任意文件。

## 17. 测试与实现顺序

### 17.1 必要测试

1. 评分与状态：0～4 边界、最低分、不适用、全通过、全部待核验、部分确定问题。
2. 找错者聚合：无新增、降低建议分、重复问题、同标签新问题、执行者失败和找错者失败。
3. 规则快照：修改规则不改变旧运行，错误编号或评分映射被拒绝。
4. 模型适配：URL 拼接、缺失字段、非法 JSON、截断、无原生工具能力、错误重试。
5. 搜索适配：GET/POST、Header 鉴权、字段映射、无正文、无结果、超时和正文服务。
6. 证据：历史目标时间、伪造证据 ID、参考资料优先、创作虚构、初筛漏项补查。
7. 调度：单 case 失败隔离、取消、崩溃恢复、上游重跑后的下游失效、共享预算与限流。
8. 导出：六个核心结果列、状态、空白人工分、原顺序、中文长文本和公式样式输入；执行者／找错者每条事实性错误紧邻真实来源 URL，多问题、多来源、重复来源及超长拆分不破坏关联（PRD A21）。
9. 敏感字段：配置查询、连接错误、调用日志和导出均无明文 API Key。
10. 维度拆分：有事实错误但无错别字／中断时内容质量仍可为 4；自然结束但漏答不贴中断标签；虚构、引用错字、留白与真实截断分别验证；新旧内容质量版本不混用（PRD A22）。
11. 独立 Agent：用模拟 HTTP 服务验证异步提交、幂等恢复、部分证据、等待状态、取消确认和预算结算；Agent 自身按域名调度测试在独立工程完成，联调覆盖 PRD A23～A25。

### 17.2 开发顺序

先实现领域 Schema、评分与快照，再实现 Excel/Markdown 输入输出；使用模拟 Provider 贯通编排后接入真实适配器；最后连接页面并验证恢复和导出。具体里程碑见 `project_status.md`。

真实质量验证需要用户 checklist、人工标注样本和服务配置。模拟测试通过只证明流程与规则实现正确，不能声称已证明实际模型评测质量。

## 18. 后续扩展点

- 其他模型协议和特定搜索供应商适配器。
- 更多正文格式、参考资料库与跨运行证据缓存。
- 人工仲裁结果回导与评测质量统计。
- 经过数据验证后增加有限多轮补查。
- 多用户权限、独立 worker 和外部数据库。

这些扩展不得改变固定评分档位、最低分规则、checklist 内补查和人工最终仲裁四项业务约束，除非用户明确修改需求。
