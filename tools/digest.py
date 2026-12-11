import json
import re
from os import getenv

from db.nudges import add_interest as save_interest
from db.nudges import get_setting
from db.nudges import list_interests as load_interests
from db.nudges import remove_interest as delete_interest
from db.nudges import set_setting

from agno.tools import Toolkit

MAX_INTERESTS = 8
_CLOCK = re.compile(r"^(\d{1,2}):(\d{2})$")

INSTRUCTIONS = (
    "The daily digest is a newsletter of subjects the user likes, plus a summary of new inbox mail. "
    "When the user names a subject for that newsletter, call add_interest once per subject. "
    "When they want a subject removed, call list_interests if needed and then remove_interest. "
    "When they set the time the digest should arrive, call set_digest_time. "
    "That time is separate from the morning briefing. "
    "Do not create a reminder, note, or calendar event for a newsletter subject or for the digest time. "
    "The digest is sent once a day at digest time. Promotions and social mail are left out of the summary."
)


def _clock(value: str) -> str:
    text = value.strip()
    if not _CLOCK.fullmatch(text):
        return ""
    hour, minute = (int(part) for part in text.split(":"))
    if hour > 23 or minute > 59:
        return ""
    return f"{hour:02d}:{minute:02d}"


def digest_at() -> str:
    stored = _clock(get_setting("digest_at") or "")
    if stored:
        return stored
    configured = _clock(getenv("CENTI_DIGEST_AT", "08:00"))
    return configured or "08:00"


class DigestTools(Toolkit):
    def __init__(self) -> None:
        super().__init__(name="digest", instructions=INSTRUCTIONS, add_instructions=True, tools=[])
        self.register(self.add_interest)
        self.register(self.list_interests)
        self.register(self.remove_interest)
        self.register(self.set_digest_time)

    def add_interest(self, topic: str) -> str:
        """Save a subject for the morning newsletter.

        Args:
            topic (str): The subject the user wants to read about, such as artificial intelligence.
        """
        body = " ".join(topic.split())
        if not body:
            return json.dumps({"error": "A newsletter subject needs a name."})
        if len(body) > 80:
            return json.dumps({"error": "Keep a subject under 80 characters."})
        current = load_interests()
        if body.casefold() not in {item.casefold() for item in current} and len(current) >= MAX_INTERESTS:
            return json.dumps({"error": f"The newsletter already has {MAX_INTERESTS} subjects. Remove one first."})
        saved = save_interest(body)
        return json.dumps({"topic": body, "saved": saved, "interests": load_interests()})

    def list_interests(self) -> str:
        """List the newsletter subjects and the daily digest time."""
        return json.dumps({"interests": load_interests(), "digest_at": digest_at(), "timezone": "America/Sao_Paulo"})

    def remove_interest(self, topic: str) -> str:
        """Remove a subject from the morning newsletter.

        Args:
            topic (str): The subject name, or enough of it to match one subject.
        """
        body = " ".join(topic.split())
        if not body:
            return json.dumps({"error": "Say which subject to remove."})
        if delete_interest(body):
            return json.dumps({"removed": body, "interests": load_interests()})
        return json.dumps({"error": f"No newsletter subject matches {body}.", "interests": load_interests()})

    def set_digest_time(self, time: str) -> str:
        """Change the daily newsletter and inbox summary time.

        Args:
            time (str): 24-hour clock time in America/Sao_Paulo, such as 07:30.
        """
        normalized = _clock(time)
        if not normalized:
            return json.dumps({"error": "Use 24-hour HH:MM, such as 07:30."})
        set_setting("digest_at", normalized)
        return json.dumps({"digest_at": normalized, "timezone": "America/Sao_Paulo"})
