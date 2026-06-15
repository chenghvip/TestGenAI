"""/api/git-repos/* 仓库管理接口。"""
from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import ErrorResponse
from app.config import get_settings
from app.db.database import get_db, session_scope
from app.db.models import GitRepo
from app.services.git_service import (
    DiffResult,
    RepoConfig,
    get_git_service,
)
from app.services.code_indexer import get_code_indexer

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/git-repos", tags=["git-repos"])

# ===== 代码变更缓存（供智能对话引用）=====

_repo_diff_cache: dict[str, dict] = {}  # repo_id → { diff_text, from_commit, to_commit, files }


def cache_repo_diff(repo_id: str, diff_result: DiffResult) -> None:
    """缓存仓库的最新 diff 结果，供智能对话引用。"""
    files = []
    for f in diff_result.files:
        files.append({
            "path": f.path,
            "change_type": f.change_type,
            "diff_text": f.diff_text[:2000],
        })
    _repo_diff_cache[repo_id] = {
        "diff_text": "\n\n".join(
            f"文件: {f.path} ({f.change_type})\n{f.diff_text[:2000]}"
            for f in diff_result.files
        ),
        "from_commit": diff_result.from_commit,
        "to_commit": diff_result.to_commit,
        "files": files,
    }


def get_cached_repo_diff(repo_id: str) -> dict | None:
    """获取缓存的仓库 diff 信息。"""
    return _repo_diff_cache.get(repo_id)


def clear_repo_diff_cache(repo_id: str) -> None:
    """清除缓存（删除仓库时调用）。"""
    _repo_diff_cache.pop(repo_id, None)


# ===== 请求/响应 =====


class GitRepoCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100, description="仓库别名")
    url: str = Field(..., min_length=1, max_length=500, description="Git 仓库 URL")
    branch: str = Field("main", max_length=100, description="分支名")
    username: str = Field("", max_length=100, description="用户名（可选）")
    password: str = Field("", max_length=200, description="密码/Token（可选）")


class GitRepoUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    url: Optional[str] = Field(default=None, min_length=1, max_length=500)
    branch: Optional[str] = Field(default=None, max_length=100)
    username: Optional[str] = Field(default=None, max_length=100)
    password: Optional[str] = Field(default=None, max_length=200)


class GitRepoItem(BaseModel):
    id: str
    name: str
    url: str
    branch: str
    local_path: str
    last_commit: str
    created_at: datetime
    updated_at: datetime


class GitRepoListResponse(BaseModel):
    total: int
    items: List[GitRepoItem]


class PullResponse(BaseModel):
    repo_id: str
    repo_name: str
    old_commit: str
    new_commit: str
    changed: bool
    diff: Optional[dict] = None


class DiffFileItem(BaseModel):
    path: str
    change_type: str
    is_frontend: bool
    is_backend: bool
    diff_text: str = ""


class DiffDetailResponse(BaseModel):
    repo_id: str
    repo_name: str
    from_commit: str
    to_commit: str
    change_type: str
    total_files: int
    frontend_files: List[DiffFileItem]
    backend_files: List[DiffFileItem]
    all_files: List[DiffFileItem] = []


class IndexResponse(BaseModel):
    repo_id: str
    repo_name: str
    stats: dict


class SearchCodeRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    top_k: int = Field(10, ge=1, le=50)
    repo_id: str = ""


class SearchCodeHit(BaseModel):
    chunk_id: int
    repo_id: str
    file_path: str
    symbol: str
    chunk_type: str
    language: str
    start_line: int
    end_line: int
    text: str
    score: float
    metadata: dict


class SearchCodeResponse(BaseModel):
    total: int
    hits: List[SearchCodeHit]


# ===== 工具 =====


def _gen_id() -> str:
    return f"repo_{datetime.utcnow().strftime('%Y%m%d')}_{uuid.uuid4().hex[:8]}"


