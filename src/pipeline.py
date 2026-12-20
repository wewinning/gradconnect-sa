"""GradConnect SA discovery pipeline.

Search results are queued as unverified candidates for human review.
Nothing is published automatically and no OpenAI API key is required.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import time
from datetime import date, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("gradconnect")

FIRECRAWL_URL = "https://api.firecrawl.dev/v2"
SAST = ZoneInfo("Africa/Johannesburg")
_LAST_FIRECRAWL_REQUEST = 0.0

# Six queries per run; successive runs rotate through every industry group.
SEARCH_QUERIES = [
    '"graduate programme" South Africa 2027',
    '"graduate internship" South Africa 2027',
    '"internship programme" South Africa 2027',
    '"learnership" South Africa 2027',
    '"graduate trainee" South Africa vacancies',
    'finance accounting audit banking economics graduate opportunities South Africa',
    'technology IT software data cybersecurity graduate opportunities South Africa',
    'engineering civil electrical mechanical chemical graduate opportunities South Africa',
    'mining geology metallurgy graduate opportunities South Africa',
    'agriculture food science graduate opportunities South Africa',
    'energy renewable utilities graduate opportunities South Africa',
    'manufacturing supply chain logistics procurement graduate opportunities South Africa',
    'law compliance risk governance graduate opportunities South Africa',
    'health science pharmacy laboratory graduate opportunities South Africa',
    'education social science development graduate opportunities South Africa',
    'marketing communications human resources business graduate opportunities South Africa',
    'environmental science sustainability graduate opportunities South Africa',
    'public sector municipal government graduate internship South Africa',
]

DIRECTORY_TITLE_TERMS = (
    "jobs in south africa", "internship jobs", "graduate jobs",
    "learnerships in south africa", "search jobs", "job search",
    "vacancies in south africa", "graduate programmes in south africa",
)
BLOCKED_DOMAINS = ("facebook.com", "linkedin.com", "glassdoor.com")


def env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing GitHub Actions secret/environment variable: {name}")
    return value


def firecrawl_headers():
    return {
        "Authorization": f"Bearer {env('FIRECRAWL_API_KEY')}",
        "Content-Type": "application/json",
    }


def http_json(method: str, url: str, *, headers=None, params=None, payload=None):
    """Send JSON requests and respect Firecrawl's per-minute rate limit."""
    global _LAST_FIRECRAWL_REQUEST

    is_firecrawl = url.startswith(FIRECRAWL_URL)
    interval = max(5.5, float(os.getenv("FIRECRAWL_MIN_INTERVAL_SECONDS", "6")))

    for attempt in range(2):
        if is_firecrawl:
            elapsed = time.monotonic() - _LAST_FIRECRAWL_REQUEST
            if elapsed < interval:
                time.sleep(interval - elapsed)
            _LAST_FIRECRAWL_REQUEST = time.monotonic()

        response = requests.request(
            method, url, headers=headers, params=params, json=payload, timeout=90
        )

        if is_firecrawl and response.status_code == 429 and attempt == 0:
            try:
                body = response.json()
            except ValueError:
                body = {}
            retry_after = body.get("retry_after_seconds") or response.headers.get("Retry-After") or 60
            try:
                wait_seconds = min(120, max(1, int(float(retry_after))))
            except (TypeError, ValueError):
                wait_seconds = 60
            log.warning("Firecrawl rate limit reached; retrying after %s seconds.", wait_seconds)
            time.sleep(wait_seconds)
            continue

        if not response.ok:
            raise RuntimeError(
                f"{method} {url} returned HTTP {response.status_code}: {response.text[:600]}"
            )
        return response.json() if response.content else {}

    raise RuntimeError(f"{method} {url} failed after a Firecrawl rate-limit retry.")


def is_http_url(value) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    parsed = urlsplit(value.strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def canonical_url(value: str) -> str:
    parsed = urlsplit(value.strip())
    tracking = {"fbclid", "gclid", "ref", "referrer", "mc_cid", "mc_eid"}
    query = [
        (key, val) for key, val in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in tracking
    ]
    return urlunsplit((
        parsed.scheme.lower(),
        parsed.netloc.lower(),
        parsed.path.rstrip("/") or "/",
        urlencode(query, doseq=True),
        "",
    ))


def closing_date(value):
    if not value or not re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}", str(value)):
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def infer_opportunity_type(title: str, description: str) -> str | None:
    text = f"{title} {description}".casefold()
    if "learnership" in text:
        return "learnership"
    if any(term in text for term in ("internship", "intern ", "intern-")):
        return "internship"
    if any(term in text for term in (
        "graduate programme", "graduate program", "graduate trainee",
        "graduate scheme", "traineeship",
    )):
        return "graduate_programme"
    return None


