import sys
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import asyncio
from sqlalchemy import text
from backend.app.database.session import engine, init_db

async def measure():
    try:
        await init_db()
        async with engine.connect() as conn:
            dialect = engine.dialect.name
            print(f"--- Database Engine: {dialect} ---")
            if dialect == "postgresql":
                res_total = await conn.execute(text("SELECT pg_total_relation_size('chats')"))
                total_bytes = res_total.scalar() or 0
                print(f"pg_total_relation_size('chats'): {total_bytes} bytes ({total_bytes / (1024*1024):.2f} MB)")

                query = text("""
                    SELECT 
                        id, 
                        pg_column_size(raw_text) as raw_sz, 
                        pg_column_size(chunks_json) as chunks_sz, 
                        pg_column_size(table_data_json) as table_sz
                    FROM chats 
                    ORDER BY 2 DESC NULLS LAST 
                    LIMIT 10
                """)
                res_cols = await conn.execute(query)
                rows = res_cols.fetchall()
                print(f"Top 10 rows by raw_text size:")
                if not rows:
                    print("  (Table 'chats' is currently empty or has no rows)")
                for r in rows:
                    print(f"  ID: {r[0]} | raw_text: {r[1]} bytes | chunks_json: {r[2]} bytes | table_data_json: {r[3]} bytes")
    except Exception as e:
        print(f"Postgres connection unavailable ({e}).")
        # Run on local SQLite test database
        from sqlalchemy.ext.asyncio import create_async_engine
        test_db = os.path.abspath(os.path.join(os.path.dirname(__file__), "test_docent_suite.db"))
        sqlite_url = f"sqlite+aiosqlite:///{test_db.replace(os.sep, '/')}"
        print(f"--- Running measurement on SQLite ({sqlite_url}) ---")
        sqlite_engine = create_async_engine(sqlite_url)
        async with sqlite_engine.connect() as conn:
            res = await conn.execute(text("SELECT id, length(raw_text), length(chunks_json), length(table_data_json) FROM chats LIMIT 10"))
            rows = res.fetchall()
            print("SQLite rows:")
            if not rows:
                print("  (Table 'chats' is currently empty)")
            for r in rows:
                print(f"  ID: {r[0]} | raw_text: {r[1]} chars | chunks_json: {r[2]} chars | table_data_json: {r[3]} chars")

if __name__ == "__main__":
    asyncio.run(measure())
