"""Daily remote job digest: Adzuna and other public boards, ranked against the stored matching profile."""

import json
import re
from datetime import date, datetime
from html import unescape
from os import getenv
from typing import Any, Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from urllib.request import Request, urlopen

from app.clock import at_clock, heading_date, next_midnight
from app.delivery import Due, Message
from app import job_sources
from app.job_sources import official_url
from app.llm import complete
from app.tracing import observation
from db.nudges import (
    get_setting,
    remember_seen_jobs,
    seen_job_keys,
    sent_job_digest_texts,
    set_setting,
)
from tools.digest import digest_at

from agno.utils.log import log_error

PROFILE_KEY = "job_profile"
PENDING_KEY = "jobs_pending"
_DIGEST_URL = re.compile(r"https?://\S+")
ADZUNA_COUNTRIES = ("br", "us")
MAX_DAYS_OLD = 2
MAX_PER_SEARCH = 20
MAX_JOBS = 8
# CV timeline, internships included. Used when the stored profile has no years value.
CANDIDATE_YEARS = 4.5
RANK_MAX_TOKENS = 2000
POSTING_TIMEOUT = 10
POSTING_MAX_BYTES = 1_500_000
ADZUNA_SNIPPET_CHARS = 500

DEFAULT_PROFILE: dict[str, Any] = {
    "roles": ["AI Engineer", "Forward Deployed Engineer"],
    "seniority": ["mid", "senior"],
    "years": CANDIDATE_YEARS,
    "location": "remote",
    "regions": ["LATAM", "worldwide"],
    "languages": ["English"],
    "skills": [
        "Python",
        "LLMs",
        "Generative AI",
        "RAG",
        "LangChain",
        "LangGraph",
        "FastAPI",
        "SQL",
        "agentic workflows",
        "Java",
        "Spring Boot",
        "MongoDB",
        "FAISS",
        "Milvus",
        "Redis",
        "GCP",
        "Docker",
        "Kubernetes",
        "Langfuse",
        "LangSmith",
    ],
    "exclude_companies": ["Settlemate"],
    "exclude_title_terms": [
        "intern",
        "internship",
        "junior",
        "jr.",
        "staff",
        "principal",
        "director",
        "head of",
        "vp ",
        "vice president",
    ],
}

