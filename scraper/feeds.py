from __future__ import annotations

from datetime import datetime, timedelta
from html import unescape
import json
import re
from typing import Any
from zoneinfo import ZoneInfo

import requests


LIVE_JSON_URL = "https://events.brown.edu/live/json/events"
LIVE_ICAL_URL = "https://events.brown.edu/live/ical/events"
REQUIRED_JSON_KEYS = {"id", "date_iso", "title"}

# Brown University local timezone. The events.start_time / end_time DB columns
# are TIMESTAMP (naive), and the frontend renders the value via
# `new Date(s).toLocaleString()` which interprets a naive ISO string as the
# viewer's local time. To keep the displayed time correct (the source page
# always lists EDT/EST), we convert RFC 3339 timestamps to Brown-local and
# strip tzinfo before persisting. If we ever migrate start_time to TIMESTAMPTZ,
# remove this conversion and store the aware UTC value instead.
_BROWN_TZ = ZoneInfo("America/New_York")


def _normalize_lookup_key(value: str) -> str:
    normalized = value.casefold().replace("&", " and ")
    normalized = re.sub(r"[/_]+", " ", normalized)
    normalized = re.sub(r"[^\w\s'-]+", " ", normalized)
    return re.sub(r"\s+", " ", normalized).strip()


CANONICAL_CATEGORIES = {
    "Academic Calendar, University Dates & Events",
    "Advising, Mentorship",
    "Arts, Performance",
    "Athletics, Sports, Wellness",
    "Biology, Medicine, Public Health",
    "Careers, Recruiting, Internships",
    "Conferences and Colloquia",
    "Education, Teaching, Instruction",
    "Entrepreneurship",
    "Faculty Governance",
    "Faith, Spirituality, Worship",
    "Government, Public & International Affairs",
    "Graduate School, Postgraduate Education",
    "Greek & Program Houses",
    "History, Cultural Studies, Languages",
    "Housing, Dining",
    "Human Resources, Benefits",
    "Humanities",
    "Identity, Culture, Inclusion",
    "Information Session",
    "International, Global Engagement",
    "Lectures, Seminars, and Workshops",
    "Libraries",
    "Mathematics, Technology, Engineering",
    "Open House",
    "Philosophy, Religious Studies",
    "Physical & Earth Sciences",
    "Psychology & Cognitive Sciences",
    "Research",
    "Service, Engagement, Volunteering",
    "Social Event",
    "Social Sciences",
    "Student Clubs, Organizations & Activities",
    "Student Publications",
    "Study Break",
    "Training, Professional Development",
    "University Services & Operations",
}
CANONICAL_CATEGORY_LOOKUP = {
    category.casefold(): category for category in CANONICAL_CATEGORIES
}
IGNORED_CATEGORY_TERMS = {
    _normalize_lookup_key(term)
    for term in {
        "all students",
        "alumni",
        "community",
        "community building",
        "doctoral graduates",
        "families and guests",
        "featured on brown.edu",
        "free",
        "free food",
        "graduate students",
        "graduating seniors",
        "master's graduates",
        "medical graduates",
        "open to the public",
        "seniors",
        "students",
    }
}


