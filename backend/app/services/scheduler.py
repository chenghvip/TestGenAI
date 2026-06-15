"""定时拉取 Git 仓库差异的后台任务。

使用 APScheduler 在 FastAPI 生命周期内运行定时任务：
- 每隔 N 分钟（默认 30）自动拉取所有已配置仓库的最新代码
- 拉取到差异后，可选触发索引更新和变更通知
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select

from app.config import get_settings

logger = logging.getLogger(__name__)

_scheduler: Optional[AsyncIOScheduler] = None


async def _pull_all_repos() -> None:
    """拉取所有仓库的最新代码。"""
    from app.db.database import session_scope
    from app.db.models import GitRepo
    from app.services.git_service import get_git_service

    git = get_git_service()
    with session_scope() as db:
        repos = db.execute(
            select(GitRepo).where(GitRepo.local_path != "")
        ).scalars().all()

    if not repos:
        return

    logger.info("Periodic pull: checking %d repos...", len(repos))
    for repo in repos:
        try:
            config = _config_from_db(repo)
            result = git.diff_latest(config)
            if result is not None:
                logger.info(
                    "Periodic pull %s: %d files changed (%s)",
                    repo.name, len(result.files), result.change_type,
                )
                # 更新 last_commit
                with session_scope() as db:
                    r = db.get(GitRepo, repo.id)
                    if r:
                        r.last_commit = config.last_commit
                        db.commit()
            else:
                logger.debug("Periodic pull %s: no changes", repo.name)
        except Exception as e:  # noqa: BLE001
            logger.error("Periodic pull %s failed: %s", repo.name, e)


def _config_from_db(r):
    from app.services.git_service import RepoConfig
    return RepoConfig(
        id=r.id, name=r.name, url=r.url, branch=r.branch,
        local_path=r.local_path, username=r.username or "",
        password=r.password or "", last_commit=r.last_commit or "",
    )


def start_scheduler() -> None:
    """启动定时任务调度器。"""
    global _scheduler
    if _scheduler is not None:
        return

    settings = get_settings()
    interval = getattr(settings, 'GIT_PULL_INTERVAL_MINUTES', 30)

    _scheduler = AsyncIOScheduler()
    _scheduler.add_job(
        _pull_all_repos,
        trigger=IntervalTrigger(minutes=interval),
        id='periodic_git_pull',
        name='Periodic Git Pull',
        next_run_time=datetime.utcnow(),  # 启动后立即执行一次
    )
    _scheduler.start()
    logger.info("Git pull scheduler started (interval=%d min)", interval)


def stop_scheduler() -> None:
    """停止定时任务调度器。"""
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
        logger.info("Git pull scheduler stopped")