def _to_item(r: GitRepo) -> GitRepoItem:
    return GitRepoItem(
        id=r.id, name=r.name, url=r.url, branch=r.branch,
        local_path=r.local_path, last_commit=r.last_commit or "",
        created_at=r.created_at, updated_at=r.updated_at,
    )


def _config_from_db(r: GitRepo) -> RepoConfig:
    return RepoConfig(
        id=r.id, name=r.name, url=r.url, branch=r.branch,
        local_path=r.local_path, username=r.username or "",
        password=r.password or "", last_commit=r.last_commit or "",
    )


# ===== CRUD =====


@router.get("", response_model=GitRepoListResponse)
def list_repos(db: Session = Depends(get_db)) -> GitRepoListResponse:
    items = db.execute(select(GitRepo).order_by(GitRepo.created_at.desc())).scalars().all()
    return GitRepoListResponse(total=len(items), items=[_to_item(r) for r in items])


@router.post("", response_model=GitRepoItem, status_code=201)
def create_repo(req: GitRepoCreate, db: Session = Depends(get_db)) -> GitRepoItem:
    repo = GitRepo(
        id=_gen_id(),
        name=req.name,
        url=req.url,
        branch=req.branch,
        username=req.username,
        password=req.password,
        local_path="",
        last_commit="",
    )
    db.add(repo)
    db.commit()
    db.refresh(repo)
    return _to_item(repo)


@router.get("/{repo_id}", response_model=GitRepoItem)
def get_repo(repo_id: str, db: Session = Depends(get_db)) -> GitRepoItem:
    r = db.get(GitRepo, repo_id)
    if not r:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "仓库不存在"})
    return _to_item(r)


@router.patch("/{repo_id}", response_model=GitRepoItem)
def update_repo(repo_id: str, req: GitRepoUpdate, db: Session = Depends(get_db)) -> GitRepoItem:
    r = db.get(GitRepo, repo_id)
    if not r:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "仓库不存在"})
    for field_name in ("name", "url", "branch", "username", "password"):
        val = getattr(req, field_name, None)
        if val is not None:
            setattr(r, field_name, val)
    db.commit()
    db.refresh(r)
    return _to_item(r)


@router.delete("/{repo_id}")
def delete_repo(repo_id: str, db: Session = Depends(get_db)) -> dict:
    r = db.get(GitRepo, repo_id)
    if not r:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "仓库不存在"})
    db.delete(r)
    db.commit()
    # 清理本地文件
    import shutil
    from pathlib import Path
    local = Path(r.local_path) if r.local_path else get_git_service().base_dir / repo_id
    if local.exists():
        def on_rm_error(func, path, exc_info):
            os.chmod(path, 0o777)
            func(path)
        shutil.rmtree(local, onexc=on_rm_error)
    # 清理索引
    try:
        from app.services.code_indexer import get_code_indexer
        get_code_indexer().delete_by_repo(repo_id)
    except Exception:
        pass
    # 清理 diff 缓存
    clear_repo_diff_cache(repo_id)
    return {"code": "OK", "message": "已删除"}


# ===== Git 操作 =====


@router.post("/{repo_id}/clone", response_model=dict)
def clone_repo(repo_id: str, db: Session = Depends(get_db)) -> dict:
    r = db.get(GitRepo, repo_id)
    if not r:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "仓库不存在"})
    config = _config_from_db(r)
    git = get_git_service()
    try:
        local_path = git.clone(config)
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail={"code": "CLONE_ERROR", "message": str(e)}) from e
    r.local_path = local_path
    r.last_commit = config.last_commit
    db.commit()
    return {"code": "OK", "message": f"克隆成功: {local_path}", "last_commit": config.last_commit}


