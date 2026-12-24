from os import getenv

from dotenv import load_dotenv

load_dotenv()

from app.tracing import setup_tracing
from tools.google_account import seed_from_env

seed_from_env()
setup_tracing()

from agno.os import AgentOS
from agno.os.interfaces.slack import Slack

from agents.centi import centi
from app.google_oauth import attach_google_oauth
from app.nudge_loop import nudge_lifespan
from app.slack_replies import apply_dm_chat_replies

apply_dm_chat_replies()

agent_os = AgentOS(
    id="centi",
    name="Centi",
    description="Centi on Slack.",
    agents=[centi],
    interfaces=[Slack(agent=centi)],
    lifespan=nudge_lifespan,
)
app = agent_os.get_app()
attach_google_oauth(app)


@app.get("/health")
def health() -> dict[str, bool]:
    return {"ok": True}


if __name__ == "__main__":
    port = int(getenv("PORT", "7777"))
    agent_os.serve(app=app, host="0.0.0.0", port=port)