_REMOTE = re.compile(
    r"\b(remote|remoto|anywhere|worldwide|latam|latin america|work from home|wfh|distributed|home office)\b",
    re.I,
)
_ROLE = re.compile(
    r"\b(ai engineer|artificial intelligence engineer|machine learning engineer|ml engineer|"
    r"llm engineer|applied ai|generative ai|forward[- ]deployed|fde)\b",
    re.I,
)
_PORTUGUESE_TITLE = re.compile(r"\b(engenheiro|desenvolvedor|vaga|est[aá]gio)\b", re.I)
_LINKEDIN = re.compile(r"(^|\.)linkedin\.com$", re.I)
_ADZUNA_HOST = re.compile(r"(^|\.)adzuna\.", re.I)
_ADZUNA_LAND = re.compile(r"^/(?:jobs/)?land/ad/(\d+)/?$", re.I)
_ADZUNA_DETAILS = re.compile(r"^/(?:jobs/)?details/(\d+)/?$", re.I)
_LD_JSON = re.compile(
    r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.I | re.S,
)
_TAGS = re.compile(r"(?is)<(script|style).*?>.*?</\1>|<[^>]+>")
_YEARS = re.compile(
    r"(?:(?P<qual>at least|minimum(?: of)?|min\.?|over|more than)\s+)?"
    r"(?P<min>\d+(?:\.\d+)?)\s*\+?\s*"
    r"(?:(?:-|–|to)\s*\d+(?:\.\d+)?\s*)?"
    r"(?:\+\s*)?"
    r"(?:years?|yrs?)\b"
    r"(?!\s+ago)",
    re.I,
)
_WORD_YEARS = re.compile(
    r"\b(?P<word>one|two|three|four|five|six|seven|eight|nine|ten)"
    r"(?:\s*\+|\s+plus)?\s+(?:years?|yrs?)\b(?!\s+ago)",
    re.I,
)
_OPTIONAL_YEARS = re.compile(r"\b(preferred|nice[- ]to[- ]have|bonus)\b", re.I)
_UNAVAILABLE_REGION = re.compile(
    r"not available in your region|"
    r"n[aã]o est[aá] dispon[ií]vel (?:na |em )?(?:sua |a sua )?regi[aã]o|"
    r"indispon[ií]vel (?:na|para a) sua regi[aã]o",
    re.I,
)
_OPEN_REGION = re.compile(
    r"\b(worldwide|world[- ]wide|anywhere in the world|globally|global remote|"
    r"latam|latin america|south america)\b",
    re.I,
)
_BRAZIL_PLACE = re.compile(r"\b(brazil|brasil)\b", re.I)
_LATAM_PLACE = re.compile(
    r"\b(mexico|méxico|argentina|colombia|chile|peru|perú|uruguay|paraguay|bolivia|"
    r"ecuador|venezuela|costa rica|panama|guatemala|honduras|el salvador|nicaragua|"
    r"dominican republic|puerto rico)\b",
    re.I,
)
_BRAZIL_CITY = re.compile(
    r"\b(s[aã]o paulo|rio de janeiro|belo horizonte|bras[ií]lia|curitiba|porto alegre|"
    r"recife|salvador|fortaleza|campinas|manaus|bel[eé]m|goi[aâ]nia|florian[oó]polis|"
    r"vit[oó]ria|natal|jo[aã]o pessoa|macei[oó]|teresina|s[aã]o lu[ií]s|campo grande|"
    r"cuiab[aá]|porto velho|macap[aá]|boa vista|palmas|aracaju)\b",
    re.I,
)
_BRL_PAY = re.compile(r"R\$\s*[\d.]|\bBRL\b|\breais\b", re.I)
_USD_PAY = re.compile(r"(?:US)?\$\s*\d|\bUSD\b|\bpayrate\b", re.I)
_PAGE_HEADERS = (
    {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    },
    {"User-Agent": "Centi/1.0", "Accept": "text/html,application/xhtml+xml"},
)
_LOCKED_PHRASE = re.compile(
    r"\b("
    r"(?:us|usa|u\.s\.a?|united states)[- ]only|"
    r"only (?:open )?(?:to|for|in) (?:candidates? )?(?:in |from )?(?:the )?(?:us|usa|u\.s\.|united states)|"
    r"must (?:be )?(?:located|based|reside|live) in (?:the )?(?:us|usa|u\.s\.|united states)|"
    r"(?:authorized|eligible) to work in (?:the )?(?:us|usa|u\.s\.|united states)|"
    r"(?:us|u\.s\.) work authorization|"
    r"north america only|"
    r"(?:uk|united kingdom|canada|eu|europe|emea)[- ]only"
    r")\b",
    re.I,
)
_RESIDE_LOCK = re.compile(
    r"(?:must|need to)\s+(?:be\s+)?(?:located|based|reside|live)\s+in\s+([^.;\n]+)",
    re.I,
)
_REMOTE_PAREN = re.compile(r"\bremote\s*\(([^)]+)\)", re.I)
_CITIZENSHIP_OR_CLEARANCE = re.compile(
    r"\b(?:u\.s\.|us|united states)\s+citizenship\b|"
    r"\bmust be (?:a |an )?(?:u\.s\.|us|united states) citizen\b|"
    r"\bts/?sci\b",
    re.I,
)
_TITLE_COUNTRY_LOCK = re.compile(
    r"[-–—]\s*(canada|usa|u\.s\.a?|united states|uk|united kingdom)\s*$",
    re.I,
)
_REMOTE_COUNTRY_LOCK = re.compile(
    r"\bremote\s*[-–,]\s*(?:usa|u\.s\.a?|us|united states|canada|uk|united kingdom)\b|"
    r"\b(?:usa|united states|canada|uk|united kingdom)\s*,\s*remote\b|"
    r"\bremote\s*,\s*(?:us|usa|u\.s\.|united states|canada)\b|"
    r"\bremote within (?:canada or united states|(?:the )?(?:united states|usa|canada|us))\b",
    re.I,
)
_WWR_HOST = re.compile(r"(^|\.)weworkremotely\.com$", re.I)
_WWR_JSON_ADDRESS = re.compile(
    r'"hiringOrganization"\s*:\s*\{[^{}]*?"address"\s*:\s*"([^"]+)"',
    re.I | re.S,
)
_HYBRID_OR_ONSITE = re.compile(
    r"\b(hybrid|h[ií]brido|partly from home|partly at the office|"
    r"days onsite|days on-site|onsite weekly|on-site weekly)\b",
    re.I,
)
_OFFICE_CITY = re.compile(
    r"\b(s[aã]o paulo|rio de janeiro|belo horizonte|bras[ií]lia|curitiba|porto alegre|"
    r"recife|salvador|fortaleza|campinas|bogot[aá]|medell[ií]n|santiago|c[oó]rdoba|"
    r"buenos aires|lima|washington|district of columbia)\b",
    re.I,
)
_RECIFE = re.compile(r"\brecife\b", re.I)
_EXCLUDING_PLACE = re.compile(
    r"\b("
    r"us|usa|u\.s\.a?|united states|"
    r"uk|united kingdom|england|scotland|wales|"
    r"canada|australia|germany|france|spain|italy|india|ireland|"
    r"netherlands|poland|portugal|new zealand|singapore|south africa|"
    r"north america|europe|emea|\beu\b"
    r")\b",
    re.I,
)
_US_STATE = re.compile(
    r"\b(alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|"
    r"florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|"
    r"maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|"
    r"nebraska|nevada|new hampshire|new jersey|new mexico|new york|north carolina|"
    r"north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|"
    r"south dakota|tennessee|texas|utah|vermont|virginia|washington|west virginia|"
    r"wisconsin|wyoming|district of columbia)\b"
    r"|,\s*(?:A[LKZR]|C[AOT]|D[CE]|FL|GA|HI|I[ADLN]|K[SY]|LA|M[ADEINOST]|N[CDEHJMVY]|"
    r"O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[AT]|W[AIVY])\b",
    re.I,
)
_WORD_YEAR_VALUE = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}


