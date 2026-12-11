import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen


def headlines(topic: str, limit: int = 3) -> list[dict[str, str]]:
    """Recent Google News headlines for a subject. Titles and links only."""
    query = urlencode({"q": topic, "hl": "en-US", "gl": "US", "ceid": "US:en"})
    request = Request(
        f"https://news.google.com/rss/search?{query}",
        headers={"User-Agent": "Centi/1.0"},
    )
    with urlopen(request, timeout=15) as response:
        payload = response.read()
    root = ET.fromstring(payload)
    items: list[dict[str, str]] = []
    for item in root.findall("./channel/item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        source = ""
        if " - " in title:
            title, source = title.rsplit(" - ", 1)
        if not title:
            continue
        items.append({"title": title.strip(), "source": source.strip(), "link": link})
        if len(items) == limit:
            break
    return items


def headline_lines(items: list[dict[str, Any]]) -> str:
    lines = []
    for item in items:
        source = f" — {item['source']}" if item.get("source") else ""
        lines.append(f"• {item['title']}{source}")
        if item.get("link"):
            lines.append(str(item["link"]))
    return "\n".join(lines)
