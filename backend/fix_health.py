"""Fix health.py - add timeout to Milvus check."""
import pathlib

p = pathlib.Path(r'E:\01_Projects\TestGenAI_V1.3\backend\app\api\health.py')
text = p.read_text(encoding='utf-8')

old = '''    try:
        store = get_milvus_store()
        milvus_status = "ok"
        rows = store.count()
    except MilvusError as e:
        milvus_status = f"error: {e}"'''

new = '''    try:
        store = get_milvus_store()
        store.connect(timeout=3)
        milvus_status = "ok"
        rows = store.count()
    except MilvusError as e:
        milvus_status = f"error: {e}"
    except Exception as e:
        milvus_status = f"error: {e}"'''

if old in text:
    text = text.replace(old, new)
    p.write_text(text, encoding='utf-8')
    print('Fixed health.py')
else:
    print('Not found')