class JobsError(RuntimeError):
    pass


def jobs_configured() -> bool:
    return bool(getenv("ADZUNA_APP_ID", "").strip() and getenv("ADZUNA_APP_KEY", "").strip())


def load_profile() -> dict[str, Any]:
    """The matching profile. Seeds the CV facts on first read. Contact details are never stored."""
    raw = get_setting(PROFILE_KEY)
    if raw:
        try:
            stored = json.loads(raw)
        except json.JSONDecodeError:
            stored = None
        if isinstance(stored, dict) and stored.get("roles"):
            if "years" not in stored:
                stored["years"] = CANDIDATE_YEARS
                set_setting(PROFILE_KEY, json.dumps(stored))
            return stored
    profile = json.loads(json.dumps(DEFAULT_PROFILE))
    set_setting(PROFILE_KEY, json.dumps(profile))
    return profile


def _adzuna(country: str, what: str) -> list[dict[str, Any]]:
    app_id = getenv("ADZUNA_APP_ID", "").strip()
    app_key = getenv("ADZUNA_APP_KEY", "").strip()
    if not app_id or not app_key:
        raise JobsError("Adzuna is not configured")
    query = urlencode(
        {
            "app_id": app_id,
            "app_key": app_key,
            "results_per_page": str(MAX_PER_SEARCH),
            "what": what,
            "what_or": "remote",
            "max_days_old": str(MAX_DAYS_OLD),
            "sort_by": "date",
            "content-type": "application/json",
        }
    )
    request = Request(
        f"https://api.adzuna.com/v1/api/jobs/{country}/search/1?{query}",
        headers={"User-Agent": "Centi/1.0", "Accept": "application/json"},
    )
    try:
        with urlopen(request, timeout=15) as response:
            payload = json.loads(response.read().decode())
    except Exception as error:
        raise JobsError(f"Adzuna search failed for {country}") from error
    results = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(results, list):
        raise JobsError(f"Adzuna search for {country} returned an unexpected reply")
    return [row for row in results if isinstance(row, dict)]


def _text(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("display_name") or "").strip()
    return str(value or "").strip()


def listing_id(job: dict[str, str]) -> str:
    """Stable listing id: the source id when present, otherwise the posting URL."""
    return (job.get("id") or job.get("link") or "").strip()


def canonical_url(url: str) -> str:
    """Posting URL without tracking params, used to match the same job across sources."""
    raw = (url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    if not parsed.scheme or not parsed.netloc:
        return raw.rstrip("/")
    query = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_")
    ]
    path = parsed.path.rstrip("/") or "/"
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), path, "", urlencode(query), ""))


def _url_keys(url: str) -> set[str]:
    raw = (url or "").strip()
    keys = {raw} if raw else set()
    canon = canonical_url(raw)
    if canon:
        keys.add(canon)
    return keys


def parse_listing(row: dict[str, Any]) -> Optional[dict[str, str]]:
    title = _text(row.get("title"))
    link = _text(row.get("redirect_url") or row.get("url"))
    if not title or not link:
        return None
    host = ""
    if "://" in link:
        host = link.split("://", 1)[1].split("/", 1)[0].split(":", 1)[0].lower()
    if _LINKEDIN.search(host):
        return None
    location_value = row.get("location")
    location = _text(location_value)
    area = ""
    if isinstance(location_value, dict):
        parts = location_value.get("area") or []
        if isinstance(parts, list):
            area = ", ".join(str(part).strip() for part in parts if str(part).strip())
    company = _text(row.get("company"))
    description = _text(row.get("description"))
    return {
        "id": _text(row.get("id")) or link,
        "title": title,
        "company": company,
        "location": location,
        "area": area,
        "link": link,
        "description": description,
    }


def _remembered_jobs() -> tuple[set[str], set[str]]:
    """Ids and URLs already posted. Seeds from earlier Job digest texts after an upgrade."""
    ids, urls = seen_job_keys()
    seeded: list[tuple[str, str]] = []
    for text in sent_job_digest_texts():
        for url in _DIGEST_URL.findall(text):
            cleaned = url.rstrip(").,]")
            if cleaned and cleaned not in urls and cleaned not in ids:
                seeded.append((cleaned, cleaned))
                ids.add(cleaned)
                urls.add(cleaned)
    if seeded:
        remember_seen_jobs(seeded)
    return ids, urls


def already_posted(job: dict[str, str], ids: set[str], urls: set[str]) -> bool:
    job_id = listing_id(job)
    link = (job.get("link") or "").strip()
    if job_id and (job_id in ids or job_id in urls):
        return True
    keys = _url_keys(link)
    if keys & urls or keys & ids:
        return True
    if keys and any(_url_keys(seen) & keys for seen in urls):
        return True
    return False


