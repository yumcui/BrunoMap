import os
from pathlib import Path
import sys

from dotenv import load_dotenv

try:
    from scraper.db import get_connection
except ImportError:
    from db import get_connection

load_dotenv()


BASE_DIR = Path(__file__).resolve().parent
BASE_SCHEMA = BASE_DIR / "create_table.sql"
MIGRATIONS_DIR = BASE_DIR / "migrations"


def apply_sql_file(cursor, path: Path) -> None:
    sql = path.read_text()
    cursor.execute(sql)
    print(f"✅ Applied {path.name}")


def iter_migration_files() -> list[Path]:
    if not MIGRATIONS_DIR.exists():
        return []
    return sorted(path for path in MIGRATIONS_DIR.glob("*.sql") if path.is_file())


def main() -> None:
    conn = get_connection()
    conn.autocommit = True

    try:
        with conn.cursor() as cursor:
            if len(sys.argv) > 1:
                apply_sql_file(cursor, BASE_DIR / sys.argv[1])
            else:
                apply_sql_file(cursor, BASE_SCHEMA)
                for migration in iter_migration_files():
                    apply_sql_file(cursor, migration)

            cursor.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'public'
                ORDER BY table_name
                """
            )
            tables = cursor.fetchall()
    finally:
        conn.close()

    print("\nTables in database:")
    for table_name, in tables:
        print(f"  ✓ {table_name}")


if __name__ == "__main__":
    main()