def is_blocked_source(url: str) -> bool:
    host = urlsplit(url).netloc.lower().split(":")[0]
    return any(host == domain or host.endswith("." + domain) for domain in BLOCKED_DOMAINS)


def is_directory_page(title: str) -> bool:
    lowered = title.casefold()
    return any(term in lowered for term in DIRECTORY_TITLE_TERMS)


def looks_expired(title: str, description: str, item: dict | None = None) -> bool:
    """Reject obvious closed/expired notices and dates already in the past."""
    item = item or {}
    text = f"{title} {description}".casefold()
    phrases = (
        "applications closed", "application closed", "vacancy closed",
        "position closed", "opportunity closed", "no longer accepting applications",
        "closing date has passed", "expired opportunity", "this vacancy has expired",
        "applications are now closed",
    )
    if any(phrase in text for phrase in phrases):
        return True

    # Recognise explicit closing/deadline dates in search snippets.
    patterns = (
        r"(?:closing date|application deadline|apply before|applications close|applications close on|closes on)[:\s-]{0,20}([0-9]{1,2}[ /-][A-Za-z]+[ /-][0-9]{4})",
        r"(?:closing date|application deadline|apply before|applications close|applications close on|closes on)[:\s-]{0,20}([A-Za-z]+ [0-9]{1,2},? [0-9]{4})",
        r"(?:closing date|application deadline|apply before|applications close|applications close on|closes on)[:\s-]{0,20}([0-9]{4}-[0-9]{2}-[0-9]{2})",
    )
    today = datetime.now(SAST).date()
    from datetime import datetime as _datetime
    for pattern in patterns:
        match = re.search(pattern, text)
        if not match:
            continue
        raw_date = match.group(1).replace(",", "").strip()
        parsed = None
        for fmt in ("%d %B %Y", "%d %b %Y", "%d-%B-%Y", "%d/%B/%Y",
                    "%B %d %Y", "%b %d %Y", "%Y-%m-%d"):
            try:
                parsed = _datetime.strptime(raw_date, fmt).date()
                break
            except ValueError:
                pass
        if parsed and parsed < today:
            return True

    # Search providers sometimes expose a publication date in metadata.
    metadata = item.get("metadata") or {}
    published = metadata.get("publishedTime") or metadata.get("published_time")
    if published:
        try:
            published_date = date.fromisoformat(str(published)[:10])
            if published_date < today.replace(year=today.year - 2):
                return True
        except ValueError:
            pass
    return False


def candidate_record(item: dict):
    """Turn a search result into a deliberately incomplete review candidate."""
    source_url = item.get("url")
    title = (item.get("title") or "").strip()
    description = (item.get("description") or item.get("snippet") or "").strip()

    if not is_http_url(source_url) or not title:
        return None

    source_url = canonical_url(source_url)
    if is_blocked_source(source_url) or is_directory_page(title):
        return None
    if looks_expired(title, description, item):
        log.info("Skipped likely expired listing: %s", title)
        return None

    kind = item.get("opportunity_type") or infer_opportunity_type(title, description)
    if kind not in {"graduate_programme", "internship", "learnership"}:
        return None

    employer_value = item.get("company") or item.get("employer")
    employer = (
        employer_value.strip()
        if isinstance(employer_value, str) and employer_value.strip()
        else None
    )
    host = urlsplit(source_url).netloc.lower()
    dedup_key = hashlib.sha256(source_url.encode("utf-8")).hexdigest()

    return {
        "title": title[:300],
        "employer": employer,
        "opportunity_type": kind,
        "industry": None,
        "qualification_levels": [],
        "fields_of_study": [],
        "description": description[:3000] or (
            "Potential opportunity discovered by automated search. Review the original source."
        ),
        "eligibility": None,
        "location": None,
        "closing_date": closing_date(item.get("closing_date")),
        "application_url": item.get("application_url") if is_http_url(item.get("application_url")) and "graduates24.com" not in urlsplit(item.get("application_url")).netloc.lower() else None,
        "source_url": source_url,
        "source_title": title[:500],
        "source_domain": host,
        "source_category": item.get("source_category") or "discovery_search",
        "dedup_key": dedup_key,
        "status": "pending_review",
        "verification_notes": (
            "Automatically discovered from a South Africa-focused web search. Search "
            "snippet only; reviewer must confirm this is a current South African "
            "opportunity, verify the employer's official posting, eligibility, closing "
            "date and direct employer application URL before publishing."
        ),
        "last_verified_at": datetime.now(SAST).isoformat(),
        "is_active": True,
    }


