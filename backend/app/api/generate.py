"""/api/generate 快捷生成（兼容 v1.0 + 内部复用 chat 逻辑）。"""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.chat import _call_llm, _retrieve
from app.config import get_settings
from app.db.database import get_db
from app.db.models import History
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["generate"])


class GenerateRequest(BaseModel):
    requirement: str = Field(..., min_length=1, max_length=4000)
    granularity: str = Field("full", pattern="^(smoke|functional|boundary|full)$")
    temperature: float = 0.3
    use_kb: bool = True
    mock: bool = False


class TestCase(BaseModel):
    id: int
    module: str
    title: str
    precondition: str = ""
    steps: List[str]
    expected: str
    priority: str
    type: str


class GenerateResponse(BaseModel):
    id: str
    requirement: str
    cases: List[TestCase]
    citations: Optional[List[dict]] = None
    created_at: str


@router.post("/generate", response_model=GenerateResponse)
def generate(req: GenerateRequest, db: Session = Depends(get_db)) -> GenerateResponse:
    settings = get_settings()
    history_id = f"gen_{datetime.utcnow().strftime('%Y%m%d')}_{uuid.uuid4().hex[:8]}"

    if req.mock:
        # 兼容 v1.0 mock：返回内置样例
        cases = [
            {
                "id": 1, "module": "登录", "title": "正常登录",
                "precondition": "用户已注册",
                "steps": ["1. 输入手机号", "2. 输入验证码", "3. 点击登录"],
                "expected": "登录成功",
                "priority": "P0", "type": "功能",
            }
        ]
        return GenerateResponse(
            id=history_id, requirement=req.requirement, cases=cases,
            citations=None,
            created_at=datetime.utcnow().isoformat() + "Z",
        )

    # 检索 + LLM
    citations_raw: List[dict] = []
    if req.use_kb:
        citations_raw = _retrieve(
            req.requirement, settings.MILVUS_TOP_K, settings.MILVUS_SCORE_THRESHOLD
        )
    citations_payload = [
        {
            "chunk_id": h["chunk_id"], "doc_id": h["doc_id"],
            "filename": (h.get("metadata") or {}).get("filename", ""),
            "chunk_idx": h["chunk_idx"], "score": round(h["score"], 4),
            "text": h["text"][:300],
        } for h in citations_raw
    ]

    out = _call_llm(req.requirement, citations_raw, [], req.granularity)
    raw_cases = out.get("test_cases") or []
    # 补 id
    for i, c in enumerate(raw_cases, 1):
        c.setdefault("id", i)
    cases: List[dict] = [c for c in raw_cases if isinstance(c, dict) and c.get("title")]

    # 落库
    h = History(
        id=history_id, requirement=req.requirement,
        granularity=req.granularity, cases_json=json.dumps(cases, ensure_ascii=False),
        case_count=len(cases),
    )
    db.add(h)
    db.commit()

    return GenerateResponse(
        id=history_id, requirement=req.requirement, cases=cases,
        citations=citations_payload or None,
        created_at=datetime.utcnow().isoformat() + "Z",
    )


# ===== 兼容 v1.0：/api/history =====

@router.get("/history")
def list_history(page: int = 1, page_size: int = 20, keyword: str = None, db: Session = Depends(get_db)):
    from sqlalchemy import select
    stmt = select(History).order_by(History.created_at.desc())
    if keyword:
        stmt = stmt.where(History.requirement.contains(keyword))
    total = len(db.execute(stmt).scalars().all())
    rows = db.execute(stmt.offset((page - 1) * page_size).limit(page_size)).scalars().all()
    items = [
        {
            "id": r.id, "requirement": r.requirement[:60],
            "case_count": r.case_count, "created_at": r.created_at,
        } for r in rows
    ]
    return {"total": total, "page": page, "page_size": page_size, "items": items}


@router.get("/history/{hid}")
def get_history(hid: str, db: Session = Depends(get_db)):
    h = db.get(History, hid)
    if not h:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "历史不存在"})
    return {
        "id": h.id, "requirement": h.requirement, "granularity": h.granularity,
        "cases": json.loads(h.cases_json), "case_count": h.case_count,
        "created_at": h.created_at,
    }


@router.delete("/history/{hid}")
def del_history(hid: str, db: Session = Depends(get_db)):
    h = db.get(History, hid)
    if not h:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "历史不存在"})
    db.delete(h)
    db.commit()
    return {"deleted": True, "id": hid}
