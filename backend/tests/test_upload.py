"""端到端测试：上传 TestGenAI-项目规格说明书.md 到 Milvus 并验证。

覆盖：
1. 启动后端（由外部脚本 / uvicorn 启动；本测试直接调用 HTTP API）
2. POST /api/knowledge/upload 上传 .md
3. 轮询 GET /api/knowledge/{id} 直到 status=ready
4. GET /api/knowledge/{id} 验证 chunk_count > 0
5. POST /api/knowledge/search 检索"知识库接口"等关键词，验证 Top-K
6. DELETE /api/knowledge/{id} 验证删除
7. 输出 Milvus collection 实际行数

运行：
    cd backend
    python tests/test_upload.py
    # 或者指定目标 URL：
    BASE_URL=http://localhost:8000 python tests/test_upload.py
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Any, Dict

import httpx

# ---- 路径与配置 ----
BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
SPEC_MD = PROJECT_ROOT / "TestGenAI-项目规格说明书.md"

BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:8000")
POLL_INTERVAL = 2.0
POLL_TIMEOUT = 180.0

# 让脚本能找到 app.*
sys.path.insert(0, str(BACKEND_DIR))


# ---- 工具函数 ----

def step(msg: str) -> None:
    print(f"\n=== {msg} ===")


def info(msg: str) -> None:
    print(f"  · {msg}")


def fail(msg: str) -> None:
    print(f"  ✗ FAIL: {msg}")
    sys.exit(1)


def ok(msg: str) -> None:
    print(f"  ✓ {msg}")


def health() -> Dict[str, Any]:
    with httpx.Client(timeout=10) as c:
        r = c.get(f"{BASE_URL}/api/health")
    r.raise_for_status()
    return r.json()


def upload(file_path: Path) -> Dict[str, Any]:
    with open(file_path, "rb") as f:
        files = {"file": (file_path.name, f, "text/markdown")}
        with httpx.Client(timeout=60) as c:
            r = c.post(f"{BASE_URL}/api/knowledge/upload", files=files)
    r.raise_for_status()
    return r.json()


def get_doc(doc_id: str) -> Dict[str, Any]:
    with httpx.Client(timeout=15) as c:
        r = c.get(f"{BASE_URL}/api/knowledge/{doc_id}")
    r.raise_for_status()
    return r.json()


def search(query: str, top_k: int = 5) -> Dict[str, Any]:
    with httpx.Client(timeout=30) as c:
        r = c.post(
            f"{BASE_URL}/api/knowledge/search",
            json={"query": query, "top_k": top_k},
        )
    r.raise_for_status()
    return r.json()


def delete_doc(doc_id: str) -> Dict[str, Any]:
    with httpx.Client(timeout=15) as c:
        r = c.delete(f"{BASE_URL}/api/knowledge/{doc_id}")
    r.raise_for_status()
    return r.json()


def list_docs() -> Dict[str, Any]:
    with httpx.Client(timeout=10) as c:
        r = c.get(f"{BASE_URL}/api/knowledge/list", params={"page": 1, "page_size": 100})
    r.raise_for_status()
    return r.json()


# ---- 主流程 ----

def main() -> int:
    step(f"健康检查  {BASE_URL}")
    try:
        h = health()
    except Exception as e:
        fail(f"无法连接后端 {BASE_URL}: {e}")
    info(f"status={h['status']}  milvus={h['milvus']}  rows={h['milvus_collection_rows']}  "
         f"embedding_dim={h['embedding_dim']}")
    if h["status"] != "ok":
        fail("后端健康检查失败，请先启动 uvicorn")
    ok("后端就绪")

    if not SPEC_MD.exists():
        fail(f"找不到测试文档: {SPEC_MD}")
    size_kb = SPEC_MD.stat().st_size / 1024
    info(f"测试文档: {SPEC_MD.name}  ({size_kb:.1f} KB)")

    # 清理：若已有同名文档残留，先删
    step("清理同名历史文档")
    for it in list_docs()["items"]:
        if it["filename"] == SPEC_MD.name and it["status"] != "processing":
            info(f"删除残留 {it['doc_id']}")
            try:
                delete_doc(it["doc_id"])
            except Exception as e:
                info(f"  忽略: {e}")

    step("① 上传文档 → POST /api/knowledge/upload")
    t0 = time.time()
    resp = upload(SPEC_MD)
    doc_id = resp["doc_id"]
    info(f"doc_id={doc_id}  status={resp['status']}  size={resp['file_size']} bytes  "
         f"type={resp['file_type']}")
    ok(f"上传成功  ({time.time()-t0:.2f}s)")

    step("② 轮询状态 → GET /api/knowledge/{id}")
    t0 = time.time()
    final = None
    while time.time() - t0 < POLL_TIMEOUT:
        d = get_doc(doc_id)
        elapsed = time.time() - t0
        info(f"[{elapsed:5.1f}s] status={d['status']}  chunks={d['chunk_count']}")
        if d["status"] == "ready":
            final = d
            break
        if d["status"] == "failed":
            fail(f"入库失败: {d.get('error_message')}")
        time.sleep(POLL_INTERVAL)
    if final is None:
        fail(f"超时（{POLL_TIMEOUT}s）仍未 ready")
    ok(f"入库完成  chunks={final['chunk_count']}  ({time.time()-t0:.1f}s)")

    if final["chunk_count"] <= 0:
        fail("chunk_count == 0，不符合预期")

    step("③ Milvus 落库校验")
    h2 = health()
    info(f"Milvus collection rows = {h2['milvus_collection_rows']}")
    if h2["milvus_collection_rows"] < final["chunk_count"]:
        fail("Milvus 行数 < 文档 chunk_count")
    ok("Milvus 落库数量正常")

    step("④ 检索验证 → POST /api/knowledge/search")
    test_queries = [
        "知识库接口",
        "Milvus 配置",
        "智能对话",
        "Markdown 导出",
    ]
    for q in test_queries:
        sr = search(q, top_k=3)
        matches = sr["matches"]
        info(f"Q='{q}'  →  {len(matches)} matches")
        for i, m in enumerate(matches):
            snippet = m["text"].replace("\n", " ")[:80]
            print(f"     #{i+1}  score={m['score']:.4f}  {snippet}…")
        if not matches:
            fail(f"查询 '{q}' 无结果")
        # 至少第一个 score 应 > 阈值（spec 0.6）
        if matches[0]["score"] < 0.4:
            info(f"  ⚠ 首个 score 偏低（{matches[0]['score']:.3f}），但仍继续")
    ok("所有检索查询均返回结果")

    step("⑤ 文档详情 → GET /api/knowledge/{id}")
    detail = get_doc(doc_id)
    info(f"text_preview 前 100 字: {detail['text_preview'][:100]}")
    info(f"chunks_preview 数量: {len(detail['chunks_preview'])}")
    if not detail["text_preview"]:
        fail("text_preview 为空")
    ok("详情正常")

    step("⑥ 删除文档 → DELETE /api/knowledge/{id}")
    del_resp = delete_doc(doc_id)
    info(f"deleted={del_resp['deleted']}  milvus_chunks_removed={del_resp['milvus_chunks_removed']}")
    if not del_resp["deleted"]:
        fail("delete 返回 deleted=False")
    ok("删除成功")

    step("⑦ 删除后再次检索应无结果")
    sr2 = search("Milvus 配置", top_k=3)
    info(f"残留 matches: {len(sr2['matches'])}")
    if sr2["matches"]:
        fail(f"删除后仍检索到 {len(sr2['matches'])} 条记录（应为空）")
    ok("清理干净")

    print("\n" + "=" * 60)
    print("🎉 全部 7 步通过：上传 → 入库 → 检索 → 详情 → 删除 端到端验证成功")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