GRADUATES24_CATEGORIES = {
    "internship": "https://www.graduates24.com/internshipprogrammes",
    "graduate_programme": "https://www.graduates24.com/graduate_programmes",
    "learnership": "https://www.graduates24.com/learnerships",
}


def graduates24_candidates(max_per_category: int = 8):
    """Discover listing detail pages from Graduates24 without using Firecrawl credits."""
    found = []
    headers = {"User-Agent": "GradConnectSA opportunity discovery (+https://wewinning.github.io/gradconnect-sa/)"}
    for kind, category_url in GRADUATES24_CATEGORIES.items():
        try:
            response = requests.get(category_url, headers=headers, timeout=45)
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "html.parser")
        except Exception:
            log.exception("Could not read Graduates24 category: %s", category_url)
            continue
        detail_urls = []
        for anchor in soup.find_all("a", href=True):
            label = re.sub(r"\s+", " ", anchor.get_text(" ", strip=True)).strip().casefold()
            if label not in {"read more", "view details"}:
                continue
            href = requests.compat.urljoin(category_url, anchor["href"])
            parsed = urlsplit(href)
            if parsed.netloc.lower() not in {"www.graduates24.com", "graduates24.com"}:
                continue
            if parsed.path.rstrip("/") in {"/", "/internshipprogrammes", "/graduate_programmes", "/learnerships"}:
                continue
            if href not in detail_urls:
                detail_urls.append(href)
            if len(detail_urls) >= max_per_category:
                break
        for detail_url in detail_urls:
            try:
                page = requests.get(detail_url, headers=headers, timeout=45)
                page.raise_for_status()
                detail = BeautifulSoup(page.text, "html.parser")
            except Exception:
                log.exception("Could not read Graduates24 detail page: %s", detail_url)
                continue
            heading = detail.find("h1")
            title = heading.get_text(" ", strip=True) if heading else ""
            if not title:
                continue
            main = detail.find("main") or detail.find("article") or detail.body
            description = re.sub(r"\s+", " ", main.get_text(" ", strip=True))[:3000] if main else ""
            if looks_expired(title, description):
                continue
            deadline = None
            match = re.search(r"(?:closing date|closes)[:\s]+([A-Za-z]+\s+\d{1,2},?\s+\d{4}|\d{1,2}\s+[A-Za-z]+\s+\d{4})", description, re.I)
            if match:
                raw = match.group(1).replace(",", "")
                for fmt in ("%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y"):
                    try:
                        deadline = datetime.strptime(raw, fmt).date().isoformat()
                        break
                    except ValueError:
                        pass
            if deadline and date.fromisoformat(deadline) < datetime.now(SAST).date():
                continue
            apply_url = None
            for anchor in detail.find_all("a", href=True):
                label = re.sub(r"\s+", " ", anchor.get_text(" ", strip=True)).strip().casefold()
                if label in {"apply now", "click here to apply", "apply here", "apply online"}:
                    target = requests.compat.urljoin(detail_url, anchor["href"])
                    if is_http_url(target) and "graduates24.com" not in urlsplit(target).netloc.lower():
                        apply_url = target
                        break
            found.append({
                "url": detail_url, "title": title, "description": description,
                "opportunity_type": kind, "source_category": "graduates24",
                "closing_date": deadline, "application_url": apply_url,
            })
    return found


def select_queries(now: datetime, count: int):
    count = max(1, min(count, len(SEARCH_QUERIES)))
    run_slot = 1 if now.hour >= 12 else 0
    start = ((now.date().toordinal() * 2 + run_slot) * count) % len(SEARCH_QUERIES)
    return [SEARCH_QUERIES[(start + offset) % len(SEARCH_QUERIES)] for offset in range(count)]


def search_web(query: str, limit: int):
    result = http_json(
        "POST", f"{FIRECRAWL_URL}/search",
        headers=firecrawl_headers(),
        payload={
            "query": query,
            "limit": limit,
            "sources": [{"type": "web"}],
            "country": "ZA",
        },
    )
    data = result.get("data") or {}
    return data.get("web") or data.get("results") or []


def build_supabase_endpoint(configured_url: str) -> str:
    """Accept the project URL, or the common mistaken URL ending in /rest/v1/."""
    parsed = urlsplit((configured_url or "").strip().rstrip("/"))
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError("SUPABASE_URL must be the HTTPS Supabase project URL.")

    path = parsed.path.rstrip("/")
    for suffix in ("/rest/v1/opportunities", "/rest/v1"):
        if path.endswith(suffix):
            path = path[:-len(suffix)]
            break

    if path not in ("", "/"):
        raise ValueError(
            "SUPABASE_URL must be the project URL, optionally ending in /rest/v1; "
            "do not include a table name or any other path."
        )

    base_url = urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))
    return base_url + "/rest/v1/opportunities"


