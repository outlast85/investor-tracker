"""Test: search via the web_search module (3 queries)."""
import asyncio
from linkedin.web_search import web_search, generate_web_queries
from core.config import load_config

async def main():
    config = load_config()
    queries = generate_web_queries(config)

    for query in queries[:3]:
        print(f"\nQuery: {query}")
        results = await web_search(query)
        print(f"  => {len(results)} profiles ({sum(1 for r in results if r.get('is_new'))} new)")

    import sqlite3
    conn = sqlite3.connect('investor_tracker.db')
    conn.row_factory = sqlite3.Row
    rows = conn.execute('SELECT id, full_name, headline, linkedin_url FROM investors ORDER BY id').fetchall()
    print(f"\n=== Total in DB: {len(rows)} ===")
    for r in rows:
        print(f"  #{r['id']} | {r['full_name']} | {(r['headline'] or '')[:50]}")
    conn.close()

asyncio.run(main())
