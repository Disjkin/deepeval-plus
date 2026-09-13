# DeepEval-Plus · 双模型迭代评测框架

> 基于双模型对抗协作（执行者初评 + 找错者补查）的 LLM 输出评测系统，支持 Markdown checklist 规则化评分、按需联网取证与 Excel 批量进出。

[![Python](https://img.shields.io/badge/Python-3.11+-blue.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg)](https://fastapi.tiangolo.com/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](#license)

## 项目简介

DeepEval-Plus 是一个本机运行、单用户的中文 Web 评测应用。它读取 Excel 评测集中的 case（用户 query + 被评模型 answer），由两个角色按 Markdown checklist 逐项判断和打分：

- **执行者（Executor）**：按 checklist 逐项判断并打分，输出分数、问题标签和详细理由；
- **找错者（Finder）**：补查同一 checklist 内执行者遗漏的问题，不扩展评测标准。

双方结果分别保留并导出到 Excel，最终分数由**人工仲裁**决定——模型不填写、不覆盖人工分。

在事实核验环节，一个**轻量模型**先从 answer 中提取待核验事实，再按需通过**豆包 Web Search**（或独立 Browser Agent 服务）获取外部证据，每条经搜索发现的事实性错误均附上实际来源链接，便于人工逐条核查。

### 核心特性

- 📋 **规则外置**：17 维度判定细则以独立 Markdown 文件维护，修改规则无需改业务代码，运行时冻结快照保证一致性
- ⚖️ **五档整数评分**：仅允许 0/1/2/3/4；case 分数取最低分，不平均、不累计扣分；0/1 为 badcase，2/3/4 为可用
- 🔍 **按需联网取证**：轻量模型初筛待核验事实 → 豆包 Web Search / Browser Agent 获取证据 → 证据映射与来源链接回填
- 🤝 **双模型独立结果**：执行者原始分数不被找错者覆盖；找错者输出「补查后建议分」供人工参考
- 🔐 **服务端密钥管理**：API Key 仅保存于本地 `.env`，界面只显示掩码；`.env` 已加入 Git 忽略
- 📊 **Excel 批量进出**：导入（含中文列名别名映射）→ 校验 → 运行 → 导出（含人工仲裁列与来源链接）
- 🧪 **模拟 Provider**：内置 demo / demo_pending / demo_finder_failure 三种模拟通道，无需真实模型即可验证全流程

## 评测流程

```mermaid
flowchart TD
    A[导入 Excel 评测集与 Markdown checklist] --> B[校验并冻结本次运行配置]
    B --> C[轻量模型提取待核验事实]
    C --> D{需要外部证据?}
    D -->|是| E[豆包 Web Search / Browser Agent 取证]
    D -->|否| F[执行者逐项评测]
    E --> F
    F --> G[找错者补查遗漏问题]
    G --> H[程序计算最低分与建议分]
    H --> I[导出双方结果与证据到 Excel]
    I --> J[人工在 Excel 仲裁最终分]
```

## 目录结构

```text
.
├── backend/                 # FastAPI 后端
│   ├── app/
│   │   ├── domain/          # 领域模型与确定性评分逻辑
│   │   ├── providers/        # 模型协议适配（Chat Completions、搜索、Browser Agent 客户端）
│   │   ├── services/        # 评测编排、checklist、证据、导入导出
│   │   ├── storage/         # SQLite 持久化
│   │   └── main.py          # 应用入口
│   └── tests/               # pytest 测试
├── prd.md                   # 产品需求文档（v1.3）
├── architecture.md          # 架构设计文档（v1.3）
├── project_status.md        # 项目状态与里程碑
├── 判定细则.md               # 17 维度评分判定细则（v2.0）
├── smoke_test.py            # 端到端冒烟测试脚本
└── pyproject.toml
```

## 快速开始

### 环境要求

- Python ≥ 3.11

### 安装依赖

```bash
pip install -e .
# 开发/测试额外依赖
pip install -e ".[dev]"
```

### 启动服务

```bash
python -m uvicorn app.main:app --app-dir backend --reload
```

浏览器打开 <http://127.0.0.1:8000/>。

### 使用步骤

1. **配置模型档案**：在「接口配置」中保存轻量预检、执行者或找错者的 Chat Completions 模型档案（Base URL、模型名、API Key）。密钥只写入服务端 `.env`，列表仅显示掩码；首次运行会把旧版 `.local/secrets.json` 迁移到 `.env`；
2. **导入 checklist**：分别导入知识问答、文化创作两类任务的 Markdown checklist；
3. **导入评测集**：上传 `.xlsx`，必需列为 `category`、`query`、`answer`（支持对应中文列名）；
4. **创建运行**：选择 Chat Completions 协议、执行者/找错者模型档案，取证方式选「豆包 Web Search」；
5. **查看与导出**：刷新运行状态，结果 Excel 生成于 `.local/exports/`，人工仲裁分数列保持空白。

### 模拟 Provider（无需真实模型）

| Provider | 行为 |
| --- | --- |
| `demo` | 正常运行 |
| `demo_pending` | 模拟事实证据不可用，产生待核验状态 |
| `demo_finder_failure` | 模拟找错者失败，保留执行者结果 |

## 评分体系

采用 17 个问题维度（保留原 16 维度并新增「事实性问题」，v2.0 判定细则）：

- 仅输出整数 **0 / 1 / 2 / 3 / 4**，不使用归一化区间或百分制；
- **最低分聚合**：case 分数 = 所适用检查项的最低分，任一 0/1 分问题即落入 badcase 档位，不存在高分抵消；
- **N/A** 不计分；**待核验** 表示证据不足，不等同于通过或错误，已知部分显示暂定分；
- 找错者建议分 = min(执行者已知分数, 有效新增问题最低分)，是候选结果而非最终分；
- 完整规则见 [`判定细则.md`](判定细则.md)。

## 运行测试

```bash
pytest -q
```

如果本机 pytest 注册了未安装的第三方插件，可使用隔离命令：

```bash
python -c "import os,pytest; os.environ['PYTEST_DISABLE_PLUGIN_AUTOLOAD']='1'; raise SystemExit(pytest.main(['-q']))"
```

## 文档

| 文档 | 说明 |
| --- | --- |
| [`prd.md`](prd.md) | 产品需求：角色职责、输入输出、异常与验收标准 |
| [`architecture.md`](architecture.md) | 架构设计：模块、数据结构、协议适配、调度与存储 |
| [`判定细则.md`](判定细则.md) | 17 维度评分判定细则（v2.0） |
| [`project_status.md`](project_status.md) | 当前状态、业务决策与开发里程碑 |

## 当前边界

- 真实模型与正式两类 checklist 仍需用户自行配置与样本验证；
- Browser Agent 保留为可选备用取证通道，模拟 Provider 与模拟 Browser Agent 结果仅用于流程验证，不代表真实评测质量；
- 首版为本机单用户应用，默认仅监听本机地址，不含多租户与多人权限。

## License

本项目采用 [MIT License](LICENSE) 开源。