def supabase_url():
    return build_supabase_endpoint(env("SUPABASE_URL"))


def supabase_headers(prefer=None):
    # sb_secret_* is an opaque API key. Keep it in GitHub Secrets only.
    headers = {
        "apikey": env("SUPABASE_SECRET_KEY"),
        "Content-Type": "application/json",
    }
    if prefer:
        headers["Prefer"] = prefer
    return headers


def lookup(column: str, value: str):
    rows = http_json(
        "GET", supabase_url(), headers=supabase_headers(),
        params={"select": "id,status", column: f"eq.{value}", "limit": "1"},
    )
    return rows[0] if rows else None


def save_pending(record):
    existing = lookup("source_url", record["source_url"])
    if existing:
        # A repeat discovery cannot alter reviewed fields or publication status.
        http_json(
            "PATCH", supabase_url(), headers=supabase_headers("return=minimal"),
            params={"id": f"eq.{existing['id']}"},
            payload={"last_verified_at": record["last_verified_at"]},
        )
        return "already_seen"

    existing = lookup("dedup_key", record["dedup_key"])
    if existing:
        return "duplicate_content"

    response = requests.post(
        supabase_url(), headers=supabase_headers("return=minimal"),
        json=record, timeout=90,
    )
    if response.status_code == 409:
        return "duplicate_race"
    if not response.ok:
        raise RuntimeError(
            f"Supabase insert failed ({response.status_code}): {response.text[:500]}"
        )
    return "inserted"


def expire_past_deadlines():
    today = datetime.now(SAST).date().isoformat()
    response = requests.patch(
        supabase_url(), headers=supabase_headers("return=minimal"),
        params={
            "closing_date": f"lt.{today}",
            "status": "in.(pending_review,published)",
        },
        json={"status": "expired", "is_active": False},
        timeout=90,
    )
    if not response.ok:
        raise RuntimeError(
            f"Expiry update failed ({response.status_code}): {response.text[:500]}"
        )


def main():
    max_results = max(1, min(int(os.getenv("MAX_RESULTS_PER_QUERY", "4")), 10))
    max_candidates = max(1, int(os.getenv("MAX_CANDIDATES_PER_RUN", "20")))
    search_count = max(1, min(int(os.getenv("MAX_SEARCHES_PER_RUN", "6")), 8))

    queries = select_queries(datetime.now(SAST), search_count)
    seen = set()
    searched = failed_searches = processed = inserted = skipped = errors = 0

    # Direct requests to Graduates24 do not consume Firecrawl credits.
    directory_items = graduates24_candidates()
    log.info("Graduates24 discovery returned %s candidate pages.", len(directory_items))
    for item in directory_items:
        record = candidate_record(item)
        if not record or record["source_url"] in seen:
            skipped += 1
            continue
        seen.add(record["source_url"])
        processed += 1
        try:
            outcome = save_pending(record)
            if outcome == "inserted":
                inserted += 1
                log.info("Queued Graduates24 candidate: %s", record["title"])
            else:
                skipped += 1
        except Exception:
            errors += 1
            log.exception("Could not save Graduates24 candidate: %s", record["source_url"])

    for query in queries:
        try:
            results = search_web(query, max_results)
            searched += 1
        except Exception:
            failed_searches += 1
            log.exception("Search failed: %s", query)
            continue

        for item in results:
            if processed >= max_candidates:
                break
            record = candidate_record(item)
            if not record or record["source_url"] in seen:
                skipped += 1
                continue

            seen.add(record["source_url"])
            processed += 1
            try:
                outcome = save_pending(record)
                if outcome == "inserted":
                    inserted += 1
                    log.info("Queued for human review: %s", record["title"])
                else:
                    skipped += 1
                    log.info("Skipped previously discovered listing: %s", record["source_url"])
            except Exception:
                errors += 1
                log.exception("Could not save candidate: %s", record["source_url"])

        if processed >= max_candidates:
            break

    try:
        expire_past_deadlines()
    except Exception:
        errors += 1
        log.exception("Could not expire past-deadline opportunities")

    log.info(
        "Discovery complete: searches_succeeded=%s searches_failed=%s "
        "candidates_checked=%s new_pending=%s skipped=%s errors=%s",
        searched, failed_searches, processed, inserted, skipped, errors,
    )

    if searched == 0:
        raise SystemExit(
            "No discovery searches succeeded. Check Firecrawl credentials and rate limits."
        )
    if errors:
        raise SystemExit(f"Collection completed with {errors} save/expiry errors; inspect Actions logs.")


if __name__ == "__main__":
    main()
