import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def flag(name: str) -> bool:
    value = os.getenv(name, "true").lower()
    if value not in ("true", "false"):
        raise ValueError(f"{name} must be true or false")
    return value == "true"


DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./leads.db")
MOCK_SALESFORCE = flag("MOCK_SALESFORCE")
MOCK_GEMINI = flag("MOCK_GEMINI")
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "")
MOCK_FILE = ROOT / "mock_data/sample_leads.json"
