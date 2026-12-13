"""A Newsletter: one PDF about one Theme for one day, written only from that day's headlines."""

import json
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Optional

from fpdf import FPDF

from app.clock import day_label, heading_date
from app.delivery import Attachment, Message
from app.headlines import headlines
from app.llm import complete
from app.tracing import observation

from agno.utils.log import log_error

FONTS = Path(__file__).resolve().parents[1] / "assets" / "fonts"
MAX_HEADLINES = 8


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


def _prompt(theme: str, items: list[dict[str, str]]) -> str:
    packed = "\n".join(
        f"{number}. {item['title']}" + (f" ({item['source']})" if item.get("source") else "")
        for number, item in enumerate(items, start=1)
    )
    return (
        f'Write a short daily newsletter in English about the theme "{theme}", using only these headlines. '
        "Do not invent facts, numbers, or names that are not in them. "
        'Reply with JSON only, shaped as {"overview": "...", "summaries": ["...", ...]}: '
        "overview is three or four sentences on what the headlines say together, "
        "and summaries has exactly one plain sentence per headline, in the same order.\n\n"
        f"{packed}"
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
    try:
        overview, summaries = _parse(complete(_prompt(theme, items), max_tokens=1500), len(items))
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
    pdf.multi_cell(0, 5, "Written by Centi from Google News headlines only.", align="L", new_x="LMARGIN", new_y="NEXT")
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