def _build_category_aliases() -> dict[str, str]:
    alias_groups = {
        "Academic Calendar, University Dates & Events": {
            "academic calendar",
            "spring semester",
            "summer session",
            "university dates & events",
        },
        "Advising, Mentorship": {"advising", "mentorship"},
        "Arts, Performance": {
            "art",
            "art at watson",
            "art exhibition",
            "arts",
            "arts & performance",
            "bai",
            "concerts and exhibitions",
            "imagining social justice art exhibit",
            "music",
            "performance",
            "performances",
            "public art",
            "rites & reason",
            "songwriting",
        },
        "Athletics, Sports, Wellness": {
            "athletics",
            "mbsr",
            "mental health",
            "mindfulness",
            "mhl",
            "mtl",
            "sports",
            "wellbeing",
            "wellness",
            "yoga",
        },
        "Biology, Medicine, Public Health": {
            "biology",
            "biostatistics",
            "biostatsseminar",
            "brown university school of public health",
            "epi",
            "epidemiology",
            "ger",
            "gerontology",
            "healthcare",
            "healthcare leadership",
            "medical physics",
            "medical students",
            "medicine",
            "neuroscience",
            "pandemic center",
            "public health",
            "sph",
            "womxn in public health",
        },
        "Careers, Recruiting, Internships": {
            "careers",
            "cahp",
            "cahpr",
            "hiaa events",
            "internships",
            "master's admissions",
            "master's events",
            "masters admissions",
            "masters events",
            "recruiting",
        },
        "Conferences and Colloquia": {
            "colloquium",
            "conferences",
            "departmental colloquium",
            "interdisciplinary colloquium",
            "pstc colloquia",
            "schlosberg colloquium",
            "symposium",
        },
        "Education, Teaching, Instruction": {
            "academic support services workshops",
            "education",
            "instruction",
            "teaching",
            "teaching & learning",
        },
        "Entrepreneurship": {"entrepreneurship"},
        "Faculty Governance": {"faculty governance"},
        "Faith, Spirituality, Worship": {"faith", "ocrl", "spirituality", "worship"},
        "Government, Public & International Affairs": {
            "government",
            "public & international affairs",
            "public and international affairs",
        },
        "Graduate School, Postgraduate Education": {
            "graduate school",
            "graduate students",
            "gradu",
            "mastersbrown",
            "postgraduate education",
        },
        "Greek & Program Houses": {"greek houses", "program houses"},
        "History, Cultural Studies, Languages": {
            "african",
            "africana",
            "africana studies",
            "africanastudies",
            "anthropology",
            "archives",
            "art history",
            "brazilian studies",
            "comparative literature",
            "cultural studies",
            "history",
            "languages",
            "literature",
            "simmons center events",
        },
        "Housing, Dining": {"dining", "housing"},
        "Human Resources, Benefits": {"benefits", "human resources"},
        "Humanities": {
            "ai and the humanities",
            "book launch",
            "collaborative humanities initiative",
            "digital humanities",
            "humanities",
            "meet the author",
            "public humanities",
        },
        "Identity, Culture, Inclusion": {
            "black",
            "black women",
            "coming out",
            "culture",
            "diaspora",
            "gender affirming closet",
            "gender and sexuality",
            "identity",
            "inclusion",
            "lgbt",
            "lgbtq",
            "lgbtq center",
            "queer",
            "queer legacy series",
            "sarah doyle center",
            "sarah doyle center for women and gender",
        },
        "Information Session": {"information session"},
        "International, Global Engagement": {
            "china chat",
            "china initiative",
            "global challenges",
            "global engagement",
            "international",
            "israel",
            "watson institute for international and public affairs",
        },
        "Lectures, Seminars, and Workshops": {
            "applied micro seminar",
            "departmental lectures",
            "econometrics seminar",
            "forums",
            "lcds seminar",
            "leadership certification program",
            "lectures",
            "let's talk healthcare",
            "let's talk tech",
            "and workshops",
            "perception & action seminar series",
            "probabilities seminar",
            "scientific computing seminar",
            "seam seminar",
            "seminar",
            "seminars",
            "seminars and workshops",
            "theories in action",
            "webcasts",
            "workshops",
        },
        "Libraries": {
            "brown university library",
            "cds",
            "center for digital scholarship",
            "john hay library",
            "libraries",
        },
        "Mathematics, Technology, Engineering": {
            "ai",
            "computer science",
            "computing",
            "division of applied mathematics",
            "engineering",
            "engi",
            "hpc",
            "mathematics",
            "technology",
            "technology leadership",
        },
        "Open House": {"open house"},
        "Philosophy, Religious Studies": {"philosophy", "religious studies"},
        "Physical & Earth Sciences": {"astrophysics", "earth sciences", "fluids", "physical sciences", "physics"},
        "Psychology & Cognitive Sciences": {"cognitive sciences", "psychology"},
        "Research": {
            "advance ctr",
            "advanced undergraduate research fellowship",
            "discovery through dialogue",
            "fellowships",
            "research",
            "shadowing opportunity",
        },
        "Service, Engagement, Volunteering": {
            "community engagement",
            "engagement",
            "service",
            "volunteering",
        },
        "Social Event": {
            "awards",
            "community",
            "community building",
            "lunch bunch",
            "receptions and celebrations",
            "reunion",
            "signature events",
            "social event",
            "special events",
            "student events",
        },
        "Social Sciences": {
            "social sciences",
            "social sciences research",
            "social sciences resesarch",
        },
        "Student Clubs, Organizations & Activities": {
            "campus life",
            "gspc",
            "organizations & activities",
            "student clubs",
            "student life",
        },
        "Student Publications": {"student publications"},
        "Study Break": {"presentations", "study and review sessions", "study break", "student presentation"},
        "Training, Professional Development": {
            "executive education",
            "grad student professional dev",
            "management essentials",
            "professional development",
            "pstc workshops & professionalization",
            "roadmap to recovery programming",
            "training",
        },
        "University Services & Operations": {"university services"},
    }
    aliases: dict[str, str] = {}
    for canonical, raw_aliases in alias_groups.items():
        aliases[_normalize_lookup_key(canonical)] = canonical
        for alias in raw_aliases:
            aliases[_normalize_lookup_key(alias)] = canonical
    return aliases


