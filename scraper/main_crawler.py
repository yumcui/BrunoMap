from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any

try:
    from scraper.feeds import (
        fetch_page_descriptions,
        fetch_ical_feed,
        fetch_json_feed,
        merge_feeds,
        normalize_event,
    )
except ImportError:
    from feeds import (
        fetch_page_descriptions,
        fetch_ical_feed,
        fetch_json_feed,
        merge_feeds,
        normalize_event,
    )


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(Path(__file__).resolve().parent / "crawler.log"),
        logging.StreamHandler(),
    ],
)
REPORTS_DIR = Path(__file__).resolve().parent / "reports"


def _get_connection():
    try:
        from scraper.db import get_connection
    except ImportError:
        from db import get_connection

    return get_connection()


def _fetchone_dict(cursor) -> dict[str, Any] | None:
    row = cursor.fetchone()
    if row is None:
        return None
    columns = [desc[0] for desc in cursor.description]
    return dict(zip(columns, row))


def start_scrape_run(conn) -> int:
    with conn:
        with conn.cursor() as cursor:
            cursor.execute("INSERT INTO scrape_runs DEFAULT VALUES RETURNING run_id")
            return cursor.fetchone()[0]


def finish_scrape_run(conn, run_id: int, **updates: Any) -> None:
    filtered = {key: value for key, value in updates.items() if value is not None}
    if not filtered:
        filtered = {}

    assignments = ["finished_at = NOW()"]
    values = []
    for key, value in filtered.items():
        assignments.append(f"{key} = %s")
        values.append(value)

    values.append(run_id)
    sql = f"UPDATE scrape_runs SET {', '.join(assignments)} WHERE run_id = %s"

    with conn:
        with conn.cursor() as cursor:
            cursor.execute(sql, values)


def update_scrape_run_progress(conn, run_id: int, **updates: Any) -> None:
    filtered = {key: value for key, value in updates.items() if value is not None}
    if not filtered:
        return

    assignments = []
    values = []
    for key, value in filtered.items():
        assignments.append(f"{key} = %s")
        values.append(value)

    values.append(run_id)
    sql = f"UPDATE scrape_runs SET {', '.join(assignments)} WHERE run_id = %s"

    with conn.cursor() as cursor:
        cursor.execute(sql, values)


def get_previous_successful_json_count(conn) -> int | None:
    with conn.cursor() as cursor:
        cursor.execute(
            """
            SELECT json_count
            FROM scrape_runs
            WHERE errors = 0
              AND finished_at IS NOT NULL
              AND json_count IS NOT NULL
            ORDER BY started_at DESC
            LIMIT 1
            """
        )
        row = cursor.fetchone()
        return row[0] if row else None


def load_category_cache(conn) -> dict[str, int]:
    with conn.cursor() as cursor:
        cursor.execute("SELECT category_id, category_name FROM categories")
        return {category_name: category_id for category_id, category_name in cursor.fetchall()}


def _get_or_create_category_id(cursor, category_cache: dict[str, int], category: str) -> int:
    cached = category_cache.get(category)
    if cached is not None:
        return cached

    cursor.execute(
        """
        INSERT INTO categories (category_name)
        VALUES (%s)
        ON CONFLICT (category_name) DO UPDATE
        SET category_name = EXCLUDED.category_name
        RETURNING category_id
        """,
        (category,),
    )
    category_id = cursor.fetchone()[0]
    category_cache[category] = category_id
    return category_id


def cleanup_unused_categories(conn) -> int:
    with conn.cursor() as cursor:
        cursor.execute(
            """
            DELETE FROM categories c
            WHERE NOT EXISTS (
                SELECT 1
                FROM event_categories ec
                WHERE ec.category_id = c.category_id
            )
            """
        )
        return cursor.rowcount


