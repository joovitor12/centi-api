from dotenv import load_dotenv

load_dotenv()

from agents.centi import centi

if __name__ == "__main__":
    centi.cli_app(stream=True, markdown=True)
