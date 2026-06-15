"""Fix code_indexer.py - lazy init Milvus to avoid startup crash."""
import pathlib

p = pathlib.Path(r'E:\01_Projects\TestGenAI_V1.3\backend\app\services\code_indexer.py')
text = p.read_text(encoding='utf-8')

old = '''class CodeIndexer:
    """代码索引器：将仓库代码分块并写入 Milvus。"""

    def __init__(self) -> None:
        self._embedder = get_embedding_client()
        self._store = get_milvus_store()
        self._git = get_git_service()'''

new = '''class CodeIndexer:
    """代码索引器：将仓库代码分块并写入 Milvus。"""

    def __init__(self) -> None:
        self._embedder = get_embedding_client()
        self._store = None  # lazy init
        self._git = get_git_service()

    @property
    def store(self):
        """延迟初始化 Milvus 连接，避免启动时崩溃。"""
        if self._store is None:
            try:
                self._store = get_milvus_store()
            except Exception as e:
                from app.services.milvus_client import MilvusError
                raise MilvusError(f"Milvus 连接失败: {e}") from e
        return self._store'''

if old in text:
    text = text.replace(old, new)
    p.write_text(text, encoding='utf-8')
    print('Fixed CodeIndexer.__init__')
else:
    print('Not found')