def _official_link(job: dict[str, str]) -> bool:
    return bool(official_url({"link": job.get("link", ""), "description": "", "posting": ""}))


def unique_jobs(jobs: list[dict[str, str]]) -> list[dict[str, str]]:
    """Keep one listing for each stable id and each posting URL. Prefer an official ATS URL."""
    unique: list[dict[str, str]] = []
    index_by_id: dict[str, int] = {}
    index_by_url: dict[str, int] = {}

    def remember(index: int, job: dict[str, str]) -> None:
        job_id = listing_id(job)
        if job_id:
            index_by_id[job_id] = index
        for key in _url_keys(job.get("link", "")):
            index_by_url[key] = index

    for job in jobs:
        job_id = listing_id(job)
        existing = index_by_id.get(job_id) if job_id else None
        if existing is None:
            for key in _url_keys(job.get("link", "")):
                if key in index_by_url:
                    existing = index_by_url[key]
                    break
        if existing is None:
            remember(len(unique), job)
            unique.append(job)
            continue
        kept = unique[existing]
        if _official_link(job) and not _official_link(kept):
            upgraded = dict(kept)
            upgraded["link"] = job["link"]
            if len(job.get("description", "")) > len(kept.get("description", "")):
                upgraded["description"] = job["description"]
            if job.get("posting") and not kept.get("posting"):
                upgraded["posting"] = job["posting"]
            unique[existing] = upgraded
            remember(existing, upgraded)
    return unique


def _save_pending(day: date, jobs: list[dict[str, str]]) -> None:
    payload = {
        "day": day.isoformat(),
        "jobs": [{"id": listing_id(job), "url": job.get("link", "")} for job in jobs if listing_id(job)],
    }
    set_setting(PENDING_KEY, json.dumps(payload))


def remember_posted_jobs(day: date) -> None:
    """Mark the listings from this day's digest as sent. Runs only after Slack accepts the post."""
    raw = get_setting(PENDING_KEY)
    if not raw:
        return
    try:
        stored = json.loads(raw)
    except json.JSONDecodeError:
        return
    if not isinstance(stored, dict) or stored.get("day") != day.isoformat():
        return
    jobs = stored.get("jobs") or []
    remembered = [
        (str(item.get("id") or ""), str(item.get("url") or ""))
        for item in jobs
        if isinstance(item, dict) and item.get("id")
    ]
    remember_seen_jobs(remembered)
    set_setting(PENDING_KEY, "")


def _blob(job: dict[str, str]) -> str:
    return " ".join(job.get(key, "") for key in ("title", "company", "location", "area", "description"))


def candidate_years(profile: dict[str, Any]) -> float:
    """Years of experience used for matching. Stored profile wins; otherwise the CV timeline."""
    try:
        years = float(profile.get("years", CANDIDATE_YEARS))
    except (TypeError, ValueError):
        return CANDIDATE_YEARS
    return years if years > 0 else CANDIDATE_YEARS


def _optional_years(blob: str, start: int, end: int) -> bool:
    window = blob[max(0, start - 40) : min(len(blob), end + 40)]
    return bool(_OPTIONAL_YEARS.search(window))


def _plain_text(value: str) -> str:
    text = unescape(value or "")
    text = _TAGS.sub(" ", text)
    return " ".join(text.split())


def _adzuna_details_url(link: str) -> str:
    """Adzuna details page for a listing. Land links 403; details pages need utm_medium=api."""
    parsed = urlparse(link)
    if not _ADZUNA_HOST.search(parsed.hostname or ""):
        return ""
    match = _ADZUNA_LAND.match(parsed.path) or _ADZUNA_DETAILS.match(parsed.path)
    if match is None:
        return ""
    query = [(key, value) for key, value in parse_qsl(parsed.query) if key.startswith("utm_")]
    if not any(key == "utm_medium" for key, _ in query):
        query.append(("utm_medium", "api"))
    return urlunparse((parsed.scheme or "https", parsed.netloc, f"/details/{match.group(1)}", "", urlencode(query), ""))


def _adzuna_ad_id(job: dict[str, str]) -> str:
    link = job.get("link", "")
    parsed = urlparse(link)
    if _ADZUNA_HOST.search(parsed.hostname or ""):
        match = _ADZUNA_LAND.match(parsed.path) or _ADZUNA_DETAILS.match(parsed.path)
        if match:
            return match.group(1)
    job_id = listing_id(job)
    return job_id if job_id.isdigit() else ""


def _brazil_details_url(job: dict[str, str]) -> str:
    """Brazil Adzuna details page, which is what a candidate in Recife opens."""
    ad_id = _adzuna_ad_id(job)
    if not ad_id:
        return ""
    return f"https://www.adzuna.com.br/details/{ad_id}?utm_medium=api"


def _posting_urls(job: dict[str, str] | str) -> list[str]:
    link = job if isinstance(job, str) else job.get("link", "")
    urls: list[str] = []
    if isinstance(job, dict):
        official = official_url(job)
        if official:
            urls.append(official)
    details = _adzuna_details_url(link)
    if details:
        urls.append(details)
    if isinstance(job, dict):
        brazil = _brazil_details_url(job)
        if brazil and brazil not in urls:
            urls.append(brazil)
    if link and link not in urls:
        urls.append(link)
    return urls


