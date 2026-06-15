"""/api/chat/* 智能对话接口（按 spec §5.2.6）。"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime
from typing import List, Optional

import time

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.api.schemas import ErrorResponse
from app.api.git_repos import get_cached_repo_diff
from app.config import get_settings
from app.db.database import get_db, session_scope
from app.db.models import ChatMessage, ChatSession
from app.prompts.loader import load_prompt
from app.services.code_indexer import CodeIndexer, get_code_indexer
from app.services.embedding_client import EmbeddingError, get_embedding_client
from app.services.milvus_client import MilvusError, get_milvus_store
from app.services.reranker_client import RerankerClient, RerankerError, get_reranker

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/chat", tags=["chat"])


# ===== 请求 / 响应 =====

class ChatRequest(BaseModel):
    session_id: Optional[str] = None
    message: str = Field(..., min_length=1, max_length=4000)
    use_kb: bool = True
    kb_ids: Optional[List[str]] = None  # v1.2: 限定检索的知识库（None/[] = 全部）
    repo_id: Optional[str] = None       # 引用代码仓库 ID（同时检索代码索引 + 最新 diff）
    granularity: str = Field("full", pattern="^(smoke|functional|boundary|full)$")
    temperature: float = 0.3


class ChatMessageOut(BaseModel):
    id: str
    role: str
    content: str
    test_cases: Optional[list] = None
    citations: Optional[list] = None
    created_at: datetime


class ChatResponse(BaseModel):
    session_id: str
    user_message: ChatMessageOut
    assistant_message: ChatMessageOut


class SessionItem(BaseModel):
    id: str
    title: Optional[str]
    case_count: int
    updated_at: datetime
    created_at: datetime


class SessionListResponse(BaseModel):
    total: int
    items: List[SessionItem]


class SessionDetailResponse(BaseModel):
    id: str
    title: Optional[str]
    case_count: int
    created_at: datetime
    updated_at: datetime
    messages: List[ChatMessageOut]


class RenameRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)


# ===== 工具 =====

def _gen_id(prefix: str) -> str:
    return f"{prefix}_{datetime.utcnow().strftime('%Y%m%d')}_{uuid.uuid4().hex[:10]}"


def _msg_to_out(m: ChatMessage) -> ChatMessageOut:
    cases = None
    if m.test_cases_json:
        try:
            cases = json.loads(m.test_cases_json)
        except Exception:  # noqa: BLE001
            cases = None
    citations = None
    if m.citations_json:
        try:
            citations = json.loads(m.citations_json)
        except Exception:  # noqa: BLE001
            citations = None
    return ChatMessageOut(
        id=m.id, role=m.role, content=m.content,
        test_cases=cases, citations=citations,
        created_at=m.created_at,
    )


# ===== 检索（RAG） =====

def _retrieve(message: str, top_k: int, threshold: float, kb_ids: Optional[List[str]] = None) -> List[dict]:
    """RAG 检索：embed + Milvus search → 可选 Reranker 重排序。失败时返回空。

    Reranker 启用时（RERANKER_BASE_URL 已配置）：
      1. 从 Milvus 召回 RERANKER_CANDIDATE_COUNT 个候选
      2. 用交叉编码器 Reranker 重新评分
      3. 按 Reranker 分数降序返回 top_k

    kb_ids: 限定检索的知识库范围；None/空 = 全部
    """
    settings = get_settings()
    try:
        embedder = get_embedding_client()
        store = get_milvus_store()
    except (EmbeddingError, MilvusError) as e:
        logger.warning("RAG init failed: %s", e)
        return []
    try:
        qvec = embedder.embed_query(message)
    except EmbeddingError as e:
        logger.warning("embedding failed: %s", e)
        return []
    try:
        # 启用了 Reranker → 召回更多候选供重排序
        candidate_k = settings.RERANKER_CANDIDATE_COUNT if settings.use_reranker else top_k
        hits = store.search(
            query_vector=qvec, top_k=candidate_k, score_threshold=threshold,
            kb_ids=kb_ids if kb_ids else None,
        )
    except MilvusError as e:
        logger.warning("milvus search failed: %s", e)
        return []

    # Reranker 重排序
    reranker = get_reranker()
    if reranker and len(hits) > 0:
        try:
            hits = reranker.rerank_search_hits(
                query=message,
                hits=hits,
                top_k=top_k,
                score_threshold=settings.RERANKER_SCORE_THRESHOLD,
            )
            logger.debug("reranker re-ranked %d candidates → %d hits", candidate_k, len(hits))
        except RerankerError as e:
            logger.warning("reranker failed, using Milvus raw results: %s", e)
            hits = hits[:top_k]
    else:
        hits = hits[:top_k]

    return hits


def _retrieve_code_chunks(message: str, repo_id: str, top_k: int = 5) -> List[dict]:
    """语义搜索代码仓库（支持 Reranker 重排序）。返回代码片段列表。"""
    settings = get_settings()
    try:
        indexer = get_code_indexer()
        # 启用了 Reranker → 召回更多候选供重排序
        candidate_k = settings.RERANKER_CANDIDATE_COUNT if settings.use_reranker else top_k
        hits = indexer.search_code(message, top_k=candidate_k, repo_id=repo_id)
    except Exception as e:
        logger.warning("Code search failed: %s", e)
        return []

    # Reranker 重排序
    reranker: RerankerClient | None = get_reranker()
    if reranker and len(hits) > 0:
        try:
            hits = reranker.rerank_search_hits(
                query=message,
                hits=hits,
                top_k=top_k,
                score_threshold=settings.RERANKER_SCORE_THRESHOLD,
            )
            logger.debug("code reranker re-ranked %d candidates → %d hits", candidate_k, len(hits))
        except RerankerError as e:
            logger.warning("code reranker failed, using raw results: %s", e)
            hits = hits[:top_k]
    else:
        hits = hits[:top_k]

    return hits


def _retrieve_repo_diff(repo_id: str) -> dict | None:
    """获取仓库最新缓存的 diff 信息。"""
    return get_cached_repo_diff(repo_id)


def _build_code_context(message: str, code_chunks: List[dict], repo_diff: dict | None) -> str:
    """构建注入 prompt 的代码上下文文本。"""
    parts = []

    if code_chunks:
        ctx = "\n\n".join(
            f"[#{i+1} {c.get('file_path', '?')} ({c.get('language', '?')})]\n{c.get('text', '')}"
            for i, c in enumerate(code_chunks[:5])
        )
        parts.append(f"【代码片段】\n{ctx}")

    if repo_diff:
        parts.append(f"【代码变更】\n{repo_diff['diff_text']}")

    return "\n\n".join(parts)


# ===== LLM 调用（带 mock 兑底）=====

def _call_llm(
    message: str,
    citations: List[dict],
    history: List[dict],
    granularity: str,
    code_context: str = "",
    code_requested: bool = False,
) -> dict:
    """调 LLM；未配置 OPENAI_API_KEY 时使用基于检索的 mock 兑底。"""
    settings = get_settings()
    if not settings.OPENAI_API_KEY:
        return _mock_llm_response(message, citations, granularity, code_context, code_requested=code_requested)

    # 开启了知识库但未检索到相关内容，且没有代码上下文 → 告知用户
    if citations is not None and not citations and not code_context and not _is_greeting(message):
        if code_requested:
            return {
                "reply": "知识库和代码库均未检索到相关信息。请先上传文档到知识库，或对仓库执行索引操作。",
                "test_cases": [],
            }
        return {
            "reply": "知识库中未检索到相关信息，请先上传相关文档后重试。",
            "test_cases": [],
        }

    # 真实 LLM 调用
    try:
        from openai import OpenAI
        client = OpenAI(api_key=settings.OPENAI_API_KEY, base_url=settings.OPENAI_BASE_URL)
        if citations is None and not code_context and not code_requested:
            # 未启用知识库 & 无代码上下文 → 简单 AI 聊天模式，输出纯文本
            system_prompt = "你是一位智能助手，请根据用户的问题提供帮助。"
            msgs = [{"role": "system", "content": system_prompt}]
            for h in history[-6:]:
                msgs.append({"role": h["role"], "content": h["content"]})
            msgs.append({"role": "user", "content": message})
            resp = client.chat.completions.create(
                model=settings.OPENAI_MODEL,
                messages=msgs,
                temperature=0.3,
            )
            reply_text = resp.choices[0].message.content or ""
            return {"reply": reply_text, "test_cases": []}
        else:
            # 有知识库或代码上下文 → 使用 QA 测试助手 prompt，输出 JSON
            system_prompt = load_prompt("system")
            user_content = message
            if citations:
                ctx = "\n\n".join(
                    f"[#{i+1} {c.get('metadata', {}).get('filename', '?')}]\n{c.get('text', '')}"
                    for i, c in enumerate(citations[:5])
                )
                user_content += f"\n\n【知识库片段】\n{ctx}"
            if code_context:
                user_content += f"\n\n{code_context}"
            msgs = [{"role": "system", "content": system_prompt}]
            for h in history[-6:]:
                msgs.append({"role": h["role"], "content": h["content"]})
            msgs.append({"role": "user", "content": user_content})
            resp = client.chat.completions.create(
                model=settings.OPENAI_MODEL,
                messages=msgs,
                temperature=0.3,
                response_format={"type": "json_object"},
            )
            data = json.loads(resp.choices[0].message.content)
            return {
                "reply": data.get("reply", "已生成测试用例。"),
                "test_cases": data.get("test_cases", []),
            }
    except Exception as e:  # noqa: BLE001
        logger.warning("LLM call failed, fallback to mock: %s", e)
        return _mock_llm_response(message, citations, granularity, code_context)


_GREETING_KEYWORDS = [
    "你好", "您好", "嗨", "hello", "hi", "hey",
    "在吗", "在不在", "早上好", "下午好", "晚上好",
    "谢谢", "感谢", "多谢", "thanks", "thank",
    "再见", "拜拜", "bye",
    "你是谁", "你叫什么", "你能做什么",
]


def _is_greeting(message: str) -> bool:
    """判断是否为纯寒暄/社交消息（非实质性提问）。"""
    msg_lower = message.lower().strip()
    # 非常短的消息视为寒暄（排除空串/单字）
    if len(msg_lower) < 4 and len(msg_lower) > 0:
        return True
    for kw in _GREETING_KEYWORDS:
        if kw in msg_lower:
            return True
    return False


_TEST_KEYWORDS = [
    "测试", "用例", "case", "测试点", "测一下", "跑一下", "验证",
    "功能", "边界", "异常", "负面", "覆盖率",
    "test", "check", "verify", "coverage",
]


def _is_test_request(message: str) -> bool:
    """简单启发式判断用户是否在请求生成测试用例。"""
    msg_lower = message.lower().strip()
    if len(msg_lower) < 4:
        return False
    for kw in _TEST_KEYWORDS:
        if kw in msg_lower:
            return True
    return False


def _mock_llm_response(message: str, citations: list | None, granularity: str, code_context: str = "", code_requested: bool = False) -> dict:
    """未配置 LLM 时的兑底。"""
    is_test = _is_test_request(message)

    # 未启用知识库 & 无代码上下文（也未请求代码）→ 简单 AI 聊天模式
    if citations is None and not code_context and not code_requested:
        reply = (
            f"{message[:120]}"
            "\n\n我是 TestGenAI 智能测试助手。我可以帮你："
            "\n- 📝 根据 PRD/接口文档生成结构化测试用例"
            "\n- 💡 设计登录、支付、注册等功能的测试方案"
            "\n- 🔍 基于知识库检索相关需求并自动生成用例"
            "\n\n请告诉我你想测试什么功能，我会基于知识库生成专业测试用例。"
        )
        return {"reply": reply, "test_cases": []}

    # 启用了知识库但未检索到，且无代码上下文
    if (citations is not None and not citations) and not code_context and not code_requested:
        if not _is_greeting(message):
            reply = "知识库中未检索到相关信息，请先上传相关文档后重试。"
        else:
            reply = (
                f"{message[:120]}"
                "\n\n我是 TestGenAI 智能测试助手。我可以帮你："
                "\n- 📝 根据 PRD/接口文档生成结构化测试用例"
                "\n- 💡 设计登录、支付、注册等功能的测试方案"
                "\n- 🔍 基于知识库检索相关需求并自动生成用例"
                "\n\n请告诉我你想测试什么功能，我会基于知识库生成专业测试用例。"
            )
        return {"reply": reply, "test_cases": []}

    # 请求了代码引用但未搜索到相关代码
    if code_requested and not code_context and not (citations is not None and citations):
        reply = "已请求代码引用，但代码索引中未找到相关片段。请先对仓库执行索引操作。"
        return {"reply": reply, "test_cases": []}

    # 有代码上下文但无知识库引用 → 基于代码回应
    if code_context and (citations is None or not citations):
        if is_test:
            reply = (
                "已获取到代码变更信息，但由于未配置 LLM（OPENAI_API_KEY），"
                "无法生成结构化测试用例。"
                "\n\n配置 API Key 后，我可以基于以下代码变更生成专业测试用例："
                "\n" + code_context[:300]
            )
            return {"reply": reply, "test_cases": []}
        reply = (
            "已获取到代码仓库信息。配置 OPENAI_API_KEY 后，"
            "我可以基于代码变更和代码索引回答你的问题或生成测试用例。"
        )
        return {"reply": reply, "test_cases": []}

    # 到了这里说明有知识库引用（citations 不为空），按原有逻辑处理
    if not is_test:
        files = sorted({c.get("metadata", {}).get("filename", "未知") for c in citations})
        reply = (
            f"我是 TestGenAI 智能测试助手。知识库中已收录 {', '.join(files)} 等文档。"
            "\n\n我可以帮你："
            "\n- 📝 根据这些文档生成结构化测试用例"
            "\n- 💡 针对具体功能设计测试方案"
            "\n- 🔍 检索相关知识并自动生成用例"
            f"\n\n请告诉我你想测试什么功能（共 {len(citations)} 个相关片段可用于参考）。"
        )
        return {"reply": reply, "test_cases": []}

    # 是测试请求 → 从引用片段中提取要点，造 2-3 个最小用例
    cases = []
    priority_map = {"smoke": "P0", "functional": "P1", "boundary": "P2", "full": "P1"}
    prio = priority_map.get(granularity, "P1")
    for i, c in enumerate(citations[:3]):
        snippet = c.get("text", "")[:80].replace("\n", " ")
        cases.append({
            "id": i + 1,
            "module": "依据知识库",
            "title": f"基于片段 #{c.get('chunk_idx', i+1)} 的测试点 {i+1}",
            "precondition": "已具备相关知识库文档",
            "steps": [
                f"1. 关注片段：{snippet}…",
                "2. 验证需求中描述的对应行为",
                "3. 检查边界与异常分支",
            ],
            "expected": f"符合片段 #{c.get('chunk_idx', i+1)} 描述的预期行为",
            "priority": prio,
            "type": "功能",
        })

    files = sorted({c.get("metadata", {}).get("filename", "未知") for c in citations})
    reply = (
        f"已基于知识库（{', '.join(files)}）的 {len(citations)} 个片段，"
        f"针对你的需求“{message[:40]}”生成了 {len(cases)} 个测试点。"
        "\n\n> ⚠️ 当前为 mock 输出（未配置 LLM）。配置 OPENAI_API_KEY 后将由 LLM 组织更专业的用例。"
    )
    return {"reply": reply, "test_cases": cases}


# ===== 主接口 =====

@router.post("", response_model=ChatResponse)
def chat(req: ChatRequest, db: Session = Depends(get_db)) -> ChatResponse:
    settings = get_settings()

    # 1) 获取/创建会话
    if req.session_id:
        sess: ChatSession | None = db.get(ChatSession, req.session_id)
        if not sess:
            raise HTTPException(status_code=404, detail={"code": "CHAT_SESSION_NOT_FOUND", "message": "会话不存在"})
    else:
        sess = ChatSession(id=_gen_id("chat"), title=req.message[:30], case_count=0)
        db.add(sess)
        db.flush()

    # 2) 加载历史
    history_msgs = db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == sess.id)
        .order_by(ChatMessage.created_at)
    ).scalars().all()
    history = [{"role": m.role, "content": m.content} for m in history_msgs]

    # 3) 持久化 user 消息
    user_msg = ChatMessage(
        id=_gen_id("msg"),
        session_id=sess.id, role="user", content=req.message,
    )
    db.add(user_msg)

    # 4) RAG 检索
    citations_raw: List[dict] | None = None
    citations_payload: List[dict] = []
    if req.use_kb:
        citations_raw = _retrieve(
            req.message, settings.MILVUS_TOP_K, settings.MILVUS_SCORE_THRESHOLD,
            kb_ids=req.kb_ids,
        )
        for h in citations_raw:
            citations_payload.append({
                "chunk_id": h["chunk_id"],
                "doc_id": h["doc_id"],
                "kb_id": h.get("kb_id", ""),
                "filename": (h.get("metadata") or {}).get("filename", ""),
                "chunk_idx": h["chunk_idx"],
                "score": round(h["score"], 4),
                "text": h["text"][:300],
            })

    # 4.5) 代码上下文检索（如果指定了 repo_id）
    code_context = ""
    code_citations_payload: list[dict] = []
    if req.repo_id:
        code_chunks = _retrieve_code_chunks(req.message, req.repo_id, top_k=5)
        repo_diff = _retrieve_repo_diff(req.repo_id)
        code_context = _build_code_context(req.message, code_chunks, repo_diff)
        if code_context:
            logger.info("Code context retrieved for repo %s: chunks=%d, diff=%s",
                        req.repo_id, len(code_chunks), "yes" if repo_diff else "no")
        for h in code_chunks:
            code_citations_payload.append({
                "chunk_id": str(h.get("chunk_id", "")),
                "file_path": h.get("file_path", ""),
                "symbol": h.get("symbol", ""),
                "chunk_type": h.get("chunk_type", ""),
                "language": h.get("language", ""),
                "start_line": h.get("start_line", 0),
                "end_line": h.get("end_line", 0),
                "score": round(h.get("score", 0.0), 4),
                "text": h.get("text", "")[:500],
                "source": "code",
                "repo_id": req.repo_id,
            })

    # 5) LLM
    llm_out = _call_llm(req.message, citations_raw, history, req.granularity, code_context=code_context, code_requested=bool(req.repo_id))
    reply_text = llm_out.get("reply", "")
    cases = llm_out.get("test_cases") or []

    # 6) 持久化 assistant 消息
    all_citations = list(citations_payload)
    if code_citations_payload:
        all_citations.extend(code_citations_payload)
    asst_msg = ChatMessage(
        id=_gen_id("msg"),
        session_id=sess.id, role="assistant", content=reply_text,
        test_cases_json=json.dumps(cases, ensure_ascii=False) if cases else None,
        citations_json=json.dumps(all_citations, ensure_ascii=False) if all_citations else None,
    )
    db.add(asst_msg)

    # 7) 更新会话元信息
    sess.case_count = (sess.case_count or 0) + len(cases)
    sess.updated_at = datetime.utcnow()
    if not sess.title or sess.title == "":
        sess.title = req.message[:30]

    db.commit()
    db.refresh(user_msg)
    db.refresh(asst_msg)
    db.refresh(sess)

    return ChatResponse(
        session_id=sess.id,
        user_message=_msg_to_out(user_msg),
        assistant_message=_msg_to_out(asst_msg),
    )


# ===== 流式对话（SSE）=====

class StreamChatRequest(ChatRequest):
    stream: bool = True  # 兼容旧客户端


def _sse_event(data: dict) -> str:
    """格式化 SSE 事件。"""
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


def _stream_generator(
    req: ChatRequest,
    citations_raw: list,
    citations_payload: list,
    history: list,
    sess_id: str,
    settings,
    code_context: str = "",
    code_citations_payload: list | None = None,
) -> str:
    """SSE 事件生成器：逐 token 推送，最终 done 事件携带完整数据。"""
    # 1) 发送 start
    yield _sse_event({"type": "start", "session_id": sess_id})

    # 开启了知识库但未检索到相关内容 → 告知用户（除非有代码上下文）
    logger.info("[stream] citations_raw=%s is_none=%s is_empty=%s code_context=%s",
                type(citations_raw).__name__, citations_raw is None,
                citations_raw is not None and not citations_raw,
                "yes" if code_context else "no")
    if citations_raw is not None and not citations_raw and not code_context and not _is_greeting(req.message):
        reply_text = (
            "知识库和代码库均未检索到相关信息。请先上传文档到知识库，或对仓库执行索引操作。"
            if req.repo_id
            else "知识库中未检索到相关信息，请先上传相关文档后重试。"
        )
        yield _sse_event({"type": "token", "content": reply_text})
        # 持久化 & done
        with session_scope() as db:
            asst_msg = ChatMessage(
                id=_gen_id("msg"),
                session_id=sess_id, role="assistant", content=reply_text,
                test_cases_json=None,
                citations_json=json.dumps(citations_payload, ensure_ascii=False) if citations_payload else None,
            )
            db.add(asst_msg)
            sess = db.get(ChatSession, sess_id)
            if sess:
                sess.updated_at = datetime.utcnow()
                if not sess.title or sess.title == "":
                    sess.title = req.message[:30]
        yield _sse_event({"type": "done", "reply": reply_text, "test_cases": [], "citations": citations_payload})
        yield "data: [DONE]\n\n"
        return

    full_content = ""
    cases = []

    # 判断是否使用 QA 测试助手 prompt（有知识库片段 或 有代码上下文 或 请求了代码引用）
    use_qa_prompt = (citations_raw is not None and citations_raw) or bool(code_context) or bool(req.repo_id)

    if settings.OPENAI_API_KEY:
        # 真实 LLM 流式调用
        try:
            from openai import OpenAI

            client = OpenAI(api_key=settings.OPENAI_API_KEY, base_url=settings.OPENAI_BASE_URL)
            if use_qa_prompt:
                # 有知识库/代码上下文 → 使用 QA 测试助手 prompt
                system_prompt = load_prompt("system")
                user_content = req.message
                if citations_raw:
                    ctx = "\n\n".join(
                        f"[#{i+1} {c.get('metadata', {}).get('filename', '?')}]\n{c.get('text', '')}"
                        for i, c in enumerate(citations_raw[:5])
                    )
                    user_content += f"\n\n【知识库片段】\n{ctx}"
                if code_context:
                    user_content += f"\n\n{code_context}"
                msgs = [{"role": "system", "content": system_prompt}]
                for h in history[-6:]:
                    msgs.append({"role": h["role"], "content": h["content"]})
                msgs.append({"role": "user", "content": user_content})
            else:
                # 未启用知识库 & 无代码上下文 → 简单 AI 聊天模式
                system_prompt = "你是一位智能助手，请根据用户的问题提供帮助。请尽可能详细地回答，提供完整的解释、背景信息和相关信息，不要简短带过。"
                msgs = [{"role": "system", "content": system_prompt}]
                for h in history[-6:]:
                    msgs.append({"role": h["role"], "content": h["content"]})
                msgs.append({"role": "user", "content": req.message})

            if use_qa_prompt:
                # 使用 QA 测试助手 prompt → 输出 JSON
                stream = client.chat.completions.create(
                    model=settings.OPENAI_MODEL,
                    messages=msgs,
                    temperature=req.temperature,
                    stream=True,
                    response_format={"type": "json_object"},
                )
                for chunk in stream:
                    delta = chunk.choices[0].delta.content or ""
                    if delta:
                        full_content += delta
                        yield _sse_event({"type": "token", "content": delta})
                # 解析完整 JSON
                data = json.loads(full_content)
                reply_text = data.get("reply", "")
                cases = data.get("test_cases", [])
                full_content = reply_text  # 保存纯文本
            else:
                # 简单 AI 聊天 → 输出纯文本
                stream = client.chat.completions.create(
                    model=settings.OPENAI_MODEL,
                    messages=msgs,
                    temperature=req.temperature,
                    stream=True,
                )
                for chunk in stream:
                    delta = chunk.choices[0].delta.content or ""
                    if delta:
                        full_content += delta
                        yield _sse_event({"type": "token", "content": delta})
                reply_text = full_content
                cases = []
        except Exception as e:
            logger.warning("LLM stream failed, fallback to mock: %s", e)
            # mock 兜底
            mock_out = _mock_llm_response(req.message, citations_raw, req.granularity, code_context=code_context)
            reply_text = mock_out.get("reply", "")
            cases = mock_out.get("test_cases", [])
            full_content = reply_text
            for char in reply_text:
                yield _sse_event({"type": "token", "content": char})
                time.sleep(0.015)
    else:
        # Mock 模式：模拟流式
        mock_out = _mock_llm_response(req.message, citations_raw, req.granularity, code_context=code_context)
        reply_text = mock_out.get("reply", "")
        cases = mock_out.get("test_cases", [])
        full_content = reply_text
        # 按标点分段推送，模拟流式效果
        chunk_size = 4
        i = 0
        while i < len(reply_text):
            segment = reply_text[i:i + chunk_size]
            yield _sse_event({"type": "token", "content": segment})
            i += chunk_size
            time.sleep(0.02)

    # 2) 持久化 assistant 消息（用独立 session）
    # 合并 KB citations + code citations 到同一个 JSON 字段
    all_citations = list(citations_payload)
    if code_citations_payload:
        all_citations.extend(code_citations_payload)

    with session_scope() as db:
        asst_msg = ChatMessage(
            id=_gen_id("msg"),
            session_id=sess_id, role="assistant", content=full_content,
            test_cases_json=json.dumps(cases, ensure_ascii=False) if cases else None,
            citations_json=json.dumps(all_citations, ensure_ascii=False) if all_citations else None,
        )
        db.add(asst_msg)
        # 更新会话
        sess = db.get(ChatSession, sess_id)
        if sess:
            sess.case_count = (sess.case_count or 0) + len(cases)
            sess.updated_at = datetime.utcnow()
            if not sess.title or sess.title == "":
                sess.title = req.message[:30]

    # 3) 发送 done
    yield _sse_event({
        "type": "done",
        "reply": full_content,
        "test_cases": cases,
        "citations": citations_payload,
        "code_citations": code_citations_payload or [],
    })
    yield "data: [DONE]\n\n"


@router.post("/stream")
def chat_stream(req: StreamChatRequest) -> StreamingResponse:
    """流式对话（SSE）。"""
    settings = get_settings()

    with session_scope() as db:
        # 获取/创建会话
        if req.session_id:
            sess: ChatSession | None = db.get(ChatSession, req.session_id)
            if not sess:
                raise HTTPException(status_code=404, detail={"code": "CHAT_SESSION_NOT_FOUND", "message": "会话不存在"})
        else:
            sess = ChatSession(id=_gen_id("chat"), title=req.message[:30], case_count=0)
            db.add(sess)
            db.flush()

        sess_id = sess.id

        # 加载历史
        history_msgs = db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == sess.id)
            .order_by(ChatMessage.created_at)
        ).scalars().all()
        history = [{"role": m.role, "content": m.content} for m in history_msgs]

        # 持久化 user 消息
        user_msg = ChatMessage(
            id=_gen_id("msg"),
            session_id=sess.id, role="user", content=req.message,
        )
        db.add(user_msg)
        db.flush()

        # RAG 检索
        citations_raw: list[dict] | None = None
        citations_payload: list[dict] = []
        if req.use_kb:
            # 将最近的历史对话拼入检索 query，避免用户说"生成用例"等短语时丢失上下文
            query_text = req.message
            if history:
                recent = history[-4:]  # 最近 2 轮对话
                context = "\n".join(f"{h['role']}: {h['content']}" for h in recent)
                query_text = f"【对话历史】\n{context}\n\n【当前问题】\n{req.message}"
            citations_raw = _retrieve(
                query_text, settings.MILVUS_TOP_K, settings.MILVUS_SCORE_THRESHOLD,
                kb_ids=req.kb_ids,
            )
            logger.info("[chat] query=%r use_kb=%s citations_raw count=%d", req.message[:60], req.use_kb, len(citations_raw))
            for h in citations_raw:
                citations_payload.append({
                    "chunk_id": h["chunk_id"],
                    "doc_id": h["doc_id"],
                    "kb_id": h.get("kb_id", ""),
                    "filename": (h.get("metadata") or {}).get("filename", ""),
                    "chunk_idx": h["chunk_idx"],
                    "score": round(h["score"], 4),
                    "text": h["text"][:300],
                })

    # 代码上下文检索
    code_context = ""
    code_citations_payload: list[dict] = []
    if req.repo_id:
        code_chunks = _retrieve_code_chunks(req.message, req.repo_id, top_k=5)
        repo_diff = _retrieve_repo_diff(req.repo_id)
        code_context = _build_code_context(req.message, code_chunks, repo_diff)
        if code_context:
            logger.info("[stream] Code context retrieved for repo %s: chunks=%d, diff=%s",
                        req.repo_id, len(code_chunks), "yes" if repo_diff else "no")
        for h in code_chunks:
            code_citations_payload.append({
                "chunk_id": str(h.get("chunk_id", "")),
                "file_path": h.get("file_path", ""),
                "symbol": h.get("symbol", ""),
                "chunk_type": h.get("chunk_type", ""),
                "language": h.get("language", ""),
                "start_line": h.get("start_line", 0),
                "end_line": h.get("end_line", 0),
                "score": round(h.get("score", 0.0), 4),
                "text": h.get("text", "")[:500],
                "source": "code",
                "repo_id": req.repo_id,
            })

    # StreamingResponse 在独立线程中运行生成器，DB 操作已由 session_scope 关闭
    return StreamingResponse(
        _stream_generator(req, citations_raw, citations_payload, history, sess_id, settings, code_context=code_context, code_citations_payload=code_citations_payload),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/sessions", response_model=SessionListResponse)
def list_sessions(
    page: int = 1, page_size: int = 20,
    db: Session = Depends(get_db),
) -> SessionListResponse:
    stmt = select(ChatSession).order_by(ChatSession.updated_at.desc())
    total = len(db.execute(stmt).scalars().all())
    rows = db.execute(stmt.offset((page - 1) * page_size).limit(page_size)).scalars().all()
    items = [
        SessionItem(
            id=r.id, title=r.title, case_count=r.case_count or 0,
            created_at=r.created_at, updated_at=r.updated_at,
        ) for r in rows
    ]
    return SessionListResponse(total=total, items=items)


@router.get("/sessions/{session_id}", response_model=SessionDetailResponse)
def get_session_detail(session_id: str, db: Session = Depends(get_db)) -> SessionDetailResponse:
    sess = db.get(ChatSession, session_id)
    if not sess:
        raise HTTPException(status_code=404, detail={"code": "CHAT_SESSION_NOT_FOUND", "message": "会话不存在"})
    msgs = db.execute(
        select(ChatMessage).where(ChatMessage.session_id == session_id).order_by(ChatMessage.created_at)
    ).scalars().all()
    return SessionDetailResponse(
        id=sess.id, title=sess.title, case_count=sess.case_count or 0,
        created_at=sess.created_at, updated_at=sess.updated_at,
        messages=[_msg_to_out(m) for m in msgs],
    )


@router.patch("/sessions/{session_id}")
def rename_session(session_id: str, req: RenameRequest, db: Session = Depends(get_db)) -> dict:
    sess = db.get(ChatSession, session_id)
    if not sess:
        raise HTTPException(status_code=404, detail={"code": "CHAT_SESSION_NOT_FOUND", "message": "会话不存在"})
    sess.title = req.title
    db.commit()
    return {"id": sess.id, "title": sess.title}


@router.delete("/sessions/{session_id}")
def delete_session(session_id: str, db: Session = Depends(get_db)) -> dict:
    sess = db.get(ChatSession, session_id)
    if not sess:
        raise HTTPException(status_code=404, detail={"code": "CHAT_SESSION_NOT_FOUND", "message": "会话不存在"})
    db.delete(sess)  # cascade 删除 messages
    db.commit()
    return {"deleted": True, "id": session_id}


@router.delete("/sessions")
def delete_all_sessions() -> dict:
    """一键清空所有会话及其消息。"""
    with session_scope() as db:
        sessions = db.execute(select(ChatSession)).scalars().all()
        count = len(sessions)
        for s in sessions:
            db.delete(s)
    return {"deleted": count}

