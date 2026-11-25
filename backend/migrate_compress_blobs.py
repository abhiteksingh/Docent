import os
import sys
import asyncio
import logging
import argparse
from sqlalchemy import text
from typing import Optional, Union, Any

# Ensure root directory is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from backend.app.database.session import async_session
from backend.app.services.compression_service import compress_text, compress_json, GZIP_MAGIC

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger(__name__)

def is_already_compressed(val: Optional[Union[bytes, str]]) -> bool:
    if val is None or val == b"" or val == "":
        return True
    if isinstance(val, (bytes, memoryview)) and bytes(val).startswith(GZIP_MAGIC):
        return True
    return False

def _byte_len(val: Any) -> int:
    if val is None:
        return 0
    if isinstance(val, (bytes, memoryview)):
        return len(bytes(val))
    if isinstance(val, str):
        return len(val.encode("utf-8"))
    return len(str(val).encode("utf-8"))

async def alter_column_types_postgres(session):
    """
    Idempotently alters raw_text, chunks_json, and table_data_json to BYTEA in PostgreSQL.
    Uses information_schema checks so it is completely safe to re-run.
    """
    engine_name = session.bind.dialect.name if session.bind else ""
    if "postgres" in engine_name:
        logger.info("Verifying and migrating PostgreSQL column types to BYTEA...")
        alter_stmt = text("""
            DO $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'chats' AND column_name = 'raw_text' AND data_type != 'bytea'
                ) THEN
                    ALTER TABLE chats ALTER COLUMN raw_text TYPE BYTEA USING convert_to(raw_text::text, 'UTF8');
                END IF;
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'chats' AND column_name = 'chunks_json' AND data_type != 'bytea'
                ) THEN
                    ALTER TABLE chats ALTER COLUMN chunks_json TYPE BYTEA USING convert_to(chunks_json::text, 'UTF8');
                END IF;
                IF EXISTS (
                    SELECT 1 FROM information_schema.columns 
                    WHERE table_name = 'chats' AND column_name = 'table_data_json' AND data_type != 'bytea'
                ) THEN
                    ALTER TABLE chats ALTER COLUMN table_data_json TYPE BYTEA USING convert_to(table_data_json::text, 'UTF8');
                END IF;
            END $$;
        """)
        await session.execute(alter_stmt)
        await session.commit()
        logger.info("PostgreSQL column types verified/altered to BYTEA successfully.")

async def migrate_chats_in_batches(batch_size: int = 20, dry_run: bool = False):
    """
    Idempotent migration: converts legacy uncompressed text/JSON in chats table
    into gzip-compressed LargeBinary bytes, in batches of 20 rows committing per batch.
    Supports --dry-run to inspect sizes before and after without persisting changes.
    """
    mode_str = "[DRY RUN]" if dry_run else "[LIVE MIGRATION]"
    logger.info(f"Starting {mode_str} blob compression migration for 'chats' table...")
    total_migrated = 0
    total_scanned = 0
    total_bytes_before = 0
    total_bytes_after = 0

    async with async_session() as session:
        if not dry_run:
            await alter_column_types_postgres(session)

        # Check total count
        count_res = await session.execute(text("SELECT COUNT(*) FROM chats;"))
        total_rows = count_res.scalar() or 0
        logger.info(f"Total rows in 'chats' table: {total_rows}")

        offset = 0
        while offset < total_rows:
            batch_query = text("""
                SELECT id, raw_text, chunks_json, table_data_json
                FROM chats
                ORDER BY id
                LIMIT :limit OFFSET :offset;
            """)
            result = await session.execute(batch_query, {"limit": batch_size, "offset": offset})
            rows = result.fetchall()
            if not rows:
                break

            batch_updated = 0
            for row in rows:
                chat_id, raw_t, chunks_j, table_j = row
                total_scanned += 1
                needs_update = False
                new_raw = raw_t
                new_chunks = chunks_j
                new_table = table_j

                row_before = _byte_len(raw_t) + _byte_len(chunks_j) + _byte_len(table_j)
                total_bytes_before += row_before

                if raw_t is not None and not is_already_compressed(raw_t):
                    raw_str = raw_t if isinstance(raw_t, str) else raw_t.decode("utf-8", errors="replace")
                    new_raw = compress_text(raw_str)
                    needs_update = True

                if chunks_j is not None and not is_already_compressed(chunks_j):
                    import json
                    try:
                        chunks_obj = json.loads(chunks_j) if isinstance(chunks_j, str) else json.loads(chunks_j.decode("utf-8"))
                        new_chunks = compress_json(chunks_obj)
                    except Exception:
                        new_chunks = compress_text(str(chunks_j))
                    needs_update = True

                if table_j is not None and not is_already_compressed(table_j):
                    import json
                    try:
                        table_obj = json.loads(table_j) if isinstance(table_j, str) else json.loads(table_j.decode("utf-8"))
                        new_table = compress_json(table_obj)
                    except Exception:
                        new_table = compress_text(str(table_j))
                    needs_update = True

                row_after = _byte_len(new_raw) + _byte_len(new_chunks) + _byte_len(new_table)
                total_bytes_after += row_after

                if needs_update:
                    batch_updated += 1
                    total_migrated += 1
                    if not dry_run:
                        update_stmt = text("""
                            UPDATE chats
                            SET raw_text = :raw_val,
                                chunks_json = :chunks_val,
                                table_data_json = :table_val
                            WHERE id = :cid;
                        """)
                        await session.execute(update_stmt, {
                            "raw_val": new_raw,
                            "chunks_val": new_chunks,
                            "table_val": new_table,
                            "cid": chat_id
                        })

            if not dry_run:
                await session.commit()
                logger.info(f"Processed batch offset {offset}..{offset + len(rows)}: {batch_updated} rows compressed and committed.")
            else:
                logger.info(f"[DRY RUN] Processed batch offset {offset}..{offset + len(rows)}: {batch_updated} rows would be compressed.")

            offset += batch_size

    saved_bytes = max(0, total_bytes_before - total_bytes_after)
    pct_saved = (saved_bytes / total_bytes_before * 100) if total_bytes_before > 0 else 0.0

    logger.info(
        f"{mode_str} Summary: Rows scanned={total_scanned}, Rows to compress={total_migrated}, "
        f"Before={total_bytes_before} bytes ({total_bytes_before / 1024:.2f} KB), "
        f"After={total_bytes_after} bytes ({total_bytes_after / 1024:.2f} KB), "
        f"Saved={saved_bytes} bytes ({pct_saved:.1f}% reduction)."
    )
    return total_migrated

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Migrate chats table blobs to gzip LargeBinary.")
    parser.add_argument("--batch-size", type=int, default=20, help="Batch size (default: 20)")
    parser.add_argument("--dry-run", action="store_true", help="Inspect counts and sizes without modifying database")
    args = parser.parse_args()
    asyncio.run(migrate_chats_in_batches(batch_size=args.batch_size, dry_run=args.dry_run))
