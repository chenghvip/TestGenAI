"""SQLite 引擎 + Session 工厂。

应用启动时调用 `init_db()` 建表。
"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    """SQLAlchemy 2.x 风格基类。"""
    pass


_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def _build_engine() -> Engine:
    settings = get_settings()
    url = settings.DATABASE_URL
    connect_args: dict = {}
    if url.startswith("sqlite"):
        # SQLite 单文件：允许多线程 + 跨连接可见
        connect_args["check_same_thread"] = False
        # 解析出文件路径，确保父目录存在
        if "/" in url.replace("sqlite:///", ""):
            db_path = Path(url.replace("sqlite:///", ""))
            db_path.parent.mkdir(parents=True, exist_ok=True)
    return create_engine(url, future=True, connect_args=connect_args, echo=False)


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = _build_engine()
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(
            bind=get_engine(),
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
            class_=Session,
        )
    return _SessionLocal


def init_db() -> None:
    """建表（首次启动时调用）。"""
    # 触发模型注册
    from app.db import models  # noqa: F401

    Base.metadata.create_all(bind=get_engine())


@contextmanager
def session_scope() -> Iterator[Session]:
    """事务性 Session 上下文：with session_scope() as s: ... 自动 commit/rollback。"""
    session = get_session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db() -> Iterator[Session]:
    """FastAPI Depends 注入器。"""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()
