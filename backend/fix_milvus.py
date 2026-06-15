"""Fix milvus_client.py - add timeout and lazy connect."""
import pathlib

p = pathlib.Path(r'E:\01_Projects\TestGenAI_V1.3\backend\app\services\milvus_client.py')
text = p.read_text(encoding='utf-8')

# 1. Add timeout to connect()
old = '''    def connect(self) -> None:
        """建立 Milvus 连接。"""
        uri = f"http://{self._host}:{self._port}"
        # 2.x SDK: MilvusClient 直接接 uri
        kwargs: Dict[str, Any] = {"uri": uri, "db_name": self._db_name}
        if self._user:
            kwargs["user"] = self._user
            kwargs["password"] = self._password
        try:
            self._client = MilvusClient(**kwargs)
            logger.info("Milvus connected: %s, db=%s", uri, self._db_name)
        except Exception as e:
            raise MilvusError(f"Milvus connect failed: {e}") from e'''

new = '''    def connect(self, timeout: int = 10) -> None:
        """建立 Milvus 连接。"""
        uri = f"http://{self._host}:{self._port}"
        # 2.x SDK: MilvusClient 直接接 uri
        kwargs: Dict[str, Any] = {"uri": uri, "db_name": self._db_name, "timeout": timeout}
        if self._user:
            kwargs["user"] = self._user
            kwargs["password"] = self._password
        try:
            self._client = MilvusClient(**kwargs)
            logger.info("Milvus connected: %s, db=%s", uri, self._db_name)
        except Exception as e:
            raise MilvusError(f"Milvus connect failed: {e}") from e'''

if old in text:
    text = text.replace(old, new)
    print('Fixed connect() timeout')
else:
    print('connect() not found')

# 2. Make get_milvus_store() lazy - don't call connect() at import time
old2 = '''@lru_cache(maxsize=1)
def get_milvus_store() -> MilvusStore:
    """全局单例。"""
    s = get_settings()
    store = MilvusStore(
        host=s.MILVUS_HOST,
        port=s.MILVUS_PORT,
        user=s.MILVUS_USER,
        password=s.MILVUS_PASSWORD,
        db_name=s.MILVUS_DB_NAME,
        collection=s.MILVUS_COLLECTION,
        dim=s.EMBEDDING_DIM,
    )
    store.connect()
    store.ensure_collection()
    return store'''

new2 = '''@lru_cache(maxsize=1)
def get_milvus_store() -> MilvusStore:
    """全局单例（延迟连接）。"""
    s = get_settings()
    store = MilvusStore(
        host=s.MILVUS_HOST,
        port=s.MILVUS_PORT,
        user=s.MILVUS_USER,
        password=s.MILVUS_PASSWORD,
        db_name=s.MILVUS_DB_NAME,
        collection=s.MILVUS_COLLECTION,
        dim=s.EMBEDDING_DIM,
    )
    # 不再在获取单例时立即连接，首次使用时才连接
    return store'''

if old2 in text:
    text = text.replace(old2, new2)
    print('Fixed get_milvus_store() lazy init')
else:
    print('get_milvus_store() not found')

p.write_text(text, encoding='utf-8')
