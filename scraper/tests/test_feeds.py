import json
from pathlib import Path
import os

import pytest

from scraper.feeds import (
    _extract_page_description,
    derive_badges,
    fetch_ical_feed,
    fetch_json_feed,
    fetch_page_descriptions,
    infer_categories_from_title,
    merge_feeds,
    normalize_event,
)
from scraper.main_crawler import upsert_event


FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


def _load_json_fixture(name: str):
    return json.loads((FIXTURES_DIR / name).read_text())


def _load_text_fixture(name: str) -> str:
    return (FIXTURES_DIR / name).read_text()


class DummyResponse:
    def __init__(self, *, json_payload=None, text_payload=None, content_payload=None):
        self._json_payload = json_payload
        self.text = text_payload if text_payload is not None else ""
        self.content = content_payload if content_payload is not None else self.text.encode()

    def raise_for_status(self):
        return None

    def json(self):
        return self._json_payload


def test_fetch_json_feed(monkeypatch):
    fixture = _load_json_fixture("sample.json")

    def fake_get(url, timeout):
        assert "live/json/events" in url
        assert timeout == 30
        return DummyResponse(json_payload=fixture)

    monkeypatch.setattr("scraper.feeds.requests.get", fake_get)

    events = fetch_json_feed()

    assert isinstance(events, list)
    assert len(events) == len(fixture)


def test_fetch_ical_feed_extracts_uid(monkeypatch):
    pytest.importorskip("icalendar")
    fixture = _load_text_fixture("sample.ics")

    def fake_get(url, timeout):
        assert "live/ical/events" in url
        return DummyResponse(text_payload=fixture, content_payload=fixture.encode())

    monkeypatch.setattr("scraper.feeds.requests.get", fake_get)

    descriptions = fetch_ical_feed()

    assert descriptions[328635].startswith("<p><strong>Odisha")
    assert descriptions[329173] == "Plain text description fallback."


def test_merge_feeds_attaches_description():
    events = _load_json_fixture("sample.json")
    merged = merge_feeds(events, {328635: "<p>Parent description</p>"})

    child = next(event for event in merged if event["id"] == 328897)
    assert child["description"] == "<p>Parent description</p>"


def test_fetch_page_descriptions_uses_json_ld(monkeypatch):
    html = """
    <html>
      <head>
        <script type="application/ld+json">
          {"@type":"Event","description":"Full JSON-LD description."}
        </script>
        <meta property="og:description" content="Short meta description." />
      </head>
    </html>
    """

    def fake_get(self, url, timeout):
        assert timeout == 15
        return DummyResponse(text_payload=html, content_payload=html.encode())

    monkeypatch.setattr("scraper.feeds.requests.Session.get", fake_get)

    descriptions = fetch_page_descriptions(
        [{"url": "https://events.brown.edu/example", "description": None}]
    )

    assert descriptions["https://events.brown.edu/example"] == "Full JSON-LD description."


def test_normalize_event_handles_all_day():
    event = next(item for item in _load_json_fixture("sample.json") if item["id"] == 328897)

    normalized = normalize_event(event)

    assert normalized is not None
    assert normalized["is_all_day"] is True
    assert normalized["start_time"].hour == 0
    assert normalized["end_time"] is not None
    assert normalized["source_occurrence_key"].startswith("328897:")


def test_normalize_event_handles_online():
    event = next(item for item in _load_json_fixture("sample.json") if item["id"] == 329512)

    normalized = normalize_event(event)

    assert normalized is not None
    assert normalized["is_online"] is True
    assert normalized["location"] is None


def test_normalize_event_handles_z_timestamp():
    event = {
        "id": 999001,
        "title": "Z Event",
        "date_iso": "2026-05-01T15:30:00Z",
        "date2_iso": None,
        "timezone": "UTC",
        "is_all_day": False,
        "is_online": None,
        "is_canceled": None,
        "event_types": None,
        "tags": None,
        "url": "https://events.brown.edu/live/events/z-event",
        "last_modified": 1,
    }

    normalized = normalize_event(event)

    assert normalized is not None
    assert normalized["start_time"].utcoffset().total_seconds() == 0