def _ld_items(payload: Any) -> list[Any]:
    if isinstance(payload, list):
        items: list[Any] = []
        for item in payload:
            items.extend(_ld_items(item))
        return items
    if isinstance(payload, dict):
        graph = payload.get("@graph")
        if isinstance(graph, list):
            return _ld_items(graph)
        return [payload]
    return []


def _job_posting_items(page: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for match in _LD_JSON.finditer(page):
        try:
            payload = json.loads(match.group(1))
        except json.JSONDecodeError:
            continue
        for item in _ld_items(payload):
            if not isinstance(item, dict):
                continue
            kind = item.get("@type")
            types = kind if isinstance(kind, list) else [kind]
            if any(str(entry) == "JobPosting" for entry in types):
                items.append(item)
    return items


def _job_posting_text(page: str) -> str:
    for item in _job_posting_items(page):
        text = _plain_text(str(item.get("description") or ""))
        if text:
            return text
    return ""


def _place_names(value: Any) -> list[str]:
    names: list[str] = []
    if isinstance(value, list):
        for item in value:
            names.extend(_place_names(item))
        return names
    if isinstance(value, dict):
        for key in ("name", "addressCountry", "addressRegion", "addressLocality"):
            if value.get(key):
                names.extend(_place_names(value.get(key)))
        if value.get("address"):
            names.extend(_place_names(value.get("address")))
        return names
    text = str(value or "").strip()
    return [text] if text else []


def _job_posting_requirements(page: str) -> str:
    names: list[str] = []
    for item in _job_posting_items(page):
        names.extend(_place_names(item.get("applicantLocationRequirements")))
    return " ".join(names)


def _job_posting_offices(page: str) -> str:
    names: list[str] = []
    for item in _job_posting_items(page):
        names.extend(_place_names(item.get("jobLocation")))
    return " ".join(names)


def _wwr_json_address(page: str) -> str:
    """WWR JSON-LD hiringOrganization.address, even when the JSON is not strict."""
    match = _WWR_JSON_ADDRESS.search(page or "")
    return match.group(1).strip() if match else ""


def _is_wwr_url(url: str) -> bool:
    host = ""
    if "://" in (url or ""):
        host = url.split("://", 1)[1].split("/", 1)[0].split(":", 1)[0].lower()
    return bool(_WWR_HOST.search(host))


def _usable_posting(text: str) -> bool:
    lowered = text.casefold()
    if len(text) < 40:
        return False
    if "access denied" in lowered and len(text) < 400:
        return False
    return True


def _read_page(url: str) -> str:
    last_error: Optional[Exception] = None
    for headers in _PAGE_HEADERS:
        request = Request(url, headers=headers)
        try:
            with urlopen(request, timeout=POSTING_TIMEOUT) as response:
                raw = response.read(POSTING_MAX_BYTES)
                charset = response.headers.get_content_charset() or "utf-8"
            return raw.decode(charset, "replace")
        except Exception as error:
            last_error = error
    if last_error:
        raise last_error
    raise OSError("posting unavailable")


def _read_listing_pages(job: dict[str, str]) -> list[str]:
    pages: list[str] = []
    for url in _posting_urls(job):
        try:
            pages.append(_read_page(url))
        except Exception:
            continue
    return pages


def full_posting(job: dict[str, str]) -> str:
    """Full posting text from Adzuna or the redirect page, or empty if it cannot be read."""
    snippet = job.get("description", "")
    if len(snippet) > ADZUNA_SNIPPET_CHARS and not snippet.endswith(("...", "…")):
        return snippet
    for page in _read_listing_pages(job):
        posting = _job_posting_text(page)
        text = posting or _plain_text(page)
        if _usable_posting(text) and (posting or len(text) > len(snippet)):
            return text
    return ""


def with_full_posting(job: dict[str, str]) -> dict[str, str]:
    """Attach the full posting and page text when they can be read. Fetch failures keep the snippet."""
    job = job_sources.enrich_official(job)
    if job.get("posting") and job.get("page"):
        return job
    pages = _read_listing_pages(job)
    if not pages:
        if job.get("posting"):
            return job
        text = full_posting(job)
        if not text:
            return job
        enriched = dict(job)
        enriched["posting"] = text
        return enriched
    enriched = dict(job)
    page_text = " ".join(_plain_text(page) for page in pages if page)
    if page_text:
        enriched["page"] = page_text
    wwr_page = _is_wwr_url(job.get("link", ""))
    wwr_address = " ".join(part for part in (_wwr_json_address(page) for page in pages) if part)
    if wwr_address:
        enriched["area"] = wwr_address
        if _REMOTE_COUNTRY_LOCK.search(wwr_address) and not _BRAZIL_PLACE.search(wwr_address):
            enriched["requirements"] = wwr_address
    requirements = " ".join(part for part in (_job_posting_requirements(page) for page in pages) if part)
    if requirements and not wwr_page:
        enriched["requirements"] = requirements
    elif requirements and not enriched.get("requirements"):
        enriched["requirements"] = requirements
    offices = " ".join(part for part in (_job_posting_offices(page) for page in pages) if part)
    if offices:
        enriched["area"] = " ".join(part for part in (enriched.get("area", ""), offices) if part)
    if not enriched.get("posting"):
        snippet = job.get("description", "")
        posting = ""
        if len(snippet) > ADZUNA_SNIPPET_CHARS and not snippet.endswith(("...", "…")):
            posting = snippet
        else:
            for page in pages:
                extracted = _job_posting_text(page)
                text = extracted or _plain_text(page)
                if _usable_posting(text) and (extracted or len(text) > len(snippet)):
                    posting = text
                    break
        if posting:
            enriched["posting"] = posting
    return enriched


def required_years(job: dict[str, str]) -> Optional[float]:
    """Highest clearly required years in the title or posting text, or None if unstated."""
    blob = f"{job.get('title', '')} {job.get('description', '')} {job.get('posting', '')}"
    found: list[float] = []
    for match in _YEARS.finditer(blob):
        if _optional_years(blob, match.start(), match.end()):
            continue
        found.append(float(match.group("min")))
    for match in _WORD_YEARS.finditer(blob):
        if _optional_years(blob, match.start(), match.end()):
            continue
        found.append(float(_WORD_YEAR_VALUE[match.group("word").casefold()]))
    return max(found) if found else None


def fits_experience(job: dict[str, str], profile: dict[str, Any]) -> bool:
    """Keep a listing unless its required years are clearly above the candidate's."""
    needed = required_years(job)
    return needed is None or needed <= candidate_years(profile)


def _job_text(job: dict[str, str]) -> str:
    """Listing fields that describe the role. Page chrome is excluded."""
    return " ".join(
        job.get(key, "")
        for key in ("title", "location", "area", "description", "posting", "requirements")
    )


def _region_blob(job: dict[str, str]) -> str:
    return " ".join((_job_text(job), job.get("page", "")))


def _place_open_to_brazil(place: str) -> bool:
    """Worldwide, LATAM as a region, or Brazil. A LATAM country list is not enough."""
    return bool(_OPEN_REGION.search(place) or _BRAZIL_PLACE.search(place))


def _place_locked(place: str) -> bool:
    if not place.strip() or _place_open_to_brazil(place):
        return False
    return bool(
        _EXCLUDING_PLACE.search(place) or _US_STATE.search(place) or _LATAM_PLACE.search(place)
    )


def _brazil_city_locked(job: dict[str, str]) -> bool:
    place = f"{job.get('location', '')} {job.get('area', '')}"
    if not _BRAZIL_CITY.search(place):
        return False
    return not _REMOTE.search(_job_text(job))


def _brl_only(job: dict[str, str]) -> bool:
    text = _job_text(job)
    return bool(_BRL_PAY.search(text) and not _USD_PAY.search(text))


def _lock_text(job: dict[str, str]) -> str:
    """Role text plus posting page. Used for locks the search API hides."""
    return " ".join((_job_text(job), job.get("page", "")))


def _named_places_exclude_brazil(places: str) -> bool:
    text = places.strip()
    if not text or _place_open_to_brazil(text):
        return False
    return bool(_LATAM_PLACE.search(text) or _EXCLUDING_PLACE.search(text) or _US_STATE.search(text))


def _residence_excludes_brazil(text: str) -> bool:
    """Drop a reside/located lock whose country list leaves Brazil out."""
    for match in _RESIDE_LOCK.finditer(text):
        if _named_places_exclude_brazil(match.group(1)):
            return True
    for match in _REMOTE_PAREN.finditer(text):
        if _named_places_exclude_brazil(match.group(1)):
            return True
    return False


def _country_lock_excludes_brazil(job: dict[str, str]) -> bool:
    """Drop Remote - USA / Remote - Canada and a title ending in - Canada.

    A We Work Remotely `Anywhere in the World` label does not override those
    locks. Official Brazil, LATAM, or worldwide locations still stay.
    """
    title = job.get("title", "")
    if _TITLE_COUNTRY_LOCK.search(title) and not _BRAZIL_PLACE.search(title):
        return True
    listed = " ".join(job.get(key, "") for key in ("location", "area", "requirements"))
    if _REMOTE_COUNTRY_LOCK.search(listed) and not _BRAZIL_PLACE.search(listed):
        return True
    rest = " ".join(job.get(key, "") for key in ("title", "description", "posting", "page"))
    if not _REMOTE_COUNTRY_LOCK.search(rest):
        return False
    if _BRAZIL_PLACE.search(listed):
        return False
    if _OPEN_REGION.search(listed) and re.search(r"\blatam\b", listed, re.I):
        return False
    return True


def _hybrid_excludes_recife(job: dict[str, str]) -> bool:
    """Drop hybrid or office roles whose cities do not include Recife.

    Occasional travel or twice-a-year meetings on a 100% remote Brazil role
    are not a hybrid office lock.
    """
    text = " ".join((_lock_text(job), job.get("link", ""))).replace("-", " ")
    if not _HYBRID_OR_ONSITE.search(text):
        return False
    if _RECIFE.search(text):
        return False
    if _OFFICE_CITY.search(text) or _US_STATE.search(text):
        return True
    if re.search(r"\b(d\.c\.|washington,?\s*d\.?c\.?)\b", text, re.I):
        return True
    return False


def fits_region(job: dict[str, str]) -> bool:
    """Keep a remote listing unless he cannot apply from Recife.

    Drop a region-blocked page, an explicit country lock, a residence lock
    whose countries exclude Brazil, applicant location requirements that
    exclude Brazil, a hybrid office list that excludes Recife, U.S.
    citizenship or TS/SCI, a Brazil city-locked role, or BRL-only pay.
    A US location label alone is not a lock. Empty Himalayas restrictions
    do not override a lock in the posting body. Adzuna country-picker
    chrome that mentions Brazil is not an open region. We Work Remotely
    `Anywhere in the World` is not enough when the title, WWR page,
    JSON-LD address, or official posting locks the role to USA, Canada,
    or another country that excludes Brazil.
    """
    job_text = _job_text(job)
    page = job.get("page", "")
    lock_text = _lock_text(job)
    if _UNAVAILABLE_REGION.search(page) or _UNAVAILABLE_REGION.search(job_text):
        return False
    if _LOCKED_PHRASE.search(job_text) or _LOCKED_PHRASE.search(page):
        return False
    if _CITIZENSHIP_OR_CLEARANCE.search(lock_text):
        return False
    if _residence_excludes_brazil(lock_text):
        return False
    if _country_lock_excludes_brazil(job):
        return False
    if _hybrid_excludes_recife(job):
        return False
    open_to_him = bool(_OPEN_REGION.search(job_text) or _BRAZIL_PLACE.search(job_text))
    requirements = job.get("requirements", "")
    if _place_locked(requirements) and not open_to_him:
        return False
    if _place_locked(requirements) and _REMOTE_COUNTRY_LOCK.search(requirements) and not _BRAZIL_PLACE.search(requirements):
        return False
    if _brl_only(job) or _brazil_city_locked(job):
        return False
    return True


def fits_listing(job: dict[str, str], profile: dict[str, Any]) -> bool:
    title = job.get("title", "")
    blob = _blob(job)
    if _PORTUGUESE_TITLE.search(title):
        return False
    if not _ROLE.search(title) and not _ROLE.search(blob):
        return False
    if profile.get("location") == "remote" and not _REMOTE.search(blob):
        return False
    lowered_title = f" {title.casefold()} "
    for term in profile.get("exclude_title_terms") or []:
        if term.casefold() in lowered_title:
            return False
    company = job.get("company", "").casefold()
    for name in profile.get("exclude_companies") or []:
        if name.casefold() and name.casefold() in company:
            return False
    return True


def is_match(job: dict[str, str], profile: dict[str, Any]) -> bool:
    return fits_listing(job, profile) and fits_region(job) and fits_experience(job, profile)


def keyword_score(job: dict[str, str], profile: dict[str, Any]) -> int:
    blob = _blob(job).casefold()
    title = job.get("title", "").casefold()
    score = 0
    for skill in profile.get("skills") or []:
        if str(skill).casefold() in blob:
            score += 2
    for role in profile.get("roles") or []:
        if str(role).casefold() in title:
            score += 5
    if "senior" in title:
        score += 2
    if "forward" in title and "deploy" in title:
        score += 3
    return score


def _adzuna_listings(profile: dict[str, Any]) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    for country in ADZUNA_COUNTRIES:
        for role in profile.get("roles") or []:
            for row in _adzuna(country, str(role)):
                job = parse_listing(row)
                if job is not None:
                    found.append(job)
    return found


def search_jobs(profile: dict[str, Any]) -> list[dict[str, str]]:
    posted_ids, posted_urls = _remembered_jobs()
    listings: list[dict[str, str]] = []
    successes = 0
    try:
        listings.extend(_adzuna_listings(profile))
        successes += 1
    except Exception as error:
        log_error(f"Adzuna search failed: {error}")
    for name, attr in (
        ("Get on Board", "fetch_getonboard"),
        ("Remotive", "fetch_remotive"),
        ("Himalayas", "fetch_himalayas"),
        ("We Work Remotely", "fetch_wwr"),
    ):
        try:
            listings.extend(getattr(job_sources, attr)(profile))
            successes += 1
        except Exception as error:
            log_error(f"{name} search failed: {error}")
    if successes == 0:
        raise JobsError("Job search failed")
    found: list[dict[str, str]] = []
    for job in unique_jobs([job_sources.enrich_official(job) for job in listings]):
        if already_posted(job, posted_ids, posted_urls):
            continue
        if not fits_listing(job, profile):
            continue
        job = with_full_posting(job)
        if fits_region(job) and fits_experience(job, profile):
            found.append(job)
    return found


def _rank_prompt(profile: dict[str, Any], jobs: list[dict[str, str]]) -> str:
    packed = "\n".join(
        f"{job['id']}. {job['title']} at {job['company'] or 'unknown'} ({job['location'] or 'n/a'}). "
        f"{job['description'][:240]}"
        for job in jobs
    )
    return (
        "Rank these remote job listings for this matching profile. "
        "Use only the listings and the profile. Do not invent jobs. "
        f"Drop listings whose required experience is clearly above {candidate_years(profile)} years. "
        "Drop listings he cannot apply to from Recife: a region-unavailable page, an explicit country lock such as US-only, "
        "Remote - USA, Remote - Canada, a title ending in - Canada, a residence lock whose countries exclude Brazil, "
        "applicant location requirements that exclude Brazil, "
        "US work authorization, U.S. citizenship or TS/SCI, a hybrid office list that excludes Recife, "
        "a Brazil city-locked role, or BRL-only pay. We Work Remotely Anywhere in the World is not enough when the official posting is country-locked. "
        "Keep remote worldwide, LATAM, and remote USD roles he can apply to from Recife. "
        'Reply with JSON only, shaped as {"ids": ["...", ...]}: ids are listing ids from best match to worst, '
        "including only listings that fit the profile.\n\n"
        f"Profile: {json.dumps({**{key: profile[key] for key in ('roles', 'seniority', 'location', 'regions', 'languages', 'skills') if key in profile}, 'years': candidate_years(profile)})}\n\n"
        f"{packed}"
    )


def _rank_payload(raw: str) -> Any:
    text = (raw or "").strip()
    fence = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.S | re.I)
    if fence:
        text = fence.group(1).strip()
    for opener, closer in (("{", "}"), ("[", "]")):
        start, end = text.find(opener), text.rfind(closer)
        if start == -1 or end <= start:
            continue
        try:
            return json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            continue
    raise ValueError("no JSON object in the reply")