CATEGORY_ALIASES = _build_category_aliases()
TITLE_CATEGORY_RULES = (
    (re.compile(r"\binformation session\b", re.IGNORECASE), "Information Session"),
    (re.compile(r"\bopen house\b", re.IGNORECASE), "Open House"),
    (re.compile(r"\bstudy break\b", re.IGNORECASE), "Study Break"),
    (
        re.compile(r"\b(colloquium|conference|symposium)\b", re.IGNORECASE),
        "Conferences and Colloquia",
    ),
    (
        re.compile(r"\b(seminar|workshop|lecture|talk)\b", re.IGNORECASE),
        "Lectures, Seminars, and Workshops",
    ),
)
BADGE_DETECTION_RULES = (
    (
        "Free Food",
        (
            "free food",
            "pizza",
            "refreshments",
            "snacks provided",
            "ice cream",
            "boba",
            "lunch provided",
            "dinner provided",
            "breakfast provided",
        ),
        (),
    ),
    (
        "Giveaways & Swag",
        (
            "giveaway",
            "giveaways",
            "swag",
            "freebie",
            "freebies",
            "t-shirt",
            "t shirt",
            "tote bag",
            "sticker",
            "stickers",
            "fanny pack",
            "fanny packs",
        ),
        ("gift with purchase",),
    ),
)


def fetch_json_feed(url: str = LIVE_JSON_URL, timeout: int = 30) -> list[dict]:
    response = requests.get(url, timeout=timeout)
    response.raise_for_status()
    payload = response.json()

    if not isinstance(payload, list):
        raise ValueError("LiveWhale JSON feed did not return a list")

    if payload:
        missing = REQUIRED_JSON_KEYS - payload[0].keys()
        if missing:
            raise ValueError(
                f"LiveWhale JSON feed is missing required keys: {sorted(missing)}"
            )

    return payload


def fetch_ical_feed(url: str = LIVE_ICAL_URL, timeout: int = 30) -> dict[int, str]:
    icalendar = __import__("icalendar")

    response = requests.get(url, timeout=timeout)
    response.raise_for_status()

    calendar = icalendar.Calendar.from_ical(response.content)
    descriptions: dict[int, str] = {}

    for component in calendar.walk("VEVENT"):
        livewhale_id = _extract_livewhale_id(component)
        if livewhale_id is None:
            continue

        description_html = _pick_ical_description(component)
        if description_html:
            descriptions[livewhale_id] = description_html

    return descriptions


def fetch_page_descriptions(events: list[dict], timeout: int = 15) -> dict[str, str]:
    descriptions: dict[str, str] = {}
    session = requests.Session()

    for event in events:
        if event.get("description"):
            continue

        url = _clean_text(event.get("url"))
        if not url or url in descriptions:
            continue

        try:
            response = session.get(url, timeout=timeout)
            response.raise_for_status()
        except requests.RequestException:
            continue

        description = _extract_page_description(response.text)
        if description:
            descriptions[url] = description

    return descriptions