def test_normalize_event_skips_unusable():
    event = {"id": 1, "title": None, "date_iso": None}

    assert normalize_event(event) is None


def test_normalize_event_categories_dedup():
    event = {
        "id": 999002,
        "title": "Dedup Event",
        "date_iso": "2026-05-01T15:30:00-04:00",
        "date2_iso": None,
        "timezone": "America/New_York",
        "is_all_day": False,
        "is_online": None,
        "is_canceled": None,
        "event_types": [" Open to the Public", "Social Event, Study Break"],
        "tags": ["Open to the Public", "Student Clubs, Organizations & Activities"],
        "url": "https://events.brown.edu/live/events/dedup-event",
        "last_modified": 2,
    }

    normalized = normalize_event(event)

    assert normalized is not None
    assert normalized["categories"] == [
        "Social Event",
        "Study Break",
        "Student Clubs, Organizations & Activities",
    ]
    assert normalized["unknown_labels"] == []


def test_normalize_event_captures_unknown_labels_and_collapses_art_exhibition():
    event = {
        "id": 999010,
        "title": "Gallery Night",
        "date_iso": "2026-05-01T18:00:00-04:00",
        "date2_iso": None,
        "timezone": "America/New_York",
        "is_all_day": False,
        "is_online": None,
        "is_canceled": None,
        "event_types": ["Art Exhibition", "China Chat"],
        "tags": ["Meet the Author"],
        "url": "https://events.brown.edu/live/events/gallery-night",
        "last_modified": 2,
    }

    normalized = normalize_event(event)

    assert normalized is not None
    assert normalized["categories"] == [
        "Arts, Performance",
        "International, Global Engagement",
        "Humanities",
    ]
    assert normalized["unknown_labels"] == []


def test_infer_categories_from_title_when_labels_missing():
    assert infer_categories_from_title("Fall Open House and Information Session") == [
        "Information Session",
        "Open House",
    ]


def test_normalize_event_unknown_labels_are_reportable():
    event = {
        "id": 999011,
        "title": "Unknown Label Event",
        "date_iso": "2026-05-01T15:30:00-04:00",
        "date2_iso": None,
        "timezone": "America/New_York",
        "is_all_day": False,
        "is_online": None,
        "is_canceled": None,
        "event_types": ["Totally New Label"],
        "tags": None,
        "url": "https://events.brown.edu/live/events/unknown-label-event",
        "last_modified": 2,
    }

    normalized = normalize_event(event)

    assert normalized is not None
    assert normalized["categories"] == []
    assert normalized["unknown_labels"] == ["Totally New Label"]


def test_derive_badges_detects_free_food():
    assert derive_badges("DUG Study Break!", "Join us for pizza and conversation.") == [
        "Free Food"
    ]


def test_derive_badges_detects_swag_and_excludes_gift_with_purchase():
    assert derive_badges("SAO End of Semester Giveaways!", "Free giveaways and fanny packs.") == [
        "Giveaways & Swag"
    ]
    assert derive_badges(
        "Vendor Event",
        "Get a gift with purchase of $100 or more while supplies last.",
    ) == []


def test_extract_page_description_falls_back_to_meta():
    html = """
    <html>
      <head>
        <meta content="Meta fallback description." property="og:description" />
      </head>
    </html>
    """

    assert _extract_page_description(html) == "Meta fallback description."


def test_extract_page_description_prefers_embedded_json_text():
    html = """
    <html>
      <head>
        <meta content="Short teaser..." property="og:description" />
        <script>
          window.__EVENT__ = {
            "description": "This is the much longer embedded description body with more detail."
          };
        </script>
      </head>
    </html>
    """

    assert (
        _extract_page_description(html)
        == "This is the much longer embedded description body with more detail."
    )


