"""Public job feeds besides Adzuna. Each source uses an API, RSS, or JSON board."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from html import unescape
from typing import Any, Optional
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from agno.utils.log import log_error

MAX_PER_SEARCH = 20
FEED_TIMEOUT = 15
POSTING_MAX_BYTES = 1_500_000
_TAGS = re.compile(r"(?is)<(script|style).*?>.*?</\1>|<[^>]+>")
_LINKEDIN = re.compile(r"(^|\.)linkedin\.com$", re.I)
_WORLDWIDE_WWR = re.compile(
    r"\b(anywhere in the world|worldwide|world[- ]wide|anywhere|latam|latin america)\b",
    re.I,
)
_US_ONLY_WWR = re.compile(r"\b(usa only|us only|united states only|north america only)\b", re.I)
_ATS_URL = re.compile(
    r"https?://(?:boards(?:-api)?\.greenhouse\.io|job-boards\.greenhouse\.io|"
    r"jobs\.lever\.co|api\.lever\.co|jobs\.ashbyhq\.com)/[^\s\"'<>]+",
    re.I,
)
_GREENHOUSE = re.compile(
    r"https?://(?:boards(?:-api)?\.greenhouse\.io|job-boards\.greenhouse\.io)/"
    r"(?:v1/boards/)?(?P<board>[^/]+)/jobs/(?P<id>\d+)",
    re.I,
)
_GREENHOUSE_JID = re.compile(r"[?&]gh_jid=(?P<id>\d+)", re.I)
_LEVER = re.compile(
    r"https?://(?:jobs|api)\.lever\.co/(?:v0/postings/)?(?P<company>[^/]+)/(?P<id>[0-9a-f-]{8,})",
    re.I,
)
_ASHBY = re.compile(
    r"https?://jobs\.ashbyhq\.com/(?P<board>[^/]+)/(?P<id>[0-9a-f-]{8,})",
    re.I,
)
_HEADERS = {"User-Agent": "Centi/1.0", "Accept": "application/json, application/rss+xml, application/xml, text/xml, */*"}
_DC_CREATOR = "{http://purl.org/dc/elements/1.1/}creator"
_WWR_HOST = re.compile(r"(^|\.)weworkremotely\.com$", re.I)
_WWR_HEADQUARTERS = re.compile(r"Headquarters:\s*</strong>\s*([^<]+)", re.I)
_WWR_JSON_ADDRESS = re.compile(
    r'"hiringOrganization"\s*:\s*\{[^{}]*?"address"\s*:\s*"([^"]+)"',
    re.I | re.S,
)
_WWR_PAGE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}


class SourceError(RuntimeError):
    pass


def _plain(value: Any) -> str:
    text = unescape(str(value or ""))
    text = _TAGS.sub(" ", text)
    return " ".join(text.split())


def _host(url: str) -> str:
    if "://" not in url:
        return ""
    return url.split("://", 1)[1].split("/", 1)[0].split(":", 1)[0].lower()


def _linkedin(url: str) -> bool:
    return bool(_LINKEDIN.search(_host(url)))


def _read(url: str, accept: str = "") -> bytes:
    headers = dict(_HEADERS)
    if accept:
        headers["Accept"] = accept
    request = Request(url, headers=headers)
    try:
        with urlopen(request, timeout=FEED_TIMEOUT) as response:
            return response.read(POSTING_MAX_BYTES)
    except Exception as error:
        raise SourceError(f"fetch failed for {url}") from error


def _json(url: str) -> Any:
    try:
        return json.loads(_read(url, "application/json").decode())
    except SourceError:
        raise
    except Exception as error:
        raise SourceError(f"unexpected JSON from {url}") from error


def _xml(url: str) -> ET.Element:
    try:
        return ET.fromstring(_read(url, "application/rss+xml, application/xml, text/xml"))
    except SourceError:
        raise
    except Exception as error:
        raise SourceError(f"unexpected XML from {url}") from error


def _listing(
    *,
    job_id: str,
    title: str,
    company: str,
    location: str,
    link: str,
    description: str,
    area: str = "",
    requirements: str = "",
) -> Optional[dict[str, str]]:
    title = title.strip()
    link = link.strip()
    if not title or not link or _linkedin(link):
        return None
    job = {
        "id": job_id.strip() or link,
        "title": title,
        "company": company.strip(),
        "location": location.strip(),
        "area": area.strip(),
        "link": link,
        "description": description.strip(),
    }
    if requirements.strip():
        job["requirements"] = requirements.strip()
    return job


def _company_name(value: Any) -> str:
    if isinstance(value, dict):
        data = value.get("data")
        if isinstance(data, dict):
            attrs = data.get("attributes")
            if isinstance(attrs, dict) and attrs.get("name"):
                return str(attrs.get("name") or "").strip()
            return str(data.get("id") or "").strip()
        return str(value.get("name") or value.get("display_name") or "").strip()
    return str(value or "").strip()


def parse_getonboard(row: dict[str, Any]) -> Optional[dict[str, str]]:
    attrs = row.get("attributes") if isinstance(row.get("attributes"), dict) else row
    if not isinstance(attrs, dict):
        return None
    links = row.get("links") if isinstance(row.get("links"), dict) else {}
    link = str(links.get("public_url") or attrs.get("public_url") or "").strip()
    countries = attrs.get("countries") or []
    if isinstance(countries, list):
        country_text = ", ".join(str(item).strip() for item in countries if str(item).strip())
    else:
        country_text = str(countries or "").strip()
    modality = str(attrs.get("remote_modality") or "").replace("_", " ")
    remote = "Remote" if attrs.get("remote") else ""
    location = ", ".join(part for part in (remote, modality, country_text) if part)
    parts = [
        _plain(attrs.get("description")),
        _plain(attrs.get("functions")),
        _plain(attrs.get("desirable")),
        _plain(attrs.get("benefits")),
    ]
    salary_min, salary_max = attrs.get("min_salary"), attrs.get("max_salary")
    if salary_min or salary_max:
        parts.append(f"Salary USD {salary_min or ''} {salary_max or ''}".strip())
    requirements = ""
    if country_text and country_text.casefold() != "remote":
        requirements = country_text
    job_id = str(row.get("id") or attrs.get("id") or link).strip()
    return _listing(
        job_id=f"getonbrd:{job_id}" if job_id else link,
        title=str(attrs.get("title") or ""),
        company=_company_name(attrs.get("company")),
        location=location or country_text,
        area=country_text,
        link=link,
        description=" ".join(part for part in parts if part),
        requirements=requirements,
    )


def fetch_getonboard(profile: dict[str, Any]) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    for role in profile.get("roles") or []:
        query = urlencode(
            {
                "query": str(role),
                "per_page": str(MAX_PER_SEARCH),
                "lang": "en",
                "expand[]": "company",
            }
        )
        payload = _json(f"https://www.getonbrd.com/api/v0/search/jobs?{query}")
        rows = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise SourceError("Get on Board search returned an unexpected reply")
        for row in rows:
            if not isinstance(row, dict):
                continue
            job = parse_getonboard(row)
            if job is None or job["id"] in seen:
                continue
            seen.add(job["id"])
            found.append(job)
    return found


def parse_remotive_item(item: ET.Element) -> Optional[dict[str, str]]:
    title = (item.findtext("title") or "").strip()
    link = (item.findtext("link") or item.findtext("guid") or "").strip()
    job_id = (item.findtext("jobId") or "").strip()
    company = (item.findtext("company") or item.findtext(_DC_CREATOR) or "").strip()
    location = (item.findtext("location") or "").strip()
    description = _plain(item.findtext("description") or "")
    category = (item.findtext("category") or "").strip()
    if category:
        description = f"{description} {category}".strip()
    return _listing(
        job_id=f"remotive:{job_id}" if job_id else f"remotive:{link}",
        title=title,
        company=company,
        location=location or "Remote",
        area=location,
        link=link,
        description=description,
        requirements=location,
    )


def parse_remotive_job(row: dict[str, Any]) -> Optional[dict[str, str]]:
    job_id = str(row.get("id") or "").strip()
    link = str(row.get("url") or "").strip()
    location = str(row.get("candidate_required_location") or "").strip()
    salary = str(row.get("salary") or "").strip()
    description = _plain(row.get("description") or "")
    if salary:
        description = f"{description} {salary}".strip()
    return _listing(
        job_id=f"remotive:{job_id}" if job_id else f"remotive:{link}",
        title=str(row.get("title") or ""),
        company=str(row.get("company_name") or ""),
        location=location or "Remote",
        area=location,
        link=link,
        description=description,
        requirements=location,
    )


def fetch_remotive(profile: dict[str, Any]) -> list[dict[str, str]]:
    del profile
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    feeds = (
        "https://remotive.com/remote-jobs/feed/software-development",
        "https://remotive.com/remote-jobs/feed/artificial-intelligence",
        "https://remotive.com/remote-jobs/feed",
    )
    last_error: Optional[Exception] = None
    parsed_any = False
    for url in feeds:
        try:
            root = _xml(url)
        except Exception as error:
            last_error = error
            continue
        parsed_any = True
        for item in root.findall("./channel/item"):
            job = parse_remotive_item(item)
            if job is None or job["id"] in seen:
                continue
            seen.add(job["id"])
            found.append(job)
    if not parsed_any:
        try:
            payload = _json("https://remotive.com/api/remote-jobs")
        except Exception as error:
            raise SourceError("Remotive search failed") from (last_error or error)
        rows = payload.get("jobs") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise SourceError("Remotive search returned an unexpected reply")
        for row in rows:
            if not isinstance(row, dict):
                continue
            job = parse_remotive_job(row)
            if job is None or job["id"] in seen:
                continue
            seen.add(job["id"])
            found.append(job)
    return found


def parse_himalayas(row: dict[str, Any]) -> Optional[dict[str, str]]:
    restrictions = row.get("locationRestrictions") or []
    if isinstance(restrictions, list):
        places = [str(item).strip() for item in restrictions if str(item).strip()]
    else:
        places = [str(restrictions).strip()] if str(restrictions).strip() else []
    location = ", ".join(places) if places else "Worldwide"
    currency = str(row.get("currency") or "").strip()
    salary_min = str(row.get("minSalary") or "").strip()
    salary_max = str(row.get("maxSalary") or "").strip()
    description = _plain(row.get("description") or row.get("excerpt") or "")
    if currency or salary_min or salary_max:
        description = f"{description} {currency} {salary_min}-{salary_max}".strip()
    link = str(row.get("applicationLink") or row.get("guid") or "").strip()
    guid = str(row.get("guid") or link).strip()
    return _listing(
        job_id=f"himalayas:{guid}" if guid else link,
        title=str(row.get("title") or ""),
        company=str(row.get("companyName") or ""),
        location=location,
        area=location,
        link=link,
        description=description,
        requirements=location if places else "Worldwide",
    )


def fetch_himalayas(profile: dict[str, Any]) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    for role in profile.get("roles") or []:
        queries = (
            {"q": str(role), "country": "BR", "sort": "recent"},
            {"q": str(role), "worldwide": "true", "sort": "recent"},
        )
        for params in queries:
            payload = _json(f"https://himalayas.app/jobs/api/search?{urlencode(params)}")
            rows = payload.get("jobs") if isinstance(payload, dict) else None
            if not isinstance(rows, list):
                raise SourceError("Himalayas search returned an unexpected reply")
            for row in rows[:MAX_PER_SEARCH]:
                if not isinstance(row, dict):
                    continue
                job = parse_himalayas(row)
                if job is None or job["id"] in seen:
                    continue
                seen.add(job["id"])
                found.append(job)
    return found


def _wwr_worldwide(region: str) -> bool:
    text = region.strip()
    if not text:
        return False
    if _US_ONLY_WWR.search(text):
        return False
    return bool(_WORLDWIDE_WWR.search(text))


def _wwr_headquarters(raw_description: str) -> str:
    match = _WWR_HEADQUARTERS.search(raw_description or "")
    if match:
        return unescape(match.group(1)).strip()
    plain = _plain(raw_description)
    match = re.search(r"Headquarters:\s*(Remote\s*[-–,]\s*[^.]{1,80}|[^.]{1,80})", plain, re.I)
    return match.group(1).strip() if match else ""


def parse_wwr_item(item: ET.Element) -> Optional[dict[str, str]]:
    region = (item.findtext("region") or "").strip()
    if not _wwr_worldwide(region):
        return None
    raw_title = (item.findtext("title") or "").strip()
    company, title = "", raw_title
    if ": " in raw_title:
        company, title = raw_title.split(": ", 1)
    link = (item.findtext("guid") or item.findtext("link") or "").strip()
    raw_description = item.findtext("description") or ""
    description = _plain(raw_description)
    category = (item.findtext("category") or "").strip()
    if category:
        description = f"{description} {category}".strip()
    headquarters = _wwr_headquarters(raw_description)
    area = headquarters or region
    requirements = headquarters or region
    return _listing(
        job_id=f"wwr:{link}" if link else "",
        title=title,
        company=company,
        location=region,
        area=area,
        link=link,
        description=f"{description} {region}".strip(),
        requirements=requirements,
    )


def fetch_wwr(profile: dict[str, Any]) -> list[dict[str, str]]:
    del profile
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    feeds = (
        "https://weworkremotely.com/categories/remote-programming-jobs.rss",
        "https://weworkremotely.com/categories/remote-devops-sysadmin-jobs.rss",
        "https://weworkremotely.com/categories/all-other-remote-jobs.rss",
    )
    last_error: Optional[Exception] = None
    parsed_any = False
    for url in feeds:
        try:
            root = _xml(url)
        except Exception as error:
            last_error = error
            continue
        parsed_any = True
        for item in root.findall("./channel/item"):
            job = parse_wwr_item(item)
            if job is None or job["id"] in seen:
                continue
            seen.add(job["id"])
            found.append(job)
    if not parsed_any:
        raise SourceError("We Work Remotely search failed") from last_error
    return found


def official_url(job: dict[str, str]) -> str:
    blob = " ".join(job.get(key, "") for key in ("link", "description", "posting", "page"))
    match = _ATS_URL.search(blob)
    if match:
        return match.group(0).rstrip(").,]")
    link = (job.get("link") or "").strip()
    host = _host(link)
    if host.endswith(("greenhouse.io", "lever.co", "ashbyhq.com")):
        return link
    return ""


def _wwr_listing(job: dict[str, str]) -> bool:
    return bool(_WWR_HOST.search(_host(job.get("link", ""))))


def _read_wwr_page(url: str) -> str:
    request = Request(url, headers=_WWR_PAGE_HEADERS)
    try:
        with urlopen(request, timeout=FEED_TIMEOUT) as response:
            return response.read(POSTING_MAX_BYTES).decode("utf-8", "replace")
    except Exception:
        return _read(url, "text/html").decode("utf-8", "replace")


def _wwr_json_address(page: str) -> str:
    match = _WWR_JSON_ADDRESS.search(page or "")
    return match.group(1).strip() if match else ""


def _follow_wwr_page(job: dict[str, str]) -> dict[str, str]:
    """Read the WWR HTML for JSON-LD address and an official ATS URL."""
    link = (job.get("link") or "").strip()
    if not link or not _wwr_listing(job):
        return job
    try:
        page = _read_wwr_page(link)
    except Exception as error:
        log_error(f"We Work Remotely page fetch failed: {error}")
        return job
    enriched = dict(job)
    text = _plain(page)
    if text:
        enriched["page"] = text
    address = _wwr_json_address(page)
    if address:
        enriched["area"] = address
        if not enriched.get("requirements") or enriched.get("requirements") == enriched.get("location"):
            enriched["requirements"] = address
        elif "anywhere" in enriched.get("requirements", "").casefold():
            enriched["requirements"] = address
    ats = official_url({**enriched, "page": page, "description": f"{enriched.get('description', '')} {page}"})
    if ats:
        enriched["page"] = f"{enriched.get('page', '')} {ats}".strip()
        if ats not in enriched.get("description", ""):
            enriched["description"] = f"{enriched.get('description', '')} {ats}".strip()
    return enriched


def _greenhouse_api(url: str) -> str:
    match = _GREENHOUSE.search(url)
    job_id = match.group("id") if match else ""
    board = match.group("board") if match else ""
    if not job_id:
        jid = _GREENHOUSE_JID.search(url)
        job_id = jid.group("id") if jid else ""
    if not board or not job_id:
        return ""
    return f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{job_id}"


def _lever_api(url: str) -> str:
    match = _LEVER.search(url)
    if not match:
        return ""
    return f"https://api.lever.co/v0/postings/{match.group('company')}/{match.group('id')}"


def _ashby_parts(url: str) -> tuple[str, str]:
    match = _ASHBY.search(url)
    if not match:
        return "", ""
    return match.group("board"), match.group("id")


def _apply_official(job: dict[str, str], *, link: str, text: str, location: str = "") -> dict[str, str]:
    enriched = dict(job)
    if link:
        enriched["link"] = link
    if text:
        enriched["posting"] = text
        if len(text) > len(enriched.get("description", "")):
            enriched["description"] = text
    if location:
        enriched["location"] = location
        enriched["area"] = location
        enriched["requirements"] = location
    return enriched


def enrich_official(job: dict[str, str]) -> dict[str, str]:
    """Prefer the official Greenhouse, Lever, or Ashby posting when a listing points there."""
    if _wwr_listing(job) and not official_url(job):
        job = _follow_wwr_page(job)
    url = official_url(job)
    if not url:
        return job
    try:
        greenhouse = _greenhouse_api(url)
        if greenhouse:
            payload = _json(greenhouse)
            if isinstance(payload, dict):
                text = _plain(unescape(str(payload.get("content") or "")))
                location = ""
                place = payload.get("location")
                if isinstance(place, dict):
                    location = str(place.get("name") or "")
                link = str(payload.get("absolute_url") or url)
                return _apply_official(job, link=link, text=text, location=location)
        lever = _lever_api(url)
        if lever:
            payload = _json(lever)
            if isinstance(payload, dict):
                text = _plain(payload.get("descriptionPlain") or payload.get("description") or "")
                cats = payload.get("categories") if isinstance(payload.get("categories"), dict) else {}
                location = str(cats.get("location") or payload.get("country") or "")
                link = str(payload.get("applyUrl") or payload.get("hostedUrl") or url)
                return _apply_official(job, link=link, text=text, location=location)
        board, job_id = _ashby_parts(url)
        if board and job_id:
            payload = _json(f"https://api.ashbyhq.com/posting-api/job-board/{board}")
            rows = payload.get("jobs") if isinstance(payload, dict) else None
            if isinstance(rows, list):
                for row in rows:
                    if not isinstance(row, dict) or str(row.get("id") or "") != job_id:
                        continue
                    text = _plain(row.get("descriptionPlain") or row.get("descriptionHtml") or "")
                    location = str(row.get("location") or "")
                    link = str(row.get("applyUrl") or row.get("jobUrl") or url)
                    return _apply_official(job, link=link, text=text, location=location)
        page = _read(url, "text/html").decode("utf-8", "replace")
        text = _plain(page)
        if text:
            return _apply_official(job, link=url, text=text)
    except Exception as error:
        log_error(f"Official posting fetch failed: {error}")
    if url != job.get("link"):
        enriched = dict(job)
        enriched["link"] = url
        return enriched
    return job


EXTRA_SOURCES = (
    ("Get on Board", fetch_getonboard),
    ("Remotive", fetch_remotive),
    ("Himalayas", fetch_himalayas),
    ("We Work Remotely", fetch_wwr),
)