@router.post("/{repo_id}/pull", response_model=PullResponse)
def pull_repo(repo_id: str, db: Session = Depends(get_db)) -> PullResponse:
    r = db.get(GitRepo, repo_id)
    if not r:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "仓库不存在"})
    config = _config_from_db(r)
    git = get_git_service()

    old_commit = config.last_commit
    try:
        diff_result = git.diff_latest(config)
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail={"code": "PULL_ERROR", "message": str(e)}) from e

    r.last_commit = config.last_commit
    db.commit()

    if diff_result is None:
        return PullResponse(
            repo_id=repo_id, repo_name=r.name,
            old_commit=old_commit, new_commit=config.last_commit,
            changed=False,
        )

    # 缓存 diff 供智能对话引用
    cache_repo_diff(repo_id, diff_result)

    return PullResponse(
        repo_id=repo_id, repo_name=r.name,
        old_commit=diff_result.from_commit, new_commit=diff_result.to_commit,
        changed=True,
        diff={
            "total_files": len(diff_result.files),
            "frontend_files": len(diff_result.frontend_files),
            "backend_files": len(diff_result.backend_files),
            "change_type": diff_result.change_type,
        },
    )


@router.get("/{repo_id}/diff", response_model=DiffDetailResponse)
def get_diff(
    repo_id: str,
    from_commit: str = "",
    to_commit: str = "",
    db: Session = Depends(get_db),
) -> DiffDetailResponse:
    r = db.get(GitRepo, repo_id)
    if not r:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "仓库不存在"})
    config = _config_from_db(r)
    git = get_git_service()

    if not from_commit:
        from_commit = config.last_commit
    if not to_commit:
        to_commit = config.last_commit

    try:
        result = git.diff_commits(config, from_commit, to_commit)
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail={"code": "DIFF_ERROR", "message": str(e)}) from e

    return DiffDetailResponse(
        repo_id=repo_id,
        repo_name=r.name,
        from_commit=result.from_commit,
        to_commit=result.to_commit,
        change_type=result.change_type,
        total_files=len(result.files),
        frontend_files=[
            DiffFileItem(
                path=f.path, change_type=f.change_type,
                is_frontend=f.is_frontend, is_backend=f.is_backend,
                diff_text=f.diff_text[:2000],
            ) for f in result.frontend_files
        ],
        backend_files=[
            DiffFileItem(
                path=f.path, change_type=f.change_type,
                is_frontend=f.is_frontend, is_backend=f.is_backend,
                diff_text=f.diff_text[:2000],
            ) for f in result.backend_files
        ],
        all_files=[
            DiffFileItem(
                path=f.path, change_type=f.change_type,
                is_frontend=f.is_frontend, is_backend=f.is_backend,
                diff_text=f.diff_text[:2000],
            ) for f in result.files
        ],
    )


# ===== 代码索引 =====


@router.post("/{repo_id}/index", response_model=IndexResponse)
def index_repo(repo_id: str, db: Session = Depends(get_db)) -> IndexResponse:
    r = db.get(GitRepo, repo_id)
    if not r:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "仓库不存在"})
    config = _config_from_db(r)
    indexer = get_code_indexer()
    stats = indexer.index_repo(config)
    return IndexResponse(repo_id=repo_id, repo_name=r.name, stats=stats)


@router.delete("/{repo_id}/index")
def delete_index(repo_id: str, db: Session = Depends(get_db)) -> dict:
    r = db.get(GitRepo, repo_id)
    if not r:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "仓库不存在"})
    indexer = get_code_indexer()
    deleted = indexer.delete_by_repo(repo_id)
    return {"code": "OK", "deleted": deleted}


# ===== 代码搜索 =====


@router.post("/search-code", response_model=SearchCodeResponse)
def search_code(req: SearchCodeRequest) -> SearchCodeResponse:
    indexer = get_code_indexer()
    hits = indexer.search_code(req.query, top_k=req.top_k, repo_id=req.repo_id)
    return SearchCodeResponse(
        total=len(hits),
        hits=[SearchCodeHit(**h) for h in hits],
    )
