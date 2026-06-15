"""Git 仓库管理服务。

职责：
1. 管理多个 Git 仓库的配置（增删改查）
2. 执行 git clone / git pull
3. 对比两个 commit 之间的 diff
4. 分类变更文件（前端 / 后端）
"""
from __future__ import annotations

import logging
import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from git import Diff, GitCommandError, InvalidGitRepositoryError, Repo

from app.config import get_settings

logger = logging.getLogger(__name__)

# 前端/后端路径识别规则
_FRONTEND_PATTERNS = [re.compile(r"^frontend/"), re.compile(r"^frontend\\")]
_BACKEND_PATTERNS = [re.compile(r"^backend/"), re.compile(r"^backend\\")]


@dataclass
class RepoConfig:
    """Git 仓库配置。"""
    id: str
    name: str
    url: str
    branch: str = "main"
    local_path: str = ""
    username: str = ""
    password: str = ""
    last_commit: str = ""
    created_at: str = ""
    updated_at: str = ""


@dataclass
class DiffFile:
    """单个文件的 diff 信息。"""
    path: str                # 文件路径
    change_type: str         # A=新增, M=修改, D=删除, R=重命名
    diff_text: str           # unified diff 文本
    is_frontend: bool = False
    is_backend: bool = False


@dataclass
class DiffResult:
    """两次 commit 之间的 diff 结果。"""
    repo_id: str
    repo_name: str
    from_commit: str
    to_commit: str
    files: List[DiffFile] = field(default_factory=list)
    frontend_files: List[DiffFile] = field(default_factory=list)
    backend_files: List[DiffFile] = field(default_factory=list)
    created_at: str = ""

    @property
    def change_type(self) -> str:
        if self.frontend_files and self.backend_files:
            return "both"
        if self.frontend_files:
            return "frontend"
        if self.backend_files:
            return "backend"
        return "none"


# ---------- 工具 ----------


def _classify_path(path: str) -> Tuple[bool, bool]:
    """判断文件路径属于前端还是后端。"""
    is_frontend = any(p.match(path) for p in _FRONTEND_PATTERNS)
    is_backend = any(p.match(path) for p in _BACKEND_PATTERNS)
    return is_frontend, is_backend


def _build_remote_url(url: str, username: str, password: str) -> str:
    """将用户名密码嵌入 remote URL（HTTPS 方式）。"""
    if not username or not password:
        return url
    # https://user:pass@github.com/...
    if url.startswith("https://"):
        return url.replace("https://", f"https://{username}:{password}@", 1)
    if url.startswith("http://"):
        return url.replace("http://", f"http://{username}:{password}@", 1)
    return url


def _gen_repo_id(name: str) -> str:
    ts = datetime.utcnow().strftime("%Y%m%d")
    import uuid
    return f"repo_{ts}_{uuid.uuid4().hex[:6]}"


# ---------- Git 操作 ----------


