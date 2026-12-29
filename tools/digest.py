import json

from app.clock import ZONE, daily_time, parse_clock
from db.nudges import NoMatch, ThemeLimitReached, get_setting, set_setting
from db.nudges import add_theme as save_theme
from db.nudges import list_themes as load_themes
from db.nudges import remove_theme as delete_theme

from agno.tools import Toolkit

INSTRUCTIONS = (
    "Every day at digest time Centi sends one newsletter PDF per theme the user follows, "
    "plus a short summary of new inbox mail as a chat message, "
    "plus a job digest of remote AI Engineer and Forward Deployed Engineer listings when Adzuna is configured. "
    "When the user names a theme they want a newsletter about, call add_theme once per theme. "
    "When they want a theme removed, call list_themes if needed and then remove_theme. "
    "When they set the time the newsletters, inbox summary, and job digest should arrive, call set_digest_time. "
    "That time is separate from the morning briefing. "
    "Do not create a reminder, note, or calendar event for a theme or for the digest time. "
    "A theme with no news that day gets no newsletter. Promotions and social mail are left out of the inbox summary."
)


def digest_at() -> str:
    return daily_time(get_setting("digest_at"), "CENTI_DIGEST_AT")


class DigestTools(Toolkit):
    def __init__(self) -> None:
        super().__init__(name="digest", instructions=INSTRUCTIONS, add_instructions=True, tools=[])
        self.register(self.add_theme)
        self.register(self.list_themes)
        self.register(self.remove_theme)
        self.register(self.set_digest_time)

    def add_theme(self, theme: str) -> str:
        """Follow a theme: Centi sends a newsletter PDF about it every day at digest time.

        Args:
            theme (str): The theme the user wants to read about, such as artificial intelligence.
        """
        body = " ".join(theme.split())
        if not body:
            return json.dumps({"error": "A theme needs a name."})
        if len(body) > 80:
            return json.dumps({"error": "Keep a theme under 80 characters."})
        try:
            saved = save_theme(body)
        except ThemeLimitReached as error:
            return json.dumps({"error": str(error), "themes": load_themes()})
        return json.dumps({"theme": body, "saved": saved, "themes": load_themes()})

    def list_themes(self) -> str:
        """List the themes the user follows and the daily digest time."""
        return json.dumps({"themes": load_themes(), "digest_at": digest_at(), "timezone": ZONE.key})

    def remove_theme(self, theme: str) -> str:
        """Stop the daily newsletter for a theme.

        Args:
            theme (str): The theme name, or enough of it to match one theme.
        """
        body = " ".join(theme.split())
        if not body:
            return json.dumps({"error": "Say which theme to remove."})
        try:
            removed = delete_theme(body)
        except NoMatch:
            return json.dumps({"error": f"No single theme matches {body}.", "themes": load_themes()})
        return json.dumps({"removed": removed, "themes": load_themes()})

    def set_digest_time(self, time: str) -> str:
        """Change the daily time for the newsletters, the inbox summary, and the job digest.

        Args:
            time (str): 24-hour clock time in America/Sao_Paulo, such as 07:30.
        """
        normalized = parse_clock(time)
        if not normalized:
            return json.dumps({"error": "Use 24-hour HH:MM, such as 07:30."})
        set_setting("digest_at", normalized)
        return json.dumps({"digest_at": normalized, "timezone": ZONE.key})
