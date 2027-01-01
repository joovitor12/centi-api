"""A Newsletter: one PDF about one Theme for one day, written from that day's headlines and the article text that could be read."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from html import unescape
from pathlib import Path
from typing import Optional
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from fpdf import FPDF

from app.clock import day_label, heading_date
from app.delivery import Attachment, Message
from app.headlines import headlines
from app.llm import complete
from app.tracing import observation

from agno.utils.log import log_error

FONTS = Path(__file__).resolve().parents[1] / "assets" / "fonts"
MAX_HEADLINES = 8
ARTICLE_TIMEOUT = 8
ARTICLE_MAX_BYTES = 1_500_000
# shortcut: 4000 chars per article so eight stories fit one model call; raise if summaries stay thin.
ARTICLE_MAX_CHARS = 4000
MIN_ARTICLE_CHARS = 280
_PAGE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
_GOOGLE_HEADERS = {**_PAGE_HEADERS, "Cookie": "CONSENT=YES+cb; SOCS=CAI"}
_TAGS = re.compile(r"(?is)<(script|style).*?>.*?</\1>|<[^>]+>")
_PARAGRAPH = re.compile(r"(?is)<p\b[^>]*>(.*?)</p>")
_ARTICLE = re.compile(r"(?is)<article\b[^>]*>(.*?)</article>")
_N_A_ID = re.compile(r'data-n-a-id="([^"]+)"')
_N_A_TS = re.compile(r'data-n-a-ts="([^"]+)"')
_N_A_SG = re.compile(r'data-n-a-sg="([^"]+)"')
_PAYWALL = re.compile(
    r"\b(subscribe to (?:continue|read)|sign in to (?:continue|read)|"
    r"this (?:article|story) is for subscribers|already a subscriber)\b",
    re.I,
)


@dataclass(frozen=True)
class Story:
    title: str
    source: str
    link: str
    summary: str


@dataclass(frozen=True)
class Newsletter:
    theme: str
    day: date
    overview: str
    stories: list[Story]


def _plain_text(value: str) -> str:
    text = unescape(value or "")
    text = _TAGS.sub(" ", text)
    return " ".join(text.split())


def _google_host(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host == "google.com" or host.endswith(".google.com")


def _read_html(url: str, headers: dict[str, str]) -> tuple[str, str]:
    request = Request(url, headers=headers)
    with urlopen(request, timeout=ARTICLE_TIMEOUT) as response:
        raw = response.read(ARTICLE_MAX_BYTES)
        charset = response.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, "replace"), response.geturl()


def _publisher_url(page: str) -> str:
    """Resolve a Google News interstitial to the publisher URL. Empty when Google does not answer."""
    article_id, timestamp, signature = _N_A_ID.search(page), _N_A_TS.search(page), _N_A_SG.search(page)
    if not (article_id and timestamp and signature):
        return ""
    inner = json.dumps(
        [
            "garturlreq",
            [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None, None, None, None, 0, 1], "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0],
            article_id.group(1),
            int(timestamp.group(1)),
            signature.group(1),
        ]
    )
    request = Request(
        "https://news.google.com/_/DotsSplashUi/data/batchexecute?rpcids=Fbv4je",
        data=urlencode({"f.req": json.dumps([[["Fbv4je", inner, None, "generic"]]])}).encode(),
        headers={**_GOOGLE_HEADERS, "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"},
    )
    # shortcut: batchexecute is undocumented; if Google changes it, the story stays headline-only.
    with urlopen(request, timeout=ARTICLE_TIMEOUT) as response:
        raw = response.read().decode("utf-8", "replace")
    start = raw.find("[")
    if start == -1:
        return ""
    for row in json.loads(raw[start:]):
        if isinstance(row, list) and len(row) > 2 and row[0] == "wrb.fr" and row[1] == "Fbv4je" and row[2]:
            decoded = json.loads(row[2])
            if isinstance(decoded, list) and len(decoded) > 1 and str(decoded[1]).startswith("http"):
                return str(decoded[1])
    return ""


def _readable_text(html: str) -> str:
    articles = _ARTICLE.findall(html)
    source = max(articles, key=len) if articles else html
    paragraphs = [_plain_text(part) for part in _PARAGRAPH.findall(source)]
    text = " ".join(part for part in paragraphs if len(part) >= 40)
    if len(text) < MIN_ARTICLE_CHARS:
        text = _plain_text(source)
    if len(text) < MIN_ARTICLE_CHARS:
        return ""
    if _PAYWALL.search(text) and len(text) < 800:
        return ""
    return text[:ARTICLE_MAX_CHARS]


def _article_text(url: str) -> str:
    """Readable article text, or empty when the page cannot be read."""
    if not url:
        return ""
    try:
        headers = _GOOGLE_HEADERS if _google_host(url) else _PAGE_HEADERS
        html, final = _read_html(url, headers)
        if _google_host(final):
            publisher = _publisher_url(html)
            if not publisher:
                return ""
            html, final = _read_html(publisher, _PAGE_HEADERS)
            if _google_host(final):
                return ""
        return _readable_text(html)
    except Exception:
        return ""


def _with_articles(items: list[dict[str, str]]) -> list[dict[str, str]]:
    def fill(item: dict[str, str]) -> dict[str, str]:
        if "article" in item:
            return item
        row = dict(item)
        row["article"] = _article_text(row.get("link", ""))
        return row

    if not items:
        return []
    with ThreadPoolExecutor(max_workers=min(4, len(items))) as pool:
        return list(pool.map(fill, items))


def _prompt(theme: str, items: list[dict[str, str]]) -> str:
    packed = []
    for number, item in enumerate(items, start=1):
        source = f" ({item['source']})" if item.get("source") else ""
        article = (item.get("article") or "").strip()
        body = article if article else "Article text could not be read. Use only the headline."
        packed.append(f"{number}. {item['title']}{source}\n{body}")
    return (
        f'Write a daily newsletter in English about the theme "{theme}", using the headlines and any article text below. '
        "Do not invent facts, numbers, or names that are not in that source text. "
        "When article text is missing, summarize only from the headline. "
        'Reply with JSON only, shaped as {"overview": "...", "summaries": ["...", ...]}: '
        "overview is a useful paragraph on what the stories say together, "
        "and summaries has exactly one short paragraph per headline, in the same order: "
        "what happened, and the concrete point of the piece.\n\n"
        + "\n\n".join(packed)
    )


def _parse(raw: str, count: int) -> tuple[str, list[str]]:
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in the reply")
    payload = json.loads(raw[start : end + 1])
    overview = str(payload.get("overview") or "").strip()
    summaries = [str(item).strip() for item in payload.get("summaries") or []][:count]
    return overview, summaries + [""] * (count - len(summaries))


def write_newsletter(theme: str, day: date, items: list[dict[str, str]]) -> Newsletter:
    """Without a usable model reply the Newsletter still lists the headlines."""
    items = _with_articles(items)
    try:
        overview, summaries = _parse(complete(_prompt(theme, items), max_tokens=2500), len(items))
    except Exception as error:
        log_error(f"Newsletter writing failed for {theme}: {error}")
        overview, summaries = "", [""] * len(items)
    stories = [
        Story(title=item["title"], source=item.get("source", ""), link=item.get("link", ""), summary=summary)
        for item, summary in zip(items, summaries)
    ]
    return Newsletter(theme=theme, day=day, overview=overview, stories=stories)


def render_pdf(newsletter: Newsletter) -> bytes:
    pdf = FPDF(format="A4")
    pdf.set_margins(20, 20, 20)
    pdf.set_auto_page_break(True, margin=20)
    pdf.add_font("DejaVu", "", FONTS / "DejaVuSans.ttf")
    pdf.add_font("DejaVu", "B", FONTS / "DejaVuSans-Bold.ttf")
    pdf.set_title(f"{newsletter.theme} · {day_label(newsletter.day)}")
    pdf.add_page()

    pdf.set_font("DejaVu", "B", 22)
    pdf.multi_cell(0, 10, newsletter.theme, align="L", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("DejaVu", "", 10)
    pdf.set_text_color(110, 110, 110)
    pdf.cell(0, 6, f"{heading_date(newsletter.day)} {newsletter.day.year} · Centi", align="L", new_x="LMARGIN", new_y="NEXT")
    pdf.set_draw_color(200, 200, 200)
    pdf.line(pdf.l_margin, pdf.get_y() + 3, pdf.w - pdf.r_margin, pdf.get_y() + 3)
    pdf.ln(8)

    pdf.set_text_color(30, 30, 30)
    if newsletter.overview:
        pdf.set_font("DejaVu", "", 12)
        pdf.multi_cell(0, 6.5, newsletter.overview, align="L", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(6)

    for story in newsletter.stories:
        pdf.set_font("DejaVu", "B", 12)
        if story.link:
            pdf.set_text_color(20, 60, 140)
        else:
            pdf.set_text_color(30, 30, 30)
        pdf.multi_cell(0, 6.5, story.title, link=story.link or None, align="L", new_x="LMARGIN", new_y="NEXT")
        if story.source:
            pdf.set_font("DejaVu", "", 9)
            pdf.set_text_color(110, 110, 110)
            pdf.multi_cell(0, 5, story.source, align="L", new_x="LMARGIN", new_y="NEXT")
        if story.summary:
            pdf.set_font("DejaVu", "", 11)
            pdf.set_text_color(30, 30, 30)
            pdf.multi_cell(0, 6, story.summary, align="L", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(5)

    pdf.set_font("DejaVu", "", 8)
    pdf.set_text_color(140, 140, 140)
    pdf.multi_cell(
        0,
        5,
        "Written by Centi from Google News headlines and the article text that could be read.",
        align="L",
        new_x="LMARGIN",
        new_y="NEXT",
    )
    return bytes(pdf.output())


def _file_name(theme: str, day: date) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", theme.casefold()).strip("-") or "theme"
    return f"{slug}-{day.isoformat()}.pdf"


def compose_newsletter(theme: str, day: date) -> Optional[Message]:
    """None when the Theme has no headlines today: an empty Newsletter is not sent."""
    with observation(
        "write-newsletter",
        as_type="chain",
        input={"theme": theme, "day": day.isoformat()},
        metadata={"nudge": "newsletter", "theme": theme},
        tags=["nudge"],
    ) as trace:
        with observation("fetch-headlines", as_type="retriever", input={"theme": theme, "limit": MAX_HEADLINES}) as step:
            items = headlines(theme, limit=MAX_HEADLINES)
            step.update(output=items)
        if not items:
            trace.update(output={"skipped": "no headlines today"})
            return None
        with observation("fetch-articles", as_type="retriever", input={"count": len(items)}) as step:
            items = _with_articles(items)
            step.update(output=[{"title": item["title"], "read": bool(item.get("article"))} for item in items])
        newsletter = write_newsletter(theme, day, items)
        trace.update(
            output={
                "overview": newsletter.overview,
                "stories": [{"title": story.title, "summary": story.summary} for story in newsletter.stories],
            }
        )
    caption = f"{theme} · {day_label(day)}"
    data = render_pdf(newsletter)
    return Message(text=caption, attachment=Attachment(name=_file_name(theme, day), title=caption, data=data))
