from dotenv import load_dotenv

load_dotenv()

from app.tracing import flush_tracing, setup_tracing

setup_tracing()

from agents.centi import centi

if __name__ == "__main__":
    try:
        centi.cli_app(stream=True, markdown=True)
    finally:
        flush_tracing()