class GitService:
    """Git 仓库操作服务。"""

    def __init__(self, base_dir: str = "") -> None:
        s = get_settings()
        self._base_dir = Path(base_dir or os.path.join(s.UPLOAD_DIR, "..", "repos")).resolve()
        self._base_dir.mkdir(parents=True, exist_ok=True)

    @property
    def base_dir(self) -> Path:
        return self._base_dir

    # ---- 仓库生命周期 ----

    def clone(self, config: RepoConfig) -> str:
        """克隆仓库到本地。返回本地路径。"""
        local_path = self._base_dir / config.id
        remote_url = _build_remote_url(config.url, config.username, config.password)

        # 如果目录已存在，先尝试用 git pull 更新，避免 Windows 文件锁问题
        if local_path.exists() and (local_path / ".git").exists():
            logger.info("Repo already exists, pulling instead: %s", config.name)
            try:
                repo = Repo(str(local_path))
                if config.username and config.password:
                    repo.remotes.origin.set_url(remote_url)
                repo.remotes.origin.pull(config.branch)
                config.local_path = str(local_path)
                config.last_commit = repo.head.commit.hexsha
                logger.info("Pulled %s @ %s", config.name, config.last_commit[:12])
                return str(local_path)
            except Exception as e:
                logger.warning("Pull failed, will re-clone: %s", e)
                # 删除旧目录重新克隆
                self._force_rmtree(local_path)

        elif local_path.exists():
            # 目录存在但不是 git 仓库，删除
            self._force_rmtree(local_path)

        logger.info("Cloning %s (%s) → %s", config.name, config.url, local_path)

        try:
            # 先尝试指定分支，失败则自动检测默认分支
            try:
                repo = Repo.clone_from(
                    url=remote_url,
                    to_path=str(local_path),
                    branch=config.branch,
                    depth=50,  # shallow clone 加速
                )
            except GitCommandError:
                logger.warning(
                    "Branch '%s' not found for %s, trying default branch...",
                    config.branch, config.name,
                )
                repo = Repo.clone_from(
                    url=remote_url,
                    to_path=str(local_path),
                    depth=50,
                )
                # 更新 config 的 branch 为实际检出的分支
                config.branch = repo.active_branch.name
                logger.info("Auto-detected branch: %s", config.branch)
        except GitCommandError as e:
            raise RuntimeError(f"克隆仓库失败 [{config.name}]: {e}") from e

        config.local_path = str(local_path)
        config.last_commit = repo.head.commit.hexsha
        logger.info("Cloned %s @ %s", config.name, config.last_commit[:12])
        return str(local_path)

    @staticmethod
    def _force_rmtree(path: Path) -> None:
        """强制删除目录，处理 Windows 只读文件。"""
        def on_rm_error(func, p, exc_info):
            try:
                os.chmod(p, 0o777)
            except Exception:
                pass
            try:
                func(p)
            except Exception:
                pass  # 忽略删除失败，clone_from 会覆盖
        shutil.rmtree(str(path), onexc=on_rm_error)

    def pull(self, config: RepoConfig) -> str:
        """拉取最新代码。返回最新 commit hash。"""
        local_path = Path(config.local_path) if config.local_path else self._base_dir / config.id
        if not (local_path / ".git").exists():
            logger.info("Local repo not found, cloning instead: %s", config.name)
            return self.clone(config)

        try:
            repo = Repo(str(local_path))
        except InvalidGitRepositoryError as e:
            raise RuntimeError(f"无效的 git 仓库 [{config.name}]: {e}") from e

        # 检查 remote URL 是否包含凭证，如果 config 有凭证则更新 remote URL
        if config.username and config.password:
            remote_url = _build_remote_url(config.url, config.username, config.password)
            try:
                origin = repo.remotes.origin
                origin.set_url(remote_url)
            except Exception:
                pass

        old_commit = repo.head.commit.hexsha
        try:
            repo.remotes.origin.pull(config.branch)
        except GitCommandError as e:
            raise RuntimeError(f"拉取失败 [{config.name}]: {e}") from e

        new_commit = repo.head.commit.hexsha
        config.last_commit = new_commit
        if old_commit == new_commit:
            logger.info("No new changes for %s", config.name)
        else:
            logger.info("Pulled %s: %s..%s", config.name, old_commit[:12], new_commit[:12])
        return new_commit

    def get_current_commit(self, config: RepoConfig) -> str:
        """获取当前 HEAD commit hash。"""
        local_path = Path(config.local_path) if config.local_path else self._base_dir / config.id
        repo = Repo(str(local_path))
        return repo.head.commit.hexsha

    # ---- Diff 分析 ----

    def diff_commits(
        self,
        config: RepoConfig,
        from_commit: str,
        to_commit: str,
    ) -> DiffResult:
        """对比两个 commit 之间的差异。"""
        local_path = Path(config.local_path) if config.local_path else self._base_dir / config.id
        try:
            repo = Repo(str(local_path))
        except InvalidGitRepositoryError as e:
            raise RuntimeError(f"无效的 git 仓库 [{config.name}]: {e}") from e

        # 获取 commit 对象
        try:
            old = repo.commit(from_commit)
            new = repo.commit(to_commit)
        except ValueError as e:
            raise RuntimeError(f"无效的 commit hash: {e}") from e

        # 执行 diff
        diffs: List[Diff] = old.diff(new, create_patch=True)

        result = DiffResult(
            repo_id=config.id,
            repo_name=config.name,
            from_commit=from_commit,
            to_commit=to_commit,
            created_at=datetime.utcnow().isoformat() + "Z",
        )

        for d in diffs:
            # 取有效路径（删除时用 a_path，新增时用 b_path）
            path = d.b_path if d.b_path else d.a_path
            if not path:
                continue

            change_type = d.change_type or "M"  # A/M/D/R/T，None 时默认为 M（修改）
            # GitPython 的 d.diff 有时返回空，改用 repo.git.diff 获取
            diff_text = d.diff or ""
            if not diff_text:
                logger.debug("d.diff empty for %s, trying repo.git.diff", path)
                try:
                    diff_text = repo.git.diff(from_commit, to_commit, '--', path)
                except Exception as e:
                    logger.warning("repo.git.diff failed for %s: %s", path, e)

            is_frontend, is_backend = _classify_path(path)

            df = DiffFile(
                path=path,
                change_type=change_type,
                diff_text=diff_text,
                is_frontend=is_frontend,
                is_backend=is_backend,
            )
            result.files.append(df)
            if is_frontend:
                result.frontend_files.append(df)
            if is_backend:
                result.backend_files.append(df)

        logger.info(
            "Diff %s: %d files (%d frontend, %d backend)",
            config.name, len(result.files),
            len(result.frontend_files), len(result.backend_files),
        )
        return result

    def diff_latest(self, config: RepoConfig) -> Optional[DiffResult]:
        """拉取最新代码后，对比新旧版本差异。返回 None 表示无新变更。"""
        local_path = Path(config.local_path) if config.local_path else self._base_dir / config.id
        if not (local_path / ".git").exists():
            self.clone(config)
            return None  # 首次克隆不做 diff

        repo = Repo(str(local_path))
        old_commit = repo.head.commit.hexsha

        # 更新 remote URL（含凭证）
        if config.username and config.password:
            remote_url = _build_remote_url(config.url, config.username, config.password)
            try:
                repo.remotes.origin.set_url(remote_url)
            except Exception:
                pass

        try:
            repo.remotes.origin.pull(config.branch)
        except GitCommandError as e:
            raise RuntimeError(f"拉取失败 [{config.name}]: {e}") from e

        new_commit = repo.head.commit.hexsha
        config.last_commit = new_commit

        if old_commit == new_commit:
            logger.info("No new changes for %s", config.name)
            return None

        return self.diff_commits(config, old_commit, new_commit)

    # ---- 文件读取 ----

    def read_file(self, config: RepoConfig, file_path: str) -> str:
        """读取仓库中某个文件的当前内容。"""
        local_path = Path(config.local_path) if config.local_path else self._base_dir / config.id
        full = local_path / file_path
        if not full.exists():
            return ""
        try:
            return full.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return ""

    def list_files(self, config: RepoConfig, prefix: str = "") -> List[str]:
        """列出仓库中的文件（可选前缀过滤）。"""
        local_path = Path(config.local_path) if config.local_path else self._base_dir / config.id
        base = local_path / prefix if prefix else local_path
        if not base.exists():
            return []
        result = []
        for p in base.rglob("*"):
            if p.is_file() and ".git" not in p.parts:
                result.append(str(p.relative_to(local_path)))
        return sorted(result)


# ---- 单例 ----

_git_service: Optional[GitService] = None


def get_git_service() -> GitService:
    global _git_service
    if _git_service is None:
        _git_service = GitService()
    return _git_service