def aggregate_unknown_labels(normalized_events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    aggregated: dict[str, dict[str, Any]] = {}

    for event in normalized_events:
        for label in event.get("unknown_labels", []):
            payload = aggregated.setdefault(
                label,
                {
                    "label": label,
                    "count": 0,
                    "sample_event_ids": [],
                    "sample_titles": [],
                },
            )
            payload["count"] += 1

            source_event_id = event.get("source_event_id")
            if (
                source_event_id is not None
                and source_event_id not in payload["sample_event_ids"]
                and len(payload["sample_event_ids"]) < 5
            ):
                payload["sample_event_ids"].append(source_event_id)

            title = event.get("name")
            if title and title not in payload["sample_titles"] and len(payload["sample_titles"]) < 5:
                payload["sample_titles"].append(title)

    return aggregated


def write_unknown_label_report(run_id: int, unknown_labels: dict[str, dict[str, Any]]) -> Path | None:
    if not unknown_labels:
        return None

    REPORTS_DIR.mkdir(exist_ok=True)
    generated_at = datetime.now(timezone.utc)
    report_path = REPORTS_DIR / (
        f"unknown_labels_{generated_at.strftime('%Y%m%d_%H%M%S')}.json"
    )
    payload = {
        "run_id": run_id,
        "generated_at": generated_at.isoformat(),
        "unknown_labels": sorted(
            unknown_labels.values(),
            key=lambda item: (-item["count"], item["label"]),
        ),
    }
    report_path.write_text(json.dumps(payload, indent=2))
    return report_path


def summarize_unknown_labels(unknown_labels: dict[str, dict[str, Any]]) -> str | None:
    surfaced = [
        item for item in unknown_labels.values() if item["count"] >= 2
    ]
    if not surfaced:
        return None

    surfaced.sort(key=lambda item: (-item["count"], item["label"]))
    preview = ", ".join(
        f"{item['label']} ({item['count']})" for item in surfaced[:5]
    )
    return preview


def upsert_event(cursor, event: dict[str, Any], category_cache: dict[str, int]) -> str:
    previous_canceled = None

    cursor.execute(
        """
        SELECT event_id, is_canceled
        FROM events
        WHERE source_occurrence_key = %s
        """,
        (event["source_occurrence_key"],),
    )
    existing_row = cursor.fetchone()
    if existing_row is not None:
        previous_canceled = existing_row[1]

    cursor.execute(
        """
        INSERT INTO events (
            source_occurrence_key, source_event_id, source_parent_id, name,
            start_time, end_time, timezone, location, description, event_type,
            link, latitude, longitude, is_canceled, is_online, is_all_day,
            image_url, cost, audience, derived_badges, last_modified_source, scraped_at
        ) VALUES (
            %(source_occurrence_key)s, %(source_event_id)s, %(source_parent_id)s,
            %(name)s, %(start_time)s, %(end_time)s, %(timezone)s, %(location)s,
            %(description)s, %(event_type)s, %(link)s, %(latitude)s,
            %(longitude)s, %(is_canceled)s, %(is_online)s, %(is_all_day)s,
            %(image_url)s, %(cost)s, %(audience)s, %(derived_badges)s,
            %(last_modified_source)s, NOW()
        )
        ON CONFLICT (source_occurrence_key) DO UPDATE SET
            source_event_id       = EXCLUDED.source_event_id,
            source_parent_id      = EXCLUDED.source_parent_id,
            name                  = EXCLUDED.name,
            start_time            = EXCLUDED.start_time,
            end_time              = EXCLUDED.end_time,
            timezone              = EXCLUDED.timezone,
            location              = EXCLUDED.location,
            description           = EXCLUDED.description,
            event_type            = EXCLUDED.event_type,
            link                  = EXCLUDED.link,
            latitude              = EXCLUDED.latitude,
            longitude             = EXCLUDED.longitude,
            is_canceled           = EXCLUDED.is_canceled,
            is_online             = EXCLUDED.is_online,
            is_all_day            = EXCLUDED.is_all_day,
            image_url             = EXCLUDED.image_url,
            cost                  = EXCLUDED.cost,
            audience              = EXCLUDED.audience,
            derived_badges        = EXCLUDED.derived_badges,
            last_modified_source  = EXCLUDED.last_modified_source,
            scraped_at            = NOW()
        RETURNING event_id, (xmax = 0) AS inserted
        """,
        event,
    )
    row = _fetchone_dict(cursor)
    if row is None:
        raise RuntimeError(
            f"Upsert returned no row for {event['source_occurrence_key']}"
        )

    event_id = row["event_id"]
    inserted = row["inserted"]

    cursor.execute(
        "DELETE FROM event_categories WHERE event_id = %s",
        (event_id,),
    )

    for category in event.get("categories", []):
        category_id = _get_or_create_category_id(cursor, category_cache, category)
        cursor.execute(
            """
            INSERT INTO event_categories (event_id, category_id)
            VALUES (%s, %s)
            ON CONFLICT DO NOTHING
            """,
            (event_id, category_id),
        )

    if inserted:
        return "inserted"
    if previous_canceled is False and event["is_canceled"] is True:
        return "canceled"
    return "updated"


def _compute_feed_window(normalized_events: list[dict[str, Any]]) -> tuple[Any, Any]:
    if not normalized_events:
        return None, None

    start_dates = [event["start_time"].date() for event in normalized_events]
    end_dates = [
        (event["end_time"] or event["start_time"]).date() for event in normalized_events
    ]
    return min(start_dates), max(end_dates)


def main() -> None:
    conn = _get_connection()
    run_id = start_scrape_run(conn)
    volume_warning = None
    chunk_size = 100

    try:
        previous_json_count = get_previous_successful_json_count(conn)

        json_events = fetch_json_feed()
        ical_descriptions = fetch_ical_feed()
        merged_events = merge_feeds(json_events, ical_descriptions)
        page_descriptions = fetch_page_descriptions(
            [event for event in merged_events if not event.get("description")]
        )
        merged_events = merge_feeds(merged_events, {}, page_descriptions)

        if previous_json_count and len(json_events) < previous_json_count * 0.5:
            volume_warning = (
                f"json_count dropped from {previous_json_count} to {len(json_events)}"
            )
            logging.warning(volume_warning)

        normalized_events = [
            normalized for raw in merged_events if (normalized := normalize_event(raw))
        ]
        unknown_labels = aggregate_unknown_labels(normalized_events)
        skipped = len(merged_events) - len(normalized_events)
        feed_window_start, feed_window_end = _compute_feed_window(normalized_events)
        category_cache = load_category_cache(conn)

        counts = {"inserted": 0, "updated": 0, "canceled": 0, "errors": 0}
        processed_in_chunk = 0
        with conn.cursor() as cursor:
            for index, event in enumerate(normalized_events, start=1):
                savepoint_name = f"sp_{index}"
                cursor.execute(f"SAVEPOINT {savepoint_name}")
                try:
                    outcome = upsert_event(cursor, event, category_cache)
                    counts[outcome] = counts.get(outcome, 0) + 1
                    cursor.execute(f"RELEASE SAVEPOINT {savepoint_name}")
                except Exception as exc:
                    counts["errors"] += 1
                    cursor.execute(f"ROLLBACK TO SAVEPOINT {savepoint_name}")
                    cursor.execute(f"RELEASE SAVEPOINT {savepoint_name}")
                    logging.exception(
                        "Failed to upsert source_occurrence_key=%s: %s",
                        event.get("source_occurrence_key"),
                        exc,
                    )

                processed_in_chunk += 1
                if processed_in_chunk >= chunk_size:
                    conn.commit()
                    update_scrape_run_progress(
                        conn,
                        run_id,
                        json_count=len(json_events),
                        ical_count=len(ical_descriptions),
                        inserted=counts["inserted"],
                        updated=counts["updated"],
                        canceled=counts["canceled"],
                        skipped=skipped,
                        errors=counts["errors"],
                        error_summary=volume_warning,
                        feed_window_start=feed_window_start,
                        feed_window_end=feed_window_end,
                    )
                    conn.commit()
                    processed_in_chunk = 0

            if processed_in_chunk:
                conn.commit()

        finish_scrape_run(
            conn,
            run_id,
            json_count=len(json_events),
            ical_count=len(ical_descriptions),
            inserted=counts["inserted"],
            updated=counts["updated"],
            canceled=counts["canceled"],
            skipped=skipped,
            errors=counts["errors"],
            error_summary=volume_warning,
            feed_window_start=feed_window_start,
            feed_window_end=feed_window_end,
        )

        unknown_report_path = write_unknown_label_report(run_id, unknown_labels)
        unknown_summary = summarize_unknown_labels(unknown_labels)
        deleted_categories = cleanup_unused_categories(conn)
        conn.commit()

        if unknown_summary:
            logging.warning(
                "Unknown category labels this run: %s unique, top labels: %s",
                len(unknown_labels),
                unknown_summary,
            )

        logging.info(
            "Scrape run complete: json=%s ical=%s page=%s inserted=%s updated=%s canceled=%s skipped=%s errors=%s removed_categories=%s unknown_report=%s",
            len(json_events),
            len(ical_descriptions),
            len(page_descriptions),
            counts["inserted"],
            counts["updated"],
            counts["canceled"],
            skipped,
            counts["errors"],
            deleted_categories,
            str(unknown_report_path) if unknown_report_path else "none",
        )
    except Exception as exc:
        finish_scrape_run(
            conn,
            run_id,
            errors=1,
            error_summary=str(exc)[:500],
        )
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()