def merge_feeds(
    json_events: list[dict],
    ical_descriptions: dict[int, str],
    page_descriptions: dict[str, str] | None = None,
) -> list[dict]:
    for event in json_events:
        description = ical_descriptions.get(event["id"])
        if description is None and event.get("parent") is not None:
            description = ical_descriptions.get(event["parent"])
        if description is None and page_descriptions is not None:
            description = page_descriptions.get(_clean_text(event.get("url")) or "")
        if description:
            event["description"] = description
    return json_events


def normalize_event(raw: dict) -> dict | None:
    title = _clean_text(raw.get("title"))
    start_time = _parse_rfc3339(raw.get("date_iso"))
    source_event_id = _as_int(raw.get("id"))

    if not title or start_time is None or source_event_id is None:
        return None

    is_all_day = bool(raw.get("is_all_day"))
    is_online = bool(raw.get("is_online"))
    is_canceled = bool(raw.get("is_canceled"))
    end_time = _parse_rfc3339(raw.get("date2_iso"))
    if end_time is None and is_all_day:
        end_time = start_time + timedelta(days=1)

    event_types = _normalize_terms(raw.get("event_types"))
    tags = _normalize_terms(raw.get("tags"))
    categories, unknown_labels = canonicalize_categories(event_types + tags, title=title)
    audience = _dedupe_preserve_order(_normalize_terms(raw.get("event_types_audience")))
    description = _clean_description(raw.get("description"))

    normalized = {
        "source_occurrence_key": _build_occurrence_key(source_event_id, start_time, raw),
        "source_event_id": source_event_id,
        "source_parent_id": _as_int(raw.get("parent")),
        "name": title,
        "start_time": start_time,
        "end_time": end_time,
        "timezone": _clean_text(raw.get("timezone")),
        "location": _clean_text(raw.get("location")),
        "description": description,
        "event_type": ", ".join(event_types) if event_types else None,
        "link": _clean_text(raw.get("url")),
        "latitude": _as_float(raw.get("location_latitude")),
        "longitude": _as_float(raw.get("location_longitude")),
        "is_canceled": is_canceled,
        "is_online": is_online,
        "is_all_day": is_all_day,
        "image_url": _clean_text(raw.get("image") or raw.get("thumbnail")),
        "cost": _clean_text(raw.get("cost")),
        "audience": audience or None,
        "last_modified_source": _as_int(raw.get("last_modified")),
        "categories": categories,
        "unknown_labels": unknown_labels,
        "derived_badges": derive_badges(title, description),
    }
    return normalized


def _extract_livewhale_id(component) -> int | None:
    direct_id = component.get("X-LIVEWHALE-ID")
    if direct_id is not None:
        try:
            return int(str(direct_id))
        except ValueError:
            pass

    uid = component.get("UID")
    if uid is None:
        return None

    match = re.search(r"-(\d+)@events\.brown\.edu$", str(uid))
    if match:
        return int(match.group(1))

    return None


def _pick_ical_description(component) -> str | None:
    alt_desc = component.get("X-ALT-DESC")
    if alt_desc:
        return str(alt_desc).strip()

    description = component.get("DESCRIPTION")
    if description:
        return str(description).strip()

    return None


def canonicalize_categories(values: list[str], title: str | None = None) -> tuple[list[str], list[str]]:
    canonical_categories: list[str] = []
    unknown_labels: list[str] = []

    for value in values:
        alias_key = _normalize_lookup_key(value)
        if alias_key in IGNORED_CATEGORY_TERMS:
            continue

        canonical = CATEGORY_ALIASES.get(alias_key)
        if canonical is None:
            canonical = CANONICAL_CATEGORY_LOOKUP.get(alias_key)

        if canonical:
            canonical_categories.append(canonical)
        else:
            unknown_labels.append(value)

    deduped_categories = _dedupe_preserve_order(canonical_categories)
    if not deduped_categories and title:
        deduped_categories = infer_categories_from_title(title)

    return deduped_categories, _dedupe_preserve_order(unknown_labels)


def infer_categories_from_title(title: str) -> list[str]:
    inferred: list[str] = []
    for pattern, category in TITLE_CATEGORY_RULES:
        if pattern.search(title):
            inferred.append(category)
    return _dedupe_preserve_order(inferred)


