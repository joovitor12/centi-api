from os import getenv
from pathlib import Path

from dotenv import load_dotenv

from agno.agent import Agent
from agno.db.sqlite import SqliteDb

from calendar_tools import CentiCalendarTools

load_dotenv()

root = Path(__file__).parent
google_dir = root / ".secrets" / "google"
google_dir.mkdir(parents=True, exist_ok=True)
data_dir = root / "data"
data_dir.mkdir(parents=True, exist_ok=True)


def google_credentials_path(directory: Path) -> str:
    configured = getenv("GOOGLE_CREDENTIALS_PATH")
    if configured:
        return configured
    preferred = directory / "credentials.json"
    if preferred.is_file():
        return str(preferred)
    downloaded = sorted(directory.glob("client_secret*.json"))
    if downloaded:
        return str(downloaded[0])
    return str(preferred)


calendar = CentiCalendarTools(
    credentials_path=google_credentials_path(google_dir),
    token_path=getenv("GOOGLE_TOKEN_PATH", str(google_dir / "token.json")),
    quick_add_event=True,
)

centi = Agent(
    name="Centi",
    model=getenv("CENTI_MODEL", "openrouter:gpt-5.5"),
    db=SqliteDb(db_file=str(data_dir / "centi.db")),
    add_history_to_context=True,
    num_history_runs=15,
    tools=[calendar],
    instructions=(
        "You are Centi, a personal assistant. Each tool is one of your capabilities. "
        "Google Calendar is your calendar capability: use it to view, search, schedule, and manage events. "
        "Keep details the user already gave in this conversation. "
        "Do not ask again for a title, date, time, duration, or reminder once it has been provided. "
        "When those details are enough, create the event instead of asking the user to repeat them. "
        "Confirm with the user before changing or deleting an existing event. "
        "Use ISO datetimes (YYYY-MM-DDTHH:MM:SS) and always pass a timezone. "
        "The default timezone is America/Sao_Paulo unless the user asks for another. "
        "For a repeating event, pass a recurrence RRULE. "
        "For a reminder, pass reminder_minutes, such as [30] for 30 minutes before; "
        "use reminder_method popup unless the user asks for email. "
        "Reply in English."
    ),
    add_datetime_to_context=True,
    markdown=True,
)

if __name__ == "__main__":
    centi.cli_app(stream=True, markdown=True)
