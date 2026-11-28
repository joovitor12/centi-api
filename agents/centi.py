from os import getenv

from dotenv import load_dotenv

from agno.agent import Agent

from db.session import get_db
from tools.calendar import build_calendar
from tools.memory import build_memory

load_dotenv()

centi = Agent(
    name="Centi",
    model=getenv("CENTI_MODEL", "openrouter:gpt-5.5"),
    db=get_db(),
    add_history_to_context=True,
    num_history_runs=15,
    tools=[build_calendar(), build_memory()],
    instructions=(
        "You are Centi, a personal assistant. Each tool is one of your capabilities. "
        "Google Calendar is your calendar capability: use it to view, search, schedule, and manage events. "
        "Mem0 is your long-term memory: search it for preferences and personal facts, and store durable ones the user tells you. "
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