def _rank_ids(raw: str) -> list[str]:
    payload = _rank_payload(raw)
    if isinstance(payload, dict):
        ids = payload.get("ids") or []
    elif isinstance(payload, list):
        ids = payload
    else:
        raise ValueError("no JSON object in the reply")
    if not isinstance(ids, list):
        raise ValueError("no JSON object in the reply")
    return [str(item) for item in ids]


def rank_jobs(jobs: list[dict[str, str]], profile: dict[str, Any]) -> list[dict[str, str]]:
    eligible = [job for job in jobs if fits_region(job) and fits_experience(job, profile)]
    scored = sorted(eligible, key=lambda job: keyword_score(job, profile), reverse=True)
    if not scored:
        return []
    by_id = {job["id"]: job for job in scored}
    try:
        raw = complete(_rank_prompt(profile, scored[:20]), max_tokens=RANK_MAX_TOKENS)
        ids = _rank_ids(raw)
        ranked = [by_id[item] for item in ids if item in by_id]
        leftover = [job for job in scored if job["id"] not in {item["id"] for item in ranked}]
        ordered = ranked + leftover
    except Exception as error:
        log_error(f"Job ranking failed: {error}")
        ordered = scored
    return unique_jobs(ordered)[:MAX_JOBS]


def _line(job: dict[str, str]) -> str:
    company = job["company"] or "Unknown company"
    location = job["location"] or "Remote"
    return f"• *{job['title']}* — {company} ({location})\n  {job['link']}"


