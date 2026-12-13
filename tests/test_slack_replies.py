import asyncio
from types import SimpleNamespace

from app.slack_replies import markdown_chunks, reply


def test_short_replies_are_one_chunk():
    assert markdown_chunks("## Inbox\n\n- **Juliana** booked a meeting") == ["## Inbox\n\n- **Juliana** booked a meeting"]
    assert markdown_chunks("   ") == []


def test_long_replies_split_between_paragraphs():
    paragraphs = [f"Paragraph {index} " + "x" * 40 for index in range(10)]
    chunks = markdown_chunks("\n\n".join(paragraphs), limit=120)

    assert all(len(chunk) <= 120 for chunk in chunks)
    assert "\n\n".join(chunks) == "\n\n".join(paragraphs)
    assert all(chunk.startswith("Paragraph") for chunk in chunks)


def test_a_line_longer_than_the_limit_is_still_split():
    chunks = markdown_chunks("y" * 250, limit=100)

    assert [len(chunk) for chunk in chunks] == [100, 100, 50]


class FakeClient:
    def __init__(self):
        self.posts = []

    async def chat_postMessage(self, **kwargs):
        self.posts.append(kwargs)


def test_reply_posts_markdown_blocks_with_a_text_fallback():
    client = FakeClient()
    ctx = SimpleNamespace(unfurl_links=False, unfurl_media=True)
    event = SimpleNamespace(channel="D123", thread_ts=None)

    asyncio.run(reply(client, ctx, event, "## Today\n\n**Bold** and [a link](https://example.com)"))

    assert client.posts == [
        {
            "channel": "D123",
            "thread_ts": None,
            "text": "## Today\n\n**Bold** and [a link](https://example.com)",
            "blocks": [{"type": "markdown", "text": "## Today\n\n**Bold** and [a link](https://example.com)"}],
            "unfurl_links": False,
            "unfurl_media": True,
        }
    ]