def derive_badges(title: str, description: str | None) -> list[str]:
    haystack = f"{title}\n{description or ''}".casefold()
    badges: list[str] = []
    for badge_name, include_terms, exclude_terms in BADGE_DETECTION_RULES:
        if any(term in haystack for term in include_terms):
            if exclude_terms and any(term in haystack for term in exclude_terms):
                continue
            badges.append(badge_name)
    return badges


def _extract_page_description(html: str) -> str | None:
    for script_body in re.findall(
        r'<script[^>]+type="application/ld\+json"[^>]*>(.*?)</script>',
        html,
        flags=re.IGNORECASE | re.DOTALL,
    ):
        try:
            parsed = json.loads(script_body)
        except json.JSONDecodeError:
            continue

        for entry in _iter_json_ld_entries(parsed):
            description = _clean_description(entry.get("description"))
            if description:
                return description

    embedded_description = _extract_embedded_json_description(html)
    if embedded_description:
        return embedded_description

    for meta_tag in re.findall(r"<meta\b[^>]*>", html, flags=re.IGNORECASE):
        if not re.search(r'(property="og:description"|name="description")', meta_tag, flags=re.IGNORECASE):
            continue

        content_match = re.search(r'content="([^"]+)"', meta_tag, flags=re.IGNORECASE)
        if content_match:
            description = _clean_description(content_match.group(1))
            if description:
                return description

    return None


def _iter_json_ld_entries(parsed: Any) -> list[dict[str, Any]]:
    if isinstance(parsed, dict):
        if isinstance(parsed.get("@graph"), list):
            return [entry for entry in parsed["@graph"] if isinstance(entry, dict)]
        return [parsed]
    if isinstance(parsed, list):
        return [entry for entry in parsed if isinstance(entry, dict)]
    return []


def _extract_embedded_json_description(html: str) -> str | None:
    candidates: list[str] = []

    for raw_value in re.findall(
        r'"description"\s*:\s*"((?:\\.|[^"\\])*)"',
        html,
        flags=re.IGNORECASE | re.DOTALL,
    ):
        try:
            decoded = json.loads(f'"{raw_value}"')
        except json.JSONDecodeError:
            continue

        description = _clean_description(decoded)
        if not description:
            continue
        if "{{" in description or "}}" in description:
            continue

        candidates.append(description)

    if not candidates:
        return None

    # Prefer the longest embedded description; meta-description fallback handles
    # shorter teaser text when no richer payload is present.
    return max(candidates, key=len)


def _parse_rfc3339(value: Any) -> datetime | None:
    if not value:
        return None

    parsed = str(value).replace("Z", "+00:00")
    dt = datetime.fromisoformat(parsed)
    # Convert any tz-aware datetime to Brown-local and drop tzinfo so the
    # value lands in the naive TIMESTAMP column as the wall-clock time the
    # event actually happens on campus.
    if dt.tzinfo is not None:
        dt = dt.astimezone(_BROWN_TZ).replace(tzinfo=None)
    return dt


def _build_occurrence_key(source_event_id: int, start_time: datetime, raw: dict) -> str:
    start_key = start_time.isoformat()
    end_key = str(raw.get("date2_iso") or "")
    return f"{source_event_id}:{start_key}:{end_key}"


def _normalize_terms(value: Any) -> list[str]:
    if value is None:
        return []

    if isinstance(value, list):
        items = value
    else:
        items = [value]

    normalized: list[str] = []
    for item in items:
        if item is None:
            continue
        parts = str(item).split(",")
        for part in parts:
            cleaned = _clean_text(part)
            if cleaned:
                normalized.append(cleaned)
    return normalized


def _dedupe_preserve_order(values: list[str]) -> list[str]:
    seen = set()
    deduped = []
    for value in values:
        if value not in seen:
            deduped.append(value)
            seen.add(value)
    return deduped


def _clean_text(value: Any) -> str | None:
    if value is None:
        return None
    cleaned = unescape(str(value)).strip()
    return cleaned or None


def _clean_description(value: Any) -> str | None:
    cleaned = _clean_text(value)
    return cleaned


def _as_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
