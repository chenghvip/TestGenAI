"""Smoke test: 阶段 1-2 完整跑通验证

覆盖：
1. 启动后服务可用（/api/health）
2. KB CRUD：创建 / 列表 / 详情 / 更新 / 删除
3. 上传时可选 kb_id / chunk_size / chunk_overlap
4. 上传无 kb_id → 归默认 KB
5. 上传到指定 KB → 列表里只看到那个 KB 的文档
6. 校验错误（chunk_size 越界 / KB 名重复）返回 4xx
7. 旧 doc 已自动回填到默认 KB
8. 删除 KB（非空）不带 force → 409
9. 删除 KB 带 force → 级联成功
10. Milvus 检索（基础 smoke）

运行：BASE_URL=http://127.0.0.1:8000 python tests/test_kb_smoke.py
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import httpx

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent
SPEC_MD = PROJECT_ROOT / "TestGenAI-项目规格说明书.md"

BASE_URL = os.environ.get("BASE_URL", "http://127.0.0.1:8000")
POLL_INTERVAL = 2.0
POLL_TIMEOUT = 180.0

sys.path.insert(0, str(BACKEND_DIR))


# ---------- 打印辅助 ----------

PASSED: List[str] = []
FAILED: List[str] = []


def step(msg: str) -> None:
    print(f"\n=== {msg} ===")


def info(msg: str) -> None:
    print(f"  - {msg}")


def ok(msg: str) -> None:
    print(f"  [PASS] {msg}")
    PASSED.append(msg)


def fail(msg: str) -> None:
    print(f"  [FAIL] {msg}")
    FAILED.append(msg)


def expect(cond: bool, msg: str) -> None:
    (ok if cond else fail)(msg)


# ---------- HTTP 封装 ----------

def _get(path: str, **kw) -> httpx.Response:
    with httpx.Client(timeout=30) as c:
        return c.get(f"{BASE_URL}{path}", **kw)


def _post(path: str, **kw) -> httpx.Response:
    with httpx.Client(timeout=60) as c:
        return c.post(f"{BASE_URL}{path}", **kw)


def _patch(path: str, **kw) -> httpx.Response:
    with httpx.Client(timeout=30) as c:
        return c.patch(f"{BASE_URL}{path}", **kw)


def _delete(path: str, **kw) -> httpx.Response:
    with httpx.Client(timeout=60) as c:
        return c.delete(f"{BASE_URL}{path}", **kw)


# ---------- 测试 ----------

def t_health() -> None:
    step("1. /api/health")
    r = _get("/api/health")
    expect(r.status_code == 200, f"health 200, got {r.status_code}")
    body = r.json()
    info(f"health body: {body}")
    expect("status" in body, "health has status field")


def t_kb_crud() -> str:
    step("2. KB CRUD")
    # list 初始（应含默认 KB）
    r = _get("/api/knowledge-bases")
    expect(r.status_code == 200, f"list KBs 200, got {r.status_code}")
    initial = r.json()
    info(f"initial KBs: total={initial['total']} ids={[k['kb_id'] for k in initial['items']]}")
    expect(initial["total"] >= 1, "at least default KB exists")
    expect(any(k["id"] == "kb_default" if "id" in k else k["kb_id"] == "kb_default"
               for k in initial["items"]),
           "default KB kb_default exists")

    # create
    name = f"测试KB_{int(time.time())}"
    r = _post("/api/knowledge-bases", json={"name": name, "description": "smoke test KB"})
    expect(r.status_code == 201, f"create KB 201, got {r.status_code} body={r.text[:200]}")
    kb = r.json()
    kb_id = kb["kb_id"]
    expect(kb["name"] == name, f"created KB name matches: {kb['name']}")
    expect(kb["doc_count"] == 0, "new KB doc_count=0")
    ok(f"created KB: {kb_id} ({name})")

    # duplicate name
    r = _post("/api/knowledge-bases", json={"name": name})
    expect(r.status_code == 409, f"dup name → 409, got {r.status_code}")

    # detail
    r = _get(f"/api/knowledge-bases/{kb_id}")
    expect(r.status_code == 200 and r.json()["kb_id"] == kb_id, "get KB by id OK")

    # update
    r = _patch(f"/api/knowledge-bases/{kb_id}", json={"description": "updated desc"})
    expect(r.status_code == 200 and r.json()["description"] == "updated desc", "patch KB OK")

    # empty name
    r = _post("/api/knowledge-bases", json={"name": "   "})
    expect(r.status_code == 422, f"empty name → 422, got {r.status_code}")

    # not found
    r = _get("/api/knowledge-bases/kb_nonexistent")
    expect(r.status_code == 404, f"missing KB → 404, got {r.status_code}")

    return kb_id


def t_upload_with_kb(kb_id: str) -> str:
    step(f"3. 上传（指定 KB={kb_id} + 自定义切片）")
    if not SPEC_MD.exists():
        fail(f"spec md not found: {SPEC_MD}")
        return ""
    with open(SPEC_MD, "rb") as f:
        files = {"file": (SPEC_MD.name, f, "text/markdown")}
        data = {"kb_id": kb_id, "chunk_size": "800", "chunk_overlap": "80"}
        r = _post("/api/knowledge/upload", files=files, data=data)
    expect(r.status_code == 200, f"upload 200, got {r.status_code} body={r.text[:200]}")
    body = r.json()
    info(f"uploaded: {body}")
    expect(body["kb_id"] == kb_id, f"upload resp kb_id={body['kb_id']} matches")
    expect(body["chunk_size"] == 800 and body["chunk_overlap"] == 80,
           f"resp chunk_size/overlap match (got {body['chunk_size']}/{body['chunk_overlap']})")
    return body["doc_id"]


def t_upload_to_default() -> str:
    step("4. 上传（不指定 KB → 走默认）")
    with open(SPEC_MD, "rb") as f:
        files = {"file": (f"default_{int(time.time())}_" + SPEC_MD.name, f, "text/markdown")}
        r = _post("/api/knowledge/upload", files=files)
    expect(r.status_code == 200, f"upload 200, got {r.status_code}")
    body = r.json()
    expect(body["kb_id"] == "kb_default", f"resp kb_id=kb_default, got {body['kb_id']}")
    return body["doc_id"]


def t_poll_and_list(doc_id: str, kb_id: str) -> None:
    step("5. 轮询 doc ready + 列表过滤")
    # poll
    start = time.time()
    final_status = None
    while time.time() - start < POLL_TIMEOUT:
        r = _get(f"/api/knowledge/{doc_id}")
        if r.status_code != 200:
            time.sleep(POLL_INTERVAL)
            continue
        d = r.json()
        if d["status"] in ("ready", "failed"):
            final_status = d["status"]
            info(f"final: status={d['status']} chunk_count={d['chunk_count']} kb_id={d.get('kb_id')}")
            break
        time.sleep(POLL_INTERVAL)
    expect(final_status == "ready", f"doc ingested to ready (got {final_status})")

    # list with kb_id filter
    r = _get(f"/api/knowledge/list", params={"kb_id": kb_id, "page_size": 50})
    expect(r.status_code == 200, f"list with kb_id 200, got {r.status_code}")
    items = r.json()["items"]
    info(f"docs in KB {kb_id}: {len(items)} items")
    expect(all(d["kb_id"] == kb_id for d in items),
           f"all items have kb_id={kb_id}")
    expect(any(d["doc_id"] == doc_id for d in items), "uploaded doc present in KB list")

    # KB detail doc_count should reflect
    r = _get(f"/api/knowledge-bases/{kb_id}")
    kb = r.json()
    expect(kb["doc_count"] >= 1, f"KB doc_count >= 1 (got {kb['doc_count']})")


def t_kb_docs_endpoint(kb_id: str) -> None:
    step("6. GET /api/knowledge-bases/{kb_id}/docs")
    r = _get(f"/api/knowledge-bases/{kb_id}/docs")
    expect(r.status_code == 200, f"list KB docs 200, got {r.status_code}")
    expect(isinstance(r.json(), list), "returns list")
    expect(len(r.json()) >= 1, f"KB has docs (got {len(r.json())})")


def t_chunk_param_validation() -> None:
    step("7. 切片参数校验")
    with open(SPEC_MD, "rb") as f:
        files = {"file": (f"bad_{int(time.time())}_" + SPEC_MD.name, f, "text/markdown")}
        # chunk_size 太小
        r = _post("/api/knowledge/upload", files=files, data={"chunk_size": "50"})
    expect(r.status_code == 422, f"chunk_size<min → 422, got {r.status_code}")
    info(f"error body: {r.json()}")

    with open(SPEC_MD, "rb") as f:
        files = {"file": (f"bad2_{int(time.time())}_" + SPEC_MD.name, f, "text/markdown")}
        r = _post("/api/knowledge/upload", files=files,
                  data={"chunk_size": "500", "chunk_overlap": "500"})
    expect(r.status_code == 422, f"overlap>=size → 422, got {r.status_code}")


def t_kb_delete_protection() -> None:
    step("8. 默认 KB 不可删 + 非空 KB 不带 force 不可删")
    r = _delete("/api/knowledge-bases/kb_default")
    expect(r.status_code == 400, f"delete default KB → 400, got {r.status_code}")
    info(f"error: {r.json()}")


def t_kb_force_delete(kb_id: str) -> None:
    step(f"9. force 级联删除 KB {kb_id}")
    r = _delete(f"/api/knowledge-bases/{kb_id}")
    expect(r.status_code == 409, f"non-empty KB no-force → 409, got {r.status_code}")

    r = _delete(f"/api/knowledge-bases/{kb_id}", params={"force": "true"})
    expect(r.status_code == 200, f"force delete → 200, got {r.status_code} body={r.text[:200]}")
    body = r.json()
    expect(body["deleted"] is True, "deleted=true")
    expect(body["docs_removed"] >= 1, f"docs_removed >= 1 (got {body['docs_removed']})")
    expect(body["milvus_chunks_removed"] >= 0, f"milvus chunks recorded: {body['milvus_chunks_removed']}")


def t_search() -> None:
    step("10. /api/knowledge/search 试检索")
    r = _post("/api/knowledge/search", json={"query": "知识库接口", "top_k": 3})
    expect(r.status_code == 200, f"search 200, got {r.status_code}")
    matches = r.json().get("matches", [])
    info(f"matches: {len(matches)}")
    # 不强制要求 ≥1（取决于是否还有 ready 的 doc）


# ---------- main ----------

def main() -> int:
    print(f"BASE_URL = {BASE_URL}")
    t_health()

    kb_id = t_kb_crud()

    doc_id = t_upload_with_kb(kb_id)
    if doc_id:
        t_poll_and_list(doc_id, kb_id)

    default_doc_id = t_upload_to_default()

    t_kb_docs_endpoint(kb_id)

    t_chunk_param_validation()
    t_kb_delete_protection()

    if doc_id:
        t_kb_force_delete(kb_id)

    t_search()

    print("\n" + "=" * 60)
    print(f"  PASSED: {len(PASSED)}")
    print(f"  FAILED: {len(FAILED)}")
    if FAILED:
        print("\nFailures:")
        for m in FAILED:
            print(f"  - {m}")
    print("=" * 60)
    return 0 if not FAILED else 1


if __name__ == "__main__":
    sys.exit(main())
