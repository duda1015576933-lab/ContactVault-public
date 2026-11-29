import sys, time, sqlite3, os
sys.path.insert(0, "backend")
from app import db
from app.extract import factory, pipeline
from app.extract.provider import SYSTEM_PROMPT, parse_items

cid = 62
with db.connect() as conn:
    provider = factory.build_provider(conn)
    rows = [{"id": m.id, "ts": m.ts, "sender": m.sender, "text": m.text}
            for m in reversed(__import__("app.repo.messages", fromlist=["x"]).list_messages(conn, cid, limit=2000))]
chunks = pipeline.build_chunks(rows)
print("rows", len(rows), "chunks", len(chunks), "chars/chunk", [sum(len(r["text"]) for r in c) for c in chunks[:5]])
chunk = chunks[0]
print("--- sample of chunk 0 ---")
print(pipeline._render(chunk)[:600].replace("\n", " | "))
t0 = time.time()
raw = provider.complete(SYSTEM_PROMPT, pipeline._render(chunk))
dt = time.time() - t0
print(f"--- elapsed {dt:.1f}s, raw len {len(raw)} ---")
items = parse_items(raw)
valid = pipeline._validate(items, chunk)
print("items", len(items), "valid", len(valid))
for f in valid:
    print(f"[{f['field']}] {f['value']} | conf {f['confidence']} | quote: {f['quote'][:60]}")