def compose_job_digest(now: datetime) -> Message:
    profile = load_profile()
    with observation(
        "write-job-digest",
        as_type="chain",
        input={"roles": profile.get("roles"), "location": profile.get("location")},
        metadata={"nudge": "job-digest"},
        tags=["nudge"],
    ) as trace:
        with observation(
            "fetch-jobs",
            as_type="retriever",
            input={
                "countries": list(ADZUNA_COUNTRIES),
                "roles": profile.get("roles"),
                "sources": ["Adzuna", "Get on Board", "Remotive", "Himalayas", "We Work Remotely"],
            },
        ) as step:
            found = search_jobs(profile)
            step.update(output=[{"id": job["id"], "title": job["title"]} for job in found])
        ranked = unique_jobs(rank_jobs(found, profile))
        _save_pending(now.date(), ranked)
        heading = f"*Jobs, {heading_date(now.date())}*"
        if not ranked:
            text = f"{heading}\nNo matching remote jobs today."
        else:
            text = heading + "\n" + "\n".join(_line(job) for job in ranked)
        trace.update(output={"count": len(ranked)})
    return Message(text)


def job_key(day: date) -> str:
    return f"jobs:{day.isoformat()}"


def job_nudges(now: datetime) -> list[Due]:
    load_profile()
    if not jobs_configured() or now < at_clock(now, digest_at()):
        return []
    day = now.date()
    return [
        Due(
            key=job_key(day),
            compose=lambda: compose_job_digest(now),
            expires_at=next_midnight(now),
            on_sent=lambda: remember_posted_jobs(day),
        )
    ]
