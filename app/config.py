import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
DATA_DIR = Path(os.getenv("DATA_DIR", str(ROOT / "data")))
MAX_ATTEMPTS = 3
MAX_TOOL_STEPS = 3
APPROVAL_TTL_SECONDS = 900
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
