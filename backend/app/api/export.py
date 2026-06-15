"""导出接口（按 spec §5.2.7 + §5.2.4 兼容 /api/export）。"""
from __future__ import annotations

import io
import json
import logging
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.db.models import ChatMessage, ChatSession

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/export", tags=["export"])


class ExportMdRequest(BaseModel):
    session_id: str
    include_citations: bool = True
    include_history: bool = False


def _md_escape(s: str) -> str:
    if not s:
        return ""
    return s.replace("|", "\\|").replace("\n", " ")


def _render_md(session: ChatSession, messages: List[ChatMessage], include_citations: bool) -> str:
    """按 spec §5.2.7 MD 模板渲染。"""
    buf = io.StringIO()
    title = session.title or "测试方案"
    buf.write(f"# 测试方案：{title}\n\n")
    buf.write(
        f"> 生成时间：{datetime.utcnow().strftime('%Y-%m-%d %H:%M')}  "
        f"|  会话 ID：`{session.id}`  "
        f"|  模型：`gpt-4o-mini (mock if no key)`\n\n"
    )

    # 1. 需求摘要
    first_user = next((m for m in messages if m.role == "user"), None)
    if first_user:
        buf.write("## 1. 需求摘要\n\n")
        buf.write(f"**首条需求**：{first_user.content}\n\n")

    # 2. 引用知识（从 assistant 消息中聚合）
    if include_citations:
        all_cites: dict = {}
        for m in messages:
            if not m.citations_json:
                continue
            try:
                cites = json.loads(m.citations_json)
            except Exception:  # noqa: BLE001
                continue
            for c in cites:
                key = (c.get("doc_id"), c.get("chunk_idx"))
                if key not in all_cites:
                    all_cites[key] = c
        if all_cites:
            buf.write("## 2. 引用知识\n\n")
            buf.write("| 来源 | 片段 | 相似度 |\n")
            buf.write("| ---- | ---- | ------ |\n")
            for c in all_cites.values():
                buf.write(
                    f"| {c.get('filename', '')} | {_md_escape(c.get('text', ''))[:120]}… | {c.get('score', 0):.4f} |\n"
                )
            buf.write("\n")

    # 3. 测试用例
    cases_by_module: dict = {}
    for m in messages:
        if not m.test_cases_json:
            continue
        try:
            cases = json.loads(m.test_cases_json)
        except Exception:  # noqa: BLE001
            continue
        for c in cases:
            mod = c.get("module") or "未分类"
            cases_by_module.setdefault(mod, []).append(c)
    if cases_by_module:
        buf.write("## 3. 测试用例\n\n")
        for i, (mod, cases) in enumerate(cases_by_module.items(), 1):
            buf.write(f"### 3.{i} 模块：{mod}\n\n")
            buf.write("| # | 优先级 | 类型 | 标题 | 前置条件 | 操作步骤 | 预期结果 |\n")
            buf.write("| - | ------ | ---- | ---- | -------- | -------- | -------- |\n")
            for c in cases:
                steps = " / ".join(c.get("steps") or [])
                buf.write(
                    f"| {c.get('id', '')} | {c.get('priority', '')} | {c.get('type', '')} "
                    f"| {_md_escape(c.get('title', ''))} "
                    f"| {_md_escape(c.get('precondition', ''))} "
                    f"| {_md_escape(steps)} "
                    f"| {_md_escape(c.get('expected', ''))} |\n"
                )
            buf.write("\n")
    else:
        buf.write("## 3. 测试用例\n\n_（本次会话未生成测试用例）_\n\n")

    # 4. 变更记录
    buf.write("## 4. 变更记录\n\n")
    buf.write(f"- {datetime.utcnow().strftime('%Y-%m-%d %H:%M')} 由会话 `{session.id}` 导出\n")
    if messages:
        buf.write(f"- 共 {len(messages)} 条消息，其中 {sum(1 for m in messages if m.role == 'user')} 条用户消息\n")

    return buf.getvalue()


@router.post("/md")
def export_md(req: ExportMdRequest, db: Session = Depends(get_db)) -> StreamingResponse:
    sess = db.get(ChatSession, req.session_id)
    if not sess:
        raise HTTPException(status_code=404, detail={"code": "CHAT_SESSION_NOT_FOUND", "message": "会话不存在"})
    msgs = db.execute(
        select(ChatMessage).where(ChatMessage.session_id == req.session_id).order_by(ChatMessage.created_at)
    ).scalars().all()
    content = _render_md(sess, msgs, req.include_citations)
    filename = f"testcases_{sess.id[-8:]}_{datetime.utcnow().strftime('%Y%m%d')}.md"
    return StreamingResponse(
        io.BytesIO(content.encode("utf-8")),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ===== 兼容 v1.0：/api/export（Excel / JSON）=====

class LegacyExportRequest(BaseModel):
    history_id: Optional[str] = None
    format: str = "excel"  # excel | json


@router.post("")
def legacy_export(req: LegacyExportRequest, db: Session = Depends(get_db)):
    """兼容 v1.0：导出 history_id 对应的用例为 Excel 或 JSON。"""
    if not req.history_id:
        raise HTTPException(status_code=400, detail={"code": "MISSING_HISTORY_ID", "message": "history_id 必填"})
    from app.db.models import History
    h = db.get(History, req.history_id)
    if not h:
        raise HTTPException(status_code=404, detail={"code": "HISTORY_NOT_FOUND", "message": "历史不存在"})
    try:
        cases = json.loads(h.cases_json)
    except Exception:  # noqa: BLE001
        cases = []

    if req.format == "json":
        body = json.dumps({"id": h.id, "requirement": h.requirement, "cases": cases}, ensure_ascii=False, indent=2)
        return StreamingResponse(
            io.BytesIO(body.encode("utf-8")),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="testcases_{h.id[-8:]}.json"'},
        )

    # excel
    try:
        from openpyxl import Workbook
    except ImportError:
        raise HTTPException(status_code=500, detail={"code": "NO_OPENPYXL", "message": "openpyxl 未安装"})
    wb = Workbook()
    ws = wb.active
    ws.title = "用例"
    ws.append(["序号", "模块", "标题", "前置条件", "步骤", "预期", "优先级", "类型"])
    for c in cases:
        ws.append([
            c.get("id", ""), c.get("module", ""), c.get("title", ""),
            c.get("precondition", ""), "\n".join(c.get("steps") or []),
            c.get("expected", ""), c.get("priority", ""), c.get("type", ""),
        ])
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return StreamingResponse(
        out,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="testcases_{h.id[-8:]}.xlsx"'},
    )
