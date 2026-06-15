# TestGenAI 项目规格说明书

## 文档信息

| 项目     | 内容                                |
| -------- | ----------------------------------- |
| 项目名称 | TestGenAI · AI 智能测试用例生成平台 |
| 文档版本 | v1.1                                |
| 文档状态 | 正式稿                              |
| 编写日期 | 2026-06-05                          |
| 更新日期 | 2026-06-05                          |
| 维护人   | —                                   |

> **v1.1 变更摘要**：引入 Milvus 向量库 + 知识库管理 + 智能对话（RAG）交互形态 + MD 文档导出。原有表单式生成器降级为"快捷生成"，智能对话页成为主入口。

---

## 目录

1. [项目概述](#1-项目概述)
2. [技术选型](#2-技术选型)
3. [系统架构](#3-系统架构)
4. [前端模块 (frontend)](#4-前端模块-frontend)
5. [后端模块 (backend)](#5-后端模块-backend)
6. [项目目录结构](#6-项目目录结构)
7. [数据模型与接口契约](#7-数据模型与接口契约)
8. [环境与配置](#8-环境与配置)
9. [非功能性需求](#9-非功能性需求)
10. [开发、测试与部署](#10-开发测试与部署)
11. [附录](#11-附录)

> **v1.1 新增/调整章节**：
> - §3 架构图增加 Milvus / Embedding Service
> - §4.2.2 用例生成页 → 智能对话页（对话式）
> - §4.2.4 知识库管理页（新增）
> - §5.2.5–§5.2.11 知识库 / 对话 / MD 导出接口（新增）
> - §5.3 数据模型新增 `knowledge_documents` / `chat_sessions` / `chat_messages`
> - §7.2 接口清单扩展为完整表格
> - §8.3 环境变量新增 `MILVUS_*` / `EMBEDDING_*`

---

## 1. 项目概述

### 1.1 项目简介

**TestGenAI** 是一个前后端分离的 Web 应用，以 **RAG（检索增强生成）+ 对话式交互** 为核心，将自然语言需求描述、团队既有知识库（PRD / 接口文档 / 历史用例）以及测试工程师的多轮反馈，融合后由大语言模型（LLM）自动转换为结构化、可导出的测试用例。v1.1 在 v1.0 的基础上引入 **Milvus 向量库** 与 **智能对话页**，将"单次表单生成"演进为"知识驱动的多轮对话"。

### 1.2 项目目标

| 目标       | 说明                                                       |
| ---------- | ---------------------------------------------------------- |
| 降本增效   | 将测试用例编写从"小时级"压缩到"秒级"                       |
| 输出标准化 | 统一测试用例的字段、粒度、格式                             |
| 可追溯     | 所有生成记录持久化，支持历史回溯、再编辑、导出             |
| 可扩展     | 模块化设计，便于接入更多 LLM、更多导出格式、更多业务字段   |
| **知识沉淀** | **支持上传 PRD / 接口文档 / 历史用例到向量库，作为 RAG 检索源** |
| **多轮交互** | **通过对话页支持需求澄清、补充边界条件、迭代修订用例**     |
| **可交付**   | **一键导出结构化 Markdown 测试方案文档**                   |

### 1.3 范围

**V1.1 版本包含**：

- Web 前端（Vue 3 + Vite）
- 后端 API（Python + FastAPI）
- LLM 集成（OpenAI 兼容协议，含 Chat Completions 与 Embeddings）
- **知识库管理**：前端上传 → 后端解析（PDF / DOCX / TXT / MD）→ 分块 → Embedding → Milvus 落库
- **RAG 检索**：对话时先在 Milvus 中按相似度检索 Top-K 片段，再拼装 Prompt 调 LLM
- **智能对话页**：消息气泡、多轮上下文、会话列表、引用高亮
- **MD 文档导出**：将对话结果（含测试用例 + 引用片段）渲染为标准 Markdown 文档
- 本地化历史记录（SQLite：会话、消息、知识库元数据）
- 导出 Excel / JSON / Markdown

**V1.1 版本不包含**（明确边界，避免范围蔓延）：

- 用户登录 / 权限系统
- 多租户、协作编辑、评论
- 移动端适配
- CI/CD、Docker 镜像（仅给出指引）
- 跨知识库联合检索 / 权限隔离
- 用户自定义 Embedding / LLM 切换（仅支持环境变量配置）

---

## 2. 技术选型

### 2.1 前端技术栈

| 类型        | 选型                  | 说明                        |
| ----------- | --------------------- | --------------------------- |
| 框架        | **Vue 3**（Composition API） | 主流通用，生态完善 |
| 构建工具    | **Vite 5+**          | 启动快、HMR 流畅、原生 ESM  |
| 路由        | Vue Router 4          | 官方方案                    |
| 状态管理    | Pinia                 | Vue 3 官方推荐              |
| UI 组件库   | Element Plus          | 表格、表单组件齐全          |
| HTTP 客户端 | Axios                 | 拦截器统一处理              |
| 客户端导出  | xlsx + file-saver     | 浏览器侧生成 Excel          |
| 代码规范    | ESLint + Prettier     | —                           |

### 2.2 后端技术栈

| 类型            | 选型                    | 说明                          |
| --------------- | ----------------------- | ----------------------------- |
| 语言            | **Python 3.10+**       | LLM 生态丰富                  |
| Web 框架        | **FastAPI**            | 类型提示、自动 OpenAPI、高性能 |
| 数据校验        | Pydantic v2             | 与 FastAPI 深度集成           |
| HTTP 客户端     | httpx                   | 同步 / 异步统一               |
| LLM 客户端      | openai-python（兼容协议）| 同时支持 OpenAI / Azure / 自部署 |
| **Embedding**   | **openai-python（兼容协议）** | **text-embedding-3-small / bge-m3（HTTP 协议）** |
| **向量库**      | **Milvus 2.4+（独立服务）** | **通过 pymilvus 客户端连接** |
| ORM             | SQLAlchemy 2.x          | 成熟稳定                      |
| 数据库          | **SQLite**              | 轻量、零运维                  |
| 服务端导出      | openpyxl                | 生成 .xlsx                    |
| **文件解析**    | **pypdf + python-docx + markdown-it** | **支持 PDF / DOCX / TXT / MD** |
| **文本分块**    | **langchain-text-splitters** | **RecursiveCharacterTextSplitter** |
| 配置            | pydantic-settings       | 环境变量管理                  |
| 测试            | pytest + httpx          | —                             |

> **备选说明**：Node.js（Express / NestJS）可作为替代后端，但 V1.1 默认采用 Python + FastAPI，以利快速集成 LLM SDK 与生态。

### 2.3 AI 模型选型

| 维度             | 推荐                                                          |
| ---------------- | ------------------------------------------------------------- |
| 默认对话模型     | `gpt-4o-mini`（低成本） / `gpt-4o`（高质量）                  |
| 备选             | Claude 3.5、Qwen、DeepSeek、Ollama 自部署                     |
| 协议             | 兼容 OpenAI Chat Completions                                  |
| 默认 Embedding   | `text-embedding-3-small`（1536 维，低成本）                   |
| 备选 Embedding   | `text-embedding-3-large`（3072 维）/ `bge-m3`（HTTP）          |
| 关键参数         | `temperature=0.3`（保证稳定）、`response_format=json_object`  |
| 检索 Top-K       | 5（可配置）                                                   |
| 相似度阈值       | 0.6（低于阈值不入 Prompt，避免噪声）                          |

> **安全约束**：API Key 仅存于后端 `.env`，前端**严禁接触任何凭据**。

---

## 3. 系统架构

### 3.1 总体架构图（v1.1）

```
┌──────────────┐    HTTP/REST    ┌────────────────────────────────┐    HTTPS    ┌──────────────┐
│   浏览器      │ ──────────────▶ │         FastAPI Backend        │ ──────────▶ │   LLM API    │
│   (Vue 3)    │ ◀────────────── │  (Router / Service / RAG 引擎) │ ◀────────── │ (OpenAI 等)  │
└──────────────┘    JSON         └─┬────────────┬─────────────┬───┘    JSON     └──────────────┘
                                   │            │             │
                       ┌───────────▼──────┐  ┌──▼────────┐  ┌─▼──────────────────┐
                       │     SQLite       │  │  Milvus   │  │ Embedding Service  │
                       │ (历史/会话/知识)  │  │  (向量库)  │  │ (text-embedding-3) │
                       └──────────────────┘  └───────────┘  └────────────────────┘
```

**组件职责**：

| 组件                | 职责                                                                 |
| ------------------- | -------------------------------------------------------------------- |
| 浏览器（Vue 3）     | 对话 UI / 知识库管理 UI / 文档上传 / 表格 / MD 预览                  |
| FastAPI Backend     | 路由、会话管理、RAG 编排、LLM 调用、文档解析、文件导出              |
| SQLite              | 持久化：历史用例、会话、消息、知识库元数据                          |
| **Milvus**          | 存储知识库文档分块的向量，支撑相似度检索（Cosine）                   |
| **Embedding Service** | 调用 OpenAI 兼容 Embedding 接口，文档入库与查询时均需调用          |

### 3.2 数据流

#### 3.2.1 知识库入库流（异步）

```
浏览器上传文件
   │
   ▼
POST /api/knowledge/upload
   │
   ▼
后端：保存到本地临时目录
   │
   ▼
返回 { doc_id, status: "processing" }   ◀── 前端轮询状态
   │
   ▼ [后台任务]
1) 解析文件 → 纯文本
2) RecursiveCharacterTextSplitter 分块（chunk=500, overlap=50）
3) 逐块调用 Embedding API → 向量
4) 写入 Milvus（collection: knowledge_chunks）
5) 更新 SQLite 中文档状态为 ready
```

#### 3.2.2 智能对话流（RAG 主路径）

```
用户在对话页输入消息 m_t
   │
   ▼
POST /api/chat  { session_id, message, use_kb: true }
   │
   ▼
1) 加载历史消息 context = [m_1 ... m_{t-1}]   (来自 SQLite)
2) 若 use_kb=true：
     a) m_t → Embedding API → q_vec
     b) Milvus search(top_k=5, threshold=0.6) → chunks[]
3) 拼装 Prompt：
     system: 资深 QA + 输出 JSON Schema
     context: chunks[] 摘要
     history: context
     user: m_t
4) 调用 LLM Chat Completions（stream=false）
5) 解析 JSON：
     - 文本回复（自然语言）
     - 可选 test_cases[] （若本轮输出用例）
     - 引用 citations[] （命中的知识库 chunk_id + 摘要）
6) 持久化：SQLite 写入 user/assistant 两条 message
7) 返回 { user_msg, assistant_msg, citations }
```

#### 3.2.3 MD 文档导出流

```
用户在对话页点击「导出 MD」
   │
   ▼
POST /api/export/md  { session_id, include_citations: true }
   │
   ▼
1) 读取该会话全部消息（SQLite）
2) 收集本会话所有 test_cases（去重）
3) 渲染为 Markdown 模板（见 §5.2.10）
4) 返回 application/markdown 文件流
```

#### 3.2.4 兼容性说明

- 原 `POST /api/generate`（单次表单）**保留并降级为"快捷生成"**，内部复用 RAG + 对话后端逻辑（无会话上下文）。
- 原 `GET /api/history` **保留**，与新的"对话历史"通过同一张表 `chat_sessions` 兼容（旧 `history` 表保留读接口，新数据写入 `chat_sessions`）。

---

## 4. 前端模块 (frontend)

### 4.1 运行方式

- **开发**：`npm run dev`（默认 `http://localhost:5173`）
- **构建**：`npm run build`，产物在 `frontend/dist/`
- **预览**：`npm run preview`
- **无登录**：直接访问即用

### 4.2 核心页面

#### 4.2.1 首页（Home）

- 展示系统名称、简介、Slogan
- 主入口：「立即生成」「查看历史」
- 可选：展示最近 3 条历史缩略

#### 4.2.2 智能对话页（ChatDialog）— v1.1 主入口

**布局**（三栏 / 自适应）：

```
┌──────────────────────────────────────────────────────────────────────┐
│  顶部：会话标题（可改名）              [新建会话] [知识库] [导出 MD] │
├──────────────┬─────────────────────────────────────────┬───────────────┤
│  左侧栏       │  中间：对话区                            │  右侧栏       │
│  会话列表     │  ┌────────────────────────────────────┐  │  本会话用例   │
│              │  │ [用户] 帮我设计登录的测试用例       │  │  汇总         │
│  · 会话A     │  │ [助手] 好的，我已检索到 PRD 中...   │  │              │
│  · 会话B ★   │  │   ┌─ 引用片段（可展开）           │  │  模块: 登录   │
│  · 会话C     │  │   ├─ chunk#12: ...                │  │  #1 正常登录  │
│              │  │   └─ chunk#27: ...                │  │  #2 验证码错  │
│              │  │   ┌─ 测试用例表（可展开）         │  │  ...          │
│              │  │   │ 序号 / 模块 / 标题 / 步骤...  │  │              │
│              │  │   └─ ...                          │  │              │
│              │  └────────────────────────────────────┘  │              │
│              │  [输入框：多行 textarea，支持 Enter 发送]  │              │
│              │  [选项：☐ 引用知识库] [粒度▾] [发送 ↩]   │              │
└──────────────┴─────────────────────────────────────────┴───────────────┘
```

**输入区**：

- 多行文本框（textarea），Enter 发送，Shift+Enter 换行
- 字数提示：建议 10–2000 字
- 可选项：
  - **☐ 引用知识库**（默认勾选）：开启后本次提问会先检索 Milvus
  - **粒度**（冒烟 / 功能 / 边界 / 全量）

**消息气泡**（assistant 消息可包含三种内容块，按顺序渲染）：

| 块类型     | 渲染形式                                                    |
| ---------- | ----------------------------------------------------------- |
| 自然语言   | Markdown 渲染（标题/列表/代码块/链接）                      |
| 测试用例表 | 折叠面板 + 表格（与 v1.0 输出表格字段一致）                 |
| 引用片段   | 可折叠列表，每条标注 chunk_id、来源文档、相似度，点击展开原文 |

**功能按钮**：

| 按钮         | 行为                                                         |
| ------------ | ------------------------------------------------------------ |
| 新建会话     | 创建空会话，跳转 `/chat/:new`                                |
| 发送         | 调用 `POST /api/chat`（流式可选，v1.1 先实现非流式）         |
| 停止生成     | 取消当前请求（前端 AbortController）                         |
| 重新生成     | 重新发送上一条用户消息                                       |
| 复制本轮     | 复制 assistant 文本回复到剪贴板                              |
| **导出 MD**  | 调用 `POST /api/export/md` 触发文件下载                       |
| 导出 Excel   | 导出本会话所有用例为 `.xlsx`                                 |
| 删除会话     | 二次确认后调用 `DELETE /api/chat/sessions/{id}`              |

**快捷指令**（输入框 `/` 触发）：

| 指令       | 行为                                     |
| ---------- | ---------------------------------------- |
| `/smoke`   | 自动追加"仅生成冒烟用例"                 |
| `/boundary`| 自动追加"重点关注边界条件"               |
| `/md`      | 触发现场导出 MD 文档                     |
| `/clear`   | 清空当前会话上下文（不删库）             |

**交互细节**：

- 流式输出：v1.1 实现"打字机"流式（`text/event-stream`），用户中途可点击"停止"。
- 中断恢复：刷新页面后会话从 SQLite 恢复，未完成流式输出标记为 `truncated`。
- 多 Tab：同一会话可在多个 Tab 打开，最后写入的覆盖（v1.1 不实现协同锁）。

#### 4.2.3 历史记录页（History）

- 分页表格：ID / 需求摘要（截断 30 字）/ 用例数量 / 生成时间 / 操作
- 操作：查看详情、重新载入到生成页、删除、导出

> v1.1 起，"历史记录" 与 "对话历史" 共用 `chat_sessions` 表，URL `/history` 保留为"按时间倒序的全部会话"。

#### 4.2.4 知识库管理页（KnowledgeBase）— v1.1 新增

**入口**：顶部导航"知识库"，或首页 CTA「上传文档到知识库」。

**布局**：

```
┌──────────────────────────────────────────────────────────────────┐
│  知识库管理                                      [+ 上传文档]     │
├──────────────────────────────────────────────────────────────────┤
│  筛选：状态▾  类型▾  关键字搜索                                  │
├──────────────────────────────────────────────────────────────────┤
│  文档列表（Element Plus Table）                                   │
│  ┌──┬────────┬──────┬───────┬──────┬────────┬─────────┬───────┐  │
│  │☐ │ 文档名 │ 类型 │ 大小  │ 分块 │ 状态   │ 上传时间 │ 操作 │  │
│  ├──┼────────┼──────┼───────┼──────┼────────┼─────────┼───────┤  │
│  │☐ │ PRD.md │ md   │ 32 KB │ 42   │ ✓ ready│ 06-05   │ 详情  │  │
│  │  │        │      │       │      │        │          │ 删除  │  │
│  │☐ │ 接口文档│ docx │ 218KB │ 156  │ ⟳ 处理中│ 06-05   │ 详情  │  │
│  │☐ │ ✗ 解析失败│ pdf │ 1.2MB│  —   │ 失败   │ 06-04   │ 重试  │  │
│  └──┴────────┴──────┴───────┴──────┴────────┴─────────┴───────┘  │
│                                                                  │
│  批量操作：[删除选中]                                            │
└──────────────────────────────────────────────────────────────────┘
```

**功能列表**：

| 功能     | 行为                                                                 |
| -------- | -------------------------------------------------------------------- |
| 上传文档 | 拖拽 / 点击选择，支持 `.pdf` / `.docx` / `.txt` / `.md`，单文件 ≤ 20MB |
| 状态轮询 | 上传后每 2s 轮询 `GET /api/knowledge/{id}`，处理中显示进度环         |
| 查看详情 | 抽屉展示：元数据、原始文本前 500 字、分块列表（可单块预览）          |
| 检索测试 | 选中文档后在右侧"试检索"输入查询词，调用 `/api/knowledge/search` 验证 |
| 重新处理 | 失败状态可点击"重试"，触发重新分块 + Embedding                       |
| 删除文档 | 二次确认；同步删除 SQLite 记录 + Milvus 中相关 chunk                |

**空状态**：首次进入显示引导插画 + 「上传你的第一份 PRD」按钮。

**权限**：v1.1 不做权限，所有上传的知识库对所有会话可见（全局单租户）。

### 4.3 与后端交互

**统一封装**：`src/api/` 目录集中管理所有请求。

**开发代理**（`vite.config.js`）：

```js
server: {
  proxy: {
    '/api': {
      target: 'http://localhost:8000',
      changeOrigin: true
    }
  }
}
```

> 生产环境通过 Nginx 反向代理 `/api/*` 到后端，避免 CORS 复杂度。

### 4.4 部署说明

详见 `frontend/README.md`，核心命令：

```bash
npm install
npm run dev     # 开发
npm run build   # 生产构建
```

---

## 5. 后端模块 (backend)

### 5.1 运行方式

- **开发**：`uvicorn app.main:app --reload --port 8000`
- **生产**：`uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4`
- **API 文档**：自动生成于 `http://localhost:8000/docs`（Swagger UI）

### 5.2 核心接口

#### 5.2.1 `POST /api/generate`

**请求**：

```json
{
  "requirement": "用户登录功能：输入手机号 + 验证码登录",
  "granularity": "full",
  "temperature": 0.3
}
```

**响应**：

```json
{
  "id": "gen_20260605_abc123",
  "requirement": "用户登录功能：输入手机号 + 验证码登录",
  "cases": [
    {
      "id": 1,
      "module": "登录",
      "title": "正常登录",
      "precondition": "用户已注册且未登录",
      "steps": ["1. 输入手机号", "2. 输入正确验证码", "3. 点击登录"],
      "expected": "登录成功，跳转首页",
      "priority": "P0",
      "type": "功能"
    }
  ],
  "created_at": "2026-06-05T10:30:00Z"
}
```

#### 5.2.2 `GET /api/history`

**Query 参数**：

| 参数       | 类型   | 默认 | 说明                       |
| ---------- | ------ | ---- | -------------------------- |
| page       | int    | 1    | 页码                       |
| page_size  | int    | 20   | 每页条数（最大 100）       |
| keyword    | string | —    | 模糊匹配需求文本           |

**响应**：

```json
{
  "total": 42,
  "page": 1,
  "page_size": 20,
  "items": [
    {
      "id": "gen_xxx",
      "requirement": "用户登录功能...",
      "case_count": 12,
      "created_at": "2026-06-05T10:30:00Z"
    }
  ]
}
```

#### 5.2.3 `POST /api/export`

**请求**：

```json
{
  "history_id": "gen_20260605_abc123",
  "format": "excel"
}
```

**响应**：二进制文件流

```
Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet
Content-Disposition: attachment; filename="testcases_20260605.xlsx"
```

#### 5.2.4 错误码规范

| 状态码 | 含义         | 场景                              |
| ------ | ------------ | --------------------------------- |
| 200    | 成功         | 正常返回                          |
| 400    | 请求参数错误 | 需求文本为空、超过长度限制        |
| 404    | 资源不存在   | `history_id` 不存在               |
| 413    | 请求体过大   | 上传文件超过 20MB                 |
| 415    | 不支持的类型 | 知识库文件类型不在白名单          |
| 422    | 参数验证失败 | FastAPI 自动校验失败              |
| 500    | 服务端错误   | LLM 解析失败、数据库异常          |
| 503    | 上游不可用   | LLM API / Milvus / Embedding 超时 |

**统一错误格式**：

```json
{
  "code": "GEN_LLM_TIMEOUT",
  "message": "AI 服务响应超时，请稍后重试",
  "request_id": "req_8f3b2c1a"
}
```

**v1.1 新增错误码**：

| code                  | HTTP | 含义                                       |
| --------------------- | ---- | ------------------------------------------ |
| `KB_FILE_TYPE`        | 415  | 文件类型不支持                             |
| `KB_FILE_TOO_LARGE`   | 413  | 文件超过 20MB                              |
| `KB_PARSE_FAILED`     | 500  | 文件解析失败（损坏 / 加密）                |
| `KB_EMBEDDING_FAILED` | 500  | Embedding API 调用失败                     |
| `KB_MILVUS_UNAVAILABLE` | 503 | Milvus 不可用                              |
| `CHAT_SESSION_NOT_FOUND` | 404 | 会话不存在                               |
| `MILVUS_NOT_CONFIGURED`  | 503 | 环境变量未配置 Milvus                       |

#### 5.2.5 知识库接口（v1.1 新增）

##### `POST /api/knowledge/upload`

**说明**：上传文档，触发后台分块 + Embedding + 落 Milvus。

**请求**：`multipart/form-data`，字段 `file`。

**约束**：

- 类型白名单：`application/pdf`、`application/vnd.openxmlformats-officedocument.wordprocessingml.document`、`text/plain`、`text/markdown`
- 大小：≤ 20MB
- 文件名：≤ 200 字符，去重同目录下同名

**响应**：

```json
{
  "doc_id": "kb_20260605_abc123",
  "filename": "登录模块PRD.md",
  "file_type": "md",
  "file_size": 32768,
  "status": "processing",
  "created_at": "2026-06-05T10:30:00Z"
}
```

##### `GET /api/knowledge/list`

**Query**：`page=1&page_size=20&status=ready&keyword=登录`

**响应**：

```json
{
  "total": 12,
  "items": [
    {
      "doc_id": "kb_xxx",
      "filename": "登录模块PRD.md",
      "file_type": "md",
      "file_size": 32768,
      "chunk_count": 42,
      "status": "ready",
      "error_message": null,
      "created_at": "2026-06-05T10:30:00Z"
    }
  ]
}
```

##### `GET /api/knowledge/{doc_id}`

**响应**：含原始文本前 500 字 + 分块摘要列表。

##### `DELETE /api/knowledge/{doc_id}`

**行为**：删除 SQLite 记录 + Milvus 中 `doc_id` 对应的所有 chunk（`expr=doc_id == "kb_xxx"`）。

##### `POST /api/knowledge/search`（试检索）

**请求**：

```json
{ "query": "手机号校验规则", "top_k": 5 }
```

**响应**：

```json
{
  "matches": [
    { "chunk_id": 1024, "doc_id": "kb_xxx", "filename": "PRD.md", "score": 0.83, "text": "..." }
  ]
}
```

#### 5.2.6 智能对话接口（v1.1 新增）

##### `POST /api/chat`

**请求**：

```json
{
  "session_id": "chat_20260605_001",   // 留空则创建新会话
  "message": "帮我设计登录的测试用例，重点关注验证码错误场景",
  "use_kb": true,
  "granularity": "full"
}
```

**响应**：

```json
{
  "session_id": "chat_20260605_001",
  "user_message": {
    "id": "msg_u_001",
    "role": "user",
    "content": "...",
    "created_at": "2026-06-05T10:30:00Z"
  },
  "assistant_message": {
    "id": "msg_a_001",
    "role": "assistant",
    "content": "我已检索到 PRD 中关于登录的 3 段描述，下面是建议的测试用例...",
    "test_cases": [
      { "id": 1, "module": "登录", "title": "...", "steps": ["..."], "expected": "...", "priority": "P0", "type": "功能" }
    ],
    "citations": [
      { "chunk_id": 1024, "doc_id": "kb_xxx", "filename": "PRD.md", "score": 0.83, "snippet": "登录需校验手机号格式..." }
    ],
    "created_at": "2026-06-05T10:30:08Z"
  }
}
```

**流式变体**：`POST /api/chat/stream` 返回 `text/event-stream`，事件类型：`start / delta / cases_delta / citations_delta / done / error`。

##### `GET /api/chat/sessions`

**Query**：`page=1&page_size=20&keyword=`

**响应**：分页会话列表（含首条消息预览、用例数量、最近活跃时间）。

##### `GET /api/chat/sessions/{session_id}`

**响应**：会话元信息 + 全部消息列表（含每条消息的 `test_cases` 与 `citations`）。

##### `DELETE /api/chat/sessions/{session_id}`

**行为**：删除会话及全部消息（不删除知识库内容）。

##### `PATCH /api/chat/sessions/{session_id}`

**请求**：`{ "title": "登录模块用例设计" }`

**用途**：重命名会话。

#### 5.2.7 导出 Markdown 文档（v1.1 新增）

##### `POST /api/export/md`

**请求**：

```json
{
  "session_id": "chat_20260605_001",
  "include_citations": true,
  "include_history": false
}
```

**响应**：`text/markdown` 文件流，文件名 `testcases_{session_id}_{YYYYMMDD}.md`。

**MD 模板结构**：

```markdown
# 测试方案：{会话标题}

> 生成时间：2026-06-05 10:30  |  会话 ID：chat_xxx  |  模型：gpt-4o-mini

## 1. 需求摘要
（首条用户消息 + AI 整理后的需求总结）

## 2. 引用知识
| 来源 | 片段 | 相似度 |
| ---- | ---- | ------ |
| PRD.md | 登录需校验手机号格式... | 0.83 |

## 3. 测试用例

### 3.1 模块：登录

| # | 优先级 | 类型 | 标题 | 前置条件 | 操作步骤 | 预期结果 |
| - | ------ | ---- | ---- | -------- | -------- | -------- |
| 1 | P0 | 功能 | 正常登录 | ... | 1. ... 2. ... | ... |

## 4. 变更记录
- 2026-06-05 10:30 初版生成
```

#### 5.2.8 快捷生成（兼容 v1.0）

> `POST /api/generate` **保留**，行为变为"无会话上下文的单次 RAG 生成"。响应 schema 与 v1.0 兼容，并新增 `citations` 字段。

#### 5.2.9 历史查询（兼容 v1.0）

> `GET /api/history` **保留**，等价于 `GET /api/chat/sessions`（不带消息详情）。

### 5.3 数据模型

#### 5.3.1 v1.0 兼容表

```sql
CREATE TABLE history (
    id           TEXT PRIMARY KEY,        -- gen_YYYYMMDD_xxxxxx
    requirement  TEXT NOT NULL,
    granularity  TEXT DEFAULT 'full',     -- smoke | functional | boundary | full
    cases_json   TEXT NOT NULL,           -- 序列化的 JSON 数组
    case_count   INTEGER NOT NULL,
    request_id   TEXT,                    -- 用于日志关联
    created_at   DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_history_created_at ON history(created_at DESC);
```

> v1.1 起 `history` 表**只读保留**，新数据写入 `chat_sessions` / `chat_messages`。

#### 5.3.2 v1.1 新增表

```sql
-- 知识库文档元数据（向量存 Milvus，原文存本地 / OSS）
CREATE TABLE knowledge_documents (
    id              TEXT PRIMARY KEY,        -- kb_YYYYMMDD_xxxxxx
    filename        TEXT NOT NULL,
    file_type       TEXT NOT NULL,           -- pdf | docx | txt | md
    file_size       INTEGER NOT NULL,
    file_path       TEXT NOT NULL,           -- 后端存储路径
    chunk_count     INTEGER DEFAULT 0,
    status          TEXT DEFAULT 'processing', -- processing | ready | failed
    error_message   TEXT,
    request_id      TEXT,
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at      DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_kb_status        ON knowledge_documents(status);
CREATE INDEX idx_kb_created_at    ON knowledge_documents(created_at DESC);

-- 智能对话会话
CREATE TABLE chat_sessions (
    id              TEXT PRIMARY KEY,        -- chat_YYYYMMDD_xxxxxx
    title           TEXT,                    -- 可改名；首条消息前 30 字兜底
    use_kb          INTEGER DEFAULT 1,       -- 默认启用 RAG
    case_count      INTEGER DEFAULT 0,       -- 本会话累计用例数
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at      DATETIME DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_sess_updated_at ON chat_sessions(updated_at DESC);

-- 智能对话消息
CREATE TABLE chat_messages (
    id                  TEXT PRIMARY KEY,    -- msg_YYYYMMDD_xxxxxx
    session_id          TEXT NOT NULL,
    role                TEXT NOT NULL,       -- user | assistant | system
    content             TEXT NOT NULL,       -- 文本内容（Markdown）
    test_cases_json     TEXT,                -- assistant 消息附带的用例
    citations_json      TEXT,                -- 引用的知识库 chunk 列表
    request_id          TEXT,                -- 用于日志关联
    is_truncated        INTEGER DEFAULT 0,   -- 流式输出被中断
    created_at          DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (session_id) REFERENCES chat_sessions(id) ON DELETE CASCADE
);
CREATE INDEX idx_msg_session_id ON chat_messages(session_id, created_at);
```

#### 5.3.3 Milvus Collection Schema

**Collection 名**：`knowledge_chunks`

| 字段        | 类型          | 说明                                       |
| ----------- | ------------- | ------------------------------------------ |
| `id`        | INT64 (auto)  | 主键，自增                                 |
| `doc_id`    | VARCHAR(64)   | 关联 `knowledge_documents.id`              |
| `chunk_idx` | INT64         | 当前文档内的分块序号                       |
| `text`      | VARCHAR(8192) | 分块原文                                   |
| `embedding` | FLOAT_VECTOR  | Embedding 向量（维度 = Embedding 模型维度） |
| `metadata`  | JSON          | `{"filename": "...", "file_type": "..."}`  |

**索引**：`embedding` 字段创建 `IVF_FLAT` 或 `HNSW` 索引，`metric_type=COSINE`。

**分区**（v1.1 可选）：按 `doc_id` 分区，便于删除。

### 5.4 Prompt 设计要点

- **System Prompt**：明确角色（资深 QA）、输出约束（JSON Schema）、质量要求
- **Few-shot**：内置 1–2 个标准示例
- **Output Parser**：后端用 Pydantic + JSON 修复策略解析 LLM 返回
- **降级策略**：解析失败时返回原文片段 + 提示用户重试，并打 ERROR 日志

### 5.5 部署说明

详见 `backend/README.md`，核心命令：

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # 填入 OPENAI_API_KEY
uvicorn app.main:app --reload
```

---

## 6. 项目目录结构

```
TestGenAI/
├── frontend/                       # Vue 3 前端
│   ├── public/                     # 静态资源
│   ├── src/
│   │   ├── api/                    # 后端 API 封装
│   │   │   ├── chat.js             # 对话接口
│   │   │   ├── knowledge.js        # 知识库接口
│   │   │   ├── history.js          # 历史（兼容）
│   │   │   └── generate.js         # 快捷生成（兼容）
│   │   ├── views/
│   │   │   ├── Home.vue            # 首页
│   │   │   ├── ChatDialog.vue      # 智能对话页（v1.1 主入口）
│   │   │   ├── KnowledgeBase.vue   # 知识库管理页（v1.1 新增）
│   │   │   ├── QuickGenerate.vue   # 快捷生成（兼容 v1.0）
│   │   │   └── History.vue         # 历史记录（兼容 v1.0）
│   │   ├── components/
│   │   │   ├── MessageBubble.vue   # 消息气泡
│   │   │   ├── CaseTable.vue       # 测试用例表
│   │   │   ├── CitationList.vue    # 引用片段列表
│   │   │   ├── KnowledgeUploader.vue # 上传组件
│   │   │   └── ...
│   │   ├── router/
│   │   ├── stores/                 # Pinia: chatStore / kbStore
│   │   ├── utils/                  # 工具（导出、Markdown 渲染、Stream 解析）
│   │   ├── App.vue
│   │   └── main.js
│   ├── package.json
│   ├── vite.config.js
│   └── README.md
│
├── backend/                        # FastAPI 后端
│   ├── app/
│   │   ├── api/                    # 路由
│   │   │   ├── chat.py             # /api/chat/* (v1.1)
│   │   │   ├── knowledge.py        # /api/knowledge/* (v1.1)
│   │   │   ├── export.py           # /api/export (含 md，v1.1)
│   │   │   ├── history.py          # /api/history (兼容)
│   │   │   └── generate.py         # /api/generate (兼容)
│   │   ├── models/                 # Pydantic / SQLAlchemy 模型
│   │   ├── services/
│   │   │   ├── llm_client.py       # LLM Chat Completions
│   │   │   ├── embedding_client.py # Embedding（v1.1）
│   │   │   ├── milvus_client.py    # Milvus 封装（v1.1）
│   │   │   ├── document_parser.py  # PDF/DOCX/TXT/MD 解析（v1.1）
│   │   │   ├── text_splitter.py    # 分块（v1.1）
│   │   │   ├── rag_engine.py       # RAG 编排（v1.1）
│   │   │   └── export_service.py   # Excel/JSON/MD 导出
│   │   ├── prompts/
│   │   │   ├── system_chat.md      # 对话系统 Prompt（v1.1）
│   │   │   ├── system_generate.md  # 兼容 v1.0
│   │   │   └── ...
│   │   ├── db/                     # SQLite 初始化、迁移
│   │   ├── tasks/                  # 后台任务（FastAPI BackgroundTasks / Celery）
│   │   └── main.py
│   ├── data/
│   │   ├── uploads/                # 知识库原文（gitignore）
│   │   └── exports/                # 临时导出文件
│   ├── tests/                      # pytest
│   ├── requirements.txt
│   ├── .env.example
│   └── README.md
│
├── deploy/                         # 部署
│   ├── docker-compose.yml          # Milvus + Attu + 后端（v1.1）
│   ├── milvus/
│   │   └── milvus.yaml
│   └── nginx/
│       └── nginx.conf
│
├── docs/                           # 文档
│   ├── 项目规格说明书.md           # 本文档
│   ├── API.md                      # OpenAPI 导出（自动生成）
│   └── architecture.md
│
├── .gitignore
└── README.md                       # 项目总入口
```
TestGenAI/
├── frontend/                       # Vue 3 前端
│   ├── public/                     # 静态资源
│   ├── src/
│   │   ├── api/                    # 后端 API 封装
│   │   ├── views/                  # 页面：Home / TestCaseGenerator / History
│   │   ├── components/             # 公共组件
│   │   ├── router/                 # 路由
│   │   ├── stores/                 # Pinia 状态
│   │   ├── utils/                  # 工具（导出、格式化）
│   │   ├── App.vue
│   │   └── main.js
│   ├── package.json
│   ├── vite.config.js
│   └── README.md
│
├── backend/                        # FastAPI 后端
│   ├── app/
│   │   ├── api/                    # 路由：generate / history / export
│   │   ├── core/                   # 配置、日志
│   │   ├── models/                 # Pydantic / SQLAlchemy 模型
│   │   ├── services/               # LLM 客户端、导出服务
│   │   ├── prompts/                # Prompt 模板
│   │   ├── db/                     # SQLite 初始化
│   │   └── main.py
│   ├── tests/                      # pytest
│   ├── requirements.txt
│   ├── .env.example
│   └── README.md
│
├── docs/                           # 文档
│   └── 项目规格说明书.md
│
├── .gitignore
└── README.md                       # 项目总入口
```

---

## 7. 数据模型与接口契约

### 7.1 TestCase 字段定义

| 字段          | 类型     | 必填 | 说明                          |
| ------------- | -------- | ---- | ----------------------------- |
| id            | int      | 是   | 序号（前端生成）              |
| module        | string   | 是   | 所属模块（如"登录"）          |
| title         | string   | 是   | 用例标题（一句话）            |
| precondition  | string   | 否   | 前置条件                      |
| steps         | string[] | 是   | 操作步骤（数组，按顺序）      |
| expected      | string   | 是   | 预期结果                      |
| priority      | enum     | 是   | P0 / P1 / P2 / P3             |
| type          | enum     | 是   | 功能 / 边界 / 异常 / 性能 / 兼容 |

### 7.2 完整接口清单

#### 7.2.1 v1.0 兼容接口

| 方法   | 路径                    | 说明                |
| ------ | ----------------------- | ------------------- |
| POST   | `/api/generate`         | 快捷生成（无上下文）|
| GET    | `/api/history`          | 历史列表（分页）    |
| GET    | `/api/history/{id}`     | 历史详情            |
| DELETE | `/api/history/{id}`     | 删除历史            |
| POST   | `/api/export`           | 导出 Excel / JSON   |
| GET    | `/api/health`           | 健康检查            |

#### 7.2.2 v1.1 知识库接口

| 方法   | 路径                              | 说明                          |
| ------ | --------------------------------- | ----------------------------- |
| POST   | `/api/knowledge/upload`           | 上传文档（异步处理）          |
| GET    | `/api/knowledge/list`             | 文档列表（分页、过滤）        |
| GET    | `/api/knowledge/{doc_id}`         | 文档详情                      |
| DELETE | `/api/knowledge/{doc_id}`         | 删除文档（含 Milvus 数据）    |
| POST   | `/api/knowledge/search`           | 试检索（按 query 搜 Top-K）   |

#### 7.2.3 v1.1 智能对话接口

| 方法   | 路径                                  | 说明                          |
| ------ | ------------------------------------- | ----------------------------- |
| POST   | `/api/chat`                           | 对话主接口（非流式）          |
| POST   | `/api/chat/stream`                    | 对话流式接口（SSE）           |
| GET    | `/api/chat/sessions`                  | 会话列表                      |
| GET    | `/api/chat/sessions/{session_id}`     | 会话详情（含消息）            |
| PATCH  | `/api/chat/sessions/{session_id}`     | 修改会话（重命名）            |
| DELETE | `/api/chat/sessions/{session_id}`     | 删除会话                      |

#### 7.2.4 v1.1 导出接口

| 方法   | 路径                  | 说明                                  |
| ------ | --------------------- | ------------------------------------- |
| POST   | `/api/export`         | 导出 Excel / JSON（兼容 v1.0）        |
| POST   | `/api/export/md`      | 将会话导出为 Markdown 文档            |

---

## 8. 环境与配置

### 8.1 运行时要求

| 环境     | 版本              |
| -------- | ----------------- |
| Node.js  | ≥ 18.0            |
| npm      | ≥ 9.0（或 pnpm ≥ 8）|
| Python   | ≥ 3.10            |
| pip      | ≥ 23.0            |

### 8.2 端口约定

| 服务       | 端口  |
| ---------- | ----- |
| 前端 dev   | 5173  |
| 后端       | 8000  |
| 数据库     | 文件（无端口）|

### 8.3 环境变量

**后端 `backend/.env`**：

```ini
# ===== LLM =====
OPENAI_API_KEY=sk-xxx
OPENAI_BASE_URL=https://api.openai.com/v1
OPENAI_MODEL=gpt-4o-mini

# ===== Embedding（v1.1） =====
EMBEDDING_API_KEY=sk-xxx                 # 留空则复用 OPENAI_API_KEY
EMBEDDING_BASE_URL=https://api.openai.com/v1
EMBEDDING_MODEL=text-embedding-3-small
EMBEDDING_DIM=1536

# ===== Milvus（v1.1） =====
MILVUS_HOST=127.0.0.1
MILVUS_PORT=19530
MILVUS_USER=                              # 留空表示无鉴权
MILVUS_PASSWORD=
MILVUS_DB_NAME=default
MILVUS_COLLECTION=knowledge_chunks
MILVUS_TOP_K=5
MILVUS_SCORE_THRESHOLD=0.6

# ===== 服务 =====
APP_HOST=0.0.0.0
APP_PORT=8000
APP_DEBUG=true

# ===== 数据库 =====
DATABASE_URL=sqlite:///./testgenai.db

# ===== 文件存储 =====
UPLOAD_DIR=./data/uploads                 # 知识库原文存储
UPLOAD_MAX_SIZE_MB=20
UPLOAD_ALLOWED_TYPES=pdf,docx,txt,md
CHUNK_SIZE=500
CHUNK_OVERLAP=50

# ===== 安全 =====
CORS_ORIGINS=http://localhost:5173
REQUEST_TIMEOUT=60
```

**前端 `frontend/.env.development`**：

```ini
VITE_API_BASE=/api
VITE_USE_MOCK=false
VITE_ENABLE_STREAM=true                   # v1.1：是否启用 SSE 流式
```

> 提供 `.env.example` 模板，**禁止直接提交 `.env` 到 Git**（`.gitignore` 屏蔽）。

### 8.4 Milvus 部署（v1.1 新增）

**推荐方式**：`deploy/docker-compose.yml` 一键启动 Milvus + Attu（Web UI）：

```yaml
services:
  milvus:
    image: milvusdb/milvus:v2.4.10
    command: ["milvus", "run", "standalone"]
    ports: ["19530:19530"]
    volumes:
      - ./milvus/milvus.yaml:/milvus/configs/milvus.yaml
      - milvus_data:/var/lib/milvus
  attu:
    image: zilliz/attu:v2.4
    ports: ["8001:3000"]
    environment:
      MILVUS_URL: milvus:19530
volumes:
  milvus_data:
```

启动：`cd deploy && docker compose up -d`，访问 `http://localhost:8001` 查看 Milvus。

**前端 `frontend/.env.development`**：

```ini
VITE_API_BASE=/api
VITE_USE_MOCK=false
```

> 提供 `.env.example` 模板，**禁止直接提交 `.env` 到 Git**（`.gitignore` 屏蔽）。

---

## 9. 非功能性需求

### 9.1 性能

| 指标                                  | 目标                          |
| ------------------------------------- | ----------------------------- |
| 单次生成请求（非流式）P95             | ≤ 15s（含 LLM 推理）          |
| **流式首字延迟（TTFT）**              | **≤ 2s（v1.1）**              |
| **RAG 检索延迟（不含 LLM）**          | **≤ 500ms（v1.1）**           |
| **知识库文档处理吞吐**                | **≥ 1MB / 秒（v1.1）**        |
| 前端首屏 LCP                          | ≤ 2s（生产构建）              |
| 并发会话                              | ≥ 10（SQLite 写串行，长连接池）|

### 9.2 安全

- API Key 仅存于后端 `.env`，严禁硬编码、严禁提交到 Git
- CORS 白名单（仅允许已知前端域名）
- 输入做长度限制与 XSS 过滤
- 导出文件设置合理 `Content-Disposition` 头
- 统一错误响应，**禁止泄露堆栈、SQL、内部路径**
- **知识库文件类型白名单 + 大小限制**（v1.1）
- **Milvus 默认仅监听内网，不暴露公网**（v1.1）
- **导出 MD 时默认脱敏：去除引用片段中的手机号 / 邮箱 / 身份证号**（v1.1，正则替换）

### 9.3 兼容性

- 浏览器：Chrome 100+ / Edge 100+ / Firefox 100+
- 桌面端响应式：1280 / 1440 / 1920 三档
- 不要求移动端（V1 范围外）

### 9.4 可维护性

- 关键函数必须包含 docstring（Python）或 JSDoc（JavaScript）
- 模块边界清晰：前端 `api / views / components` 分层；后端 `router / service / model` 分层
- 提供 `.env.example`、`Makefile` 或 `package.json scripts` 封装常用命令
- 关键路径必须有日志（带 `request_id`）

### 9.5 错误处理

- **前端**：Axios 拦截器统一捕获 → Toast 提示
- **后端**：FastAPI 全局异常处理器 → 统一错误响应
- 所有错误必须包含 `request_id` 便于日志追踪

### 9.6 文档

- 每个模块独立 `README.md`，包含：安装、启动、目录说明
- 接口变更必须更新本文档第 5、7 节
- 关键 Prompt 模板纳入 `backend/app/prompts/` 随代码版本管理

---

## 10. 开发、测试与部署

### 10.1 开发流程

1. 克隆仓库：`git clone <repo>`
2. 启动后端：参考 [5.5](#55-部署说明)
3. 启动前端：参考 [4.4](#44-部署说明)
4. 浏览器访问 `http://localhost:5173`
5. 提交前跑 lint + 单测

### 10.2 测试策略

| 层级       | 工具        | 范围                    |
| ---------- | ----------- | ----------------------- |
| 前端单测   | Vitest      | 工具函数、关键组件      |
| 后端单测   | pytest      | services、路由          |
| 接口联调   | 示例数据    | 见 10.3                 |
| E2E（可选）| Playwright  | 关键路径                |

### 10.3 示例数据与 Mock

后端提供 `POST /api/generate?mock=true`（仅开发模式）返回预置用例，**确保前后端可独立联调**：

```json
{
  "id": "mock_001",
  "cases": [
    {
      "id": 1,
      "module": "登录",
      "title": "正常登录",
      "precondition": "用户已注册",
      "steps": ["1. 输入手机号", "2. 输入验证码", "3. 点击登录"],
      "expected": "登录成功",
      "priority": "P0",
      "type": "功能"
    }
  ]
}
```

前端通过 `VITE_USE_MOCK=true` 切换至本地 mock 数据，**不依赖后端即可独立调试**。

### 10.4 部署

- **前端**：`npm run build` → 将 `frontend/dist/` 部署到 Nginx / CDN
- **后端**：Gunicorn + Uvicorn workers，或打包为 Docker 镜像
- **反向代理**：Nginx 配置 `/api/*` 代理到后端 `:8000`，其余路由到前端静态资源

---

## 11. 附录

### 11.1 术语表

| 术语       | 解释                                       |
| ---------- | ------------------------------------------ |
| LLM        | Large Language Model，大语言模型           |
| Prompt     | 提示词，发送给 LLM 的输入                  |
| TestCase   | 测试用例                                   |
| REST       | 表征状态转移，HTTP 接口设计风格            |
| CORS       | 跨域资源共享                               |
| Pydantic   | Python 数据验证与序列化库                  |

### 11.2 变更记录

| 版本 | 日期       | 变更     | 作者 |
| ---- | ---------- | -------- | ---- |
| v1.0 | 2026-06-05 | 初稿撰写 | —    |
| v1.1 | 2026-06-05 | 1) 引入 Milvus 向量库 + Embedding 服务<br>2) 知识库管理页（上传 / 解析 / 分块 / 检索 / 删除）<br>3) 智能对话页替换原表单式生成器为主入口<br>4) RAG 主路径：检索 → 拼装 Prompt → LLM → 引用回写<br>5) MD 文档导出（含引用、用例、变更记录）<br>6) 兼容 v1.0：`/api/generate`、`/api/history` 降级保留<br>7) 新增 SQL 表：`knowledge_documents` / `chat_sessions` / `chat_messages`<br>8) 新增 Milvus Collection `knowledge_chunks` + 索引策略<br>9) 新增 `deploy/docker-compose.yml` 一键部署 Milvus + Attu | —    |
