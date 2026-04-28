from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path

try:
    from scraper.db import get_connection
    from scraper.feeds import CANONICAL_CATEGORIES, canonicalize_categories
    from scraper.main_crawler import (
        REPORTS_DIR,
        _get_or_create_category_id,
        cleanup_unused_categories,
        load_category_cache,
    )
except ImportError:
    from db import get_connection
    from feeds import CANONICAL_CATEGORIES, canonicalize_categories
    from main_crawler import (
        REPORTS_DIR,
        _get_or_create_category_id,
        cleanup_unused_categories,
        load_category_cache,
    )


def _write_backfill_report(unknown_labels: dict[str, dict[str, object]]) -> Path | None:
    if not unknown_labels:
        return None

    REPORTS_DIR.mkdir(exist_ok=True)
    generated_at = datetime.now(timezone.utc)
    report_path = REPORTS_DIR / (
        f"backfill_unknown_labels_{generated_at.strftime('%Y%m%d_%H%M%S')}.json"
    )
    payload = {
        "generated_at": generated_at.isoformat(),
        "unknown_labels": sorted(
            unknown_labels.values(),
            key=lambda item: (-int(item["count"]), str(item["label"])),
        ),
    }
    report_path.write_text(json.dumps(payload, indent=2))
    return report_path


def main() -> None:
    conn = get_connection()
    try:
        category_cache = load_category_cache(conn)
        with conn.cursor() as cursor:
            for category_name in sorted(CANONICAL_CATEGORIES):
                _get_or_create_category_id(cursor, category_cache, category_name)
        conn.commit()

        unknown_labels: dict[str, dict[str, object]] = defaultdict(
            lambda: {
                "label": "",
                "count": 0,
                "sample_event_ids": [],
                "sample_titles": [],
            }
        )

        with conn.cursor() as cursor:
            cursor.execute(
                """
                SELECT e.event_id,
                       e.name,
                       ARRAY_REMOVE(ARRAY_AGG(c.category_name), NULL) AS raw_categories
                FROM events e
                LEFT JOIN event_categories ec ON ec.event_id = e.event_id
                LEFT JOIN categories c ON c.category_id = ec.category_id
                GROUP BY e.event_id, e.name
                ORDER BY e.event_id
                """
            )
            rows = cursor.fetchall()

        recategorized = 0
        with conn.cursor() as cursor:
            for event_id, title, raw_categories in rows:
                categories, unknown = canonicalize_categories(raw_categories or [], title=title)

                cursor.execute(
                    "DELETE FROM event_categories WHERE event_id = %s",
                    (event_id,),
                )
                for category_name in categories:
                    category_id = _get_or_create_category_id(
                        cursor, category_cache, category_name
                    )
                    cursor.execute(
                        """
                        INSERT INTO event_categories (event_id, category_id)
                        VALUES (%s, %s)
                        ON CONFLICT DO NOTHING
                        """,
                        (event_id, category_id),
                    )
                recategorized += 1

                for label in unknown:
                    payload = unknown_labels[label]
                    payload["label"] = label
                    payload["count"] = int(payload["count"]) + 1
                    if event_id not in payload["sample_event_ids"] and len(payload["sample_event_ids"]) < 5:
                        payload["sample_event_ids"].append(event_id)
                    if title and title not in payload["sample_titles"] and len(payload["sample_titles"]) < 5:
                        payload["sample_titles"].append(title)

        removed_categories = cleanup_unused_categories(conn)
        conn.commit()
        report_path = _write_backfill_report(dict(unknown_labels))

        print(
            json.dumps(
                {
                    "events_processed": recategorized,
                    "unknown_label_count": len(unknown_labels),
                    "removed_categories": removed_categories,
                    "unknown_report": str(report_path) if report_path else None,
                },
                indent=2,
            )
        )
    finally:
        conn.close()


if __name__ == "__main__":
    main()