def test_recurrence_one_row_per_occurrence():
    events = _load_json_fixture("sample.json")
    recurring_events = [event for event in events if event["parent"] == 328635]

    normalized = [normalize_event(event) for event in recurring_events]

    assert all(item is not None for item in normalized)
    occurrence_keys = {item["source_occurrence_key"] for item in normalized if item}
    assert len(occurrence_keys) == 2
    assert {item["source_event_id"] for item in normalized if item} == {328897}


def _db_connection():
    if os.environ.get("RUN_SCRAPER_DB_TESTS") != "true":
        pytest.skip("Set RUN_SCRAPER_DB_TESTS=true to enable scraper DB tests.")

    psycopg2 = pytest.importorskip("psycopg2")
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    return psycopg2.connect(
        host=os.environ.get("DB_HOST"),
        port=int(os.environ.get("DB_PORT", 5432)),
        user=os.environ.get("DB_USER"),
        password=os.environ.get("DB_PASSWORD"),
        dbname=os.environ.get("DB_NAME"),
    )


def _prepare_temp_tables(cursor):
    cursor.execute(
        """
        CREATE TEMP TABLE events (
            event_id SERIAL PRIMARY KEY,
            source_occurrence_key TEXT UNIQUE,
            source_event_id BIGINT,
            source_parent_id BIGINT,
            name VARCHAR(255) NOT NULL,
            start_time TIMESTAMPTZ NOT NULL,
            end_time TIMESTAMPTZ,
            timezone VARCHAR(64),
            location VARCHAR(255),
            description TEXT,
            event_type VARCHAR(255),
            link VARCHAR(512),
            latitude REAL,
            longitude REAL,
            liked_count INT DEFAULT 0 NOT NULL,
            viewed_count INT DEFAULT 0 NOT NULL,
            trending_score REAL DEFAULT 0.0 NOT NULL,
            is_canceled BOOLEAN DEFAULT FALSE NOT NULL,
            is_online BOOLEAN DEFAULT FALSE NOT NULL,
            is_all_day BOOLEAN DEFAULT FALSE NOT NULL,
            image_url TEXT,
            cost TEXT,
            audience TEXT[],
            derived_badges TEXT[],
            last_modified_source BIGINT,
            scraped_at TIMESTAMPTZ DEFAULT NOW()
        );
        CREATE TEMP TABLE categories (
            category_id SERIAL PRIMARY KEY,
            category_name VARCHAR(100) NOT NULL UNIQUE
        );
        CREATE TEMP TABLE event_categories (
            event_id INT,
            category_id INT,
            PRIMARY KEY (event_id, category_id)
        );
        """
    )


def test_upsert_event_inserts_then_updates():
    conn = _db_connection()
    try:
        with conn.cursor() as cursor:
            _prepare_temp_tables(cursor)
        conn.commit()

        event = normalize_event(_load_json_fixture("sample.json")[0])
        assert event is not None
        with conn.cursor() as cursor:
            first = upsert_event(cursor, event, {})
        conn.commit()
        with conn.cursor() as cursor:
            second = upsert_event(cursor, event, {})
        conn.commit()

        assert first == "inserted"
        assert second == "updated"

        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*), MIN(event_id), MAX(event_id) FROM events"
            )
            count, min_id, max_id = cursor.fetchone()
            assert count == 1
            assert min_id == max_id
    finally:
        conn.close()


def test_upsert_event_cancellation():
    conn = _db_connection()
    try:
        with conn.cursor() as cursor:
            _prepare_temp_tables(cursor)
        conn.commit()

        event = normalize_event(_load_json_fixture("sample.json")[0])
        assert event is not None
        with conn.cursor() as cursor:
            assert upsert_event(cursor, event, {}) == "inserted"
        conn.commit()

        canceled_event = dict(event)
        canceled_event["is_canceled"] = True
        with conn.cursor() as cursor:
            outcome = upsert_event(cursor, canceled_event, {})
        conn.commit()

        assert outcome == "canceled"

        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT is_canceled FROM events WHERE source_occurrence_key = %s",
                (event["source_occurrence_key"],),
            )
            assert cursor.fetchone()[0] is True
    finally:
        conn.close()
