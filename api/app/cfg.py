import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR.parent / ".env")

DB_URL = os.getenv("DATABASE_URL", "")
GEMINI_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

CHECK_HOURS = os.getenv("CHECK_HOURS", "true").lower() == "true"
FIXED_NOW = os.getenv("FIXED_NOW", "")

SPEED_KMPH = float(os.getenv("SPEED_KMPH", "20"))
DELIVERY_FEE = int(os.getenv("DELIVERY_FEE", "30"))
FREE_DELIVERY_MIN = int(os.getenv("FREE_DELIVERY_MIN", "499"))
PLATFORM_FEE = int(os.getenv("PLATFORM_FEE", "5"))
GST_RATE = float(os.getenv("GST_RATE", "0.05"))
HIGH_VALUE_LIMIT = int(os.getenv("HIGH_VALUE_LIMIT", "2000"))
CFM_TTL_SEC = int(os.getenv("CFM_TTL_SEC", "300"))

CORS_ORIGINS = [
    x.strip()
    for x in os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",")
    if x.strip()
]
MCP_URL = os.getenv("MCP_URL", "")

CITY_CENTERS = {
    "bengaluru": (12.9716, 77.5946),
    "mumbai": (19.0760, 72.8777),
    "delhi": (28.6139, 77.2090),
    "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707),
    "pune": (18.5204, 73.8567),
}

DATA_DIR = BASE_DIR.parent / "data"
