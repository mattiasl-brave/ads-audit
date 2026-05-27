import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# ── Middleware ────────────────────────────────────────────────────────────────
MIDDLEWARE_BASE_URL = os.getenv("MIDDLEWARE_BASE_URL", "").rstrip("/")
MIDDLEWARE_API_KEY = os.getenv("MIDDLEWARE_API_KEY", "")

# ── LinkedIn ──────────────────────────────────────────────────────────────────
LINKEDIN_CLIENT_ID = os.getenv("LINKEDIN_CLIENT_ID", "")
LINKEDIN_CLIENT_SECRET = os.getenv("LINKEDIN_CLIENT_SECRET", "")
LINKEDIN_REFRESH_TOKEN = os.getenv("LINKEDIN_REFRESH_TOKEN", "")
LINKEDIN_ACCESS_TOKEN = os.getenv("LINKEDIN_ACCESS_TOKEN", "")

# ── GA4 ───────────────────────────────────────────────────────────────────────
GOOGLE_APPLICATION_CREDENTIALS = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "")

# ── Anthropic ─────────────────────────────────────────────────────────────────
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
CLAUDE_MODEL = "claude-opus-4-7"

# ── Slack ─────────────────────────────────────────────────────────────────────
SLACK_BOT_TOKEN = os.getenv("SLACK_BOT_TOKEN", "")
SLACK_CHANNEL_ID = "C0ATR6KHT7B"

# ── Paths ─────────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent
CLIENTS_FILE = BASE_DIR / "clients.json"
REPORTS_DIR = BASE_DIR / "reports"
BASELINE_CACHE_DIR = BASE_DIR / ".baseline_cache"
TOKEN_CACHE_DIR = BASE_DIR / ".token_cache"

# ── Baseline ──────────────────────────────────────────────────────────────────
BASELINE_DAYS = 90
BASELINE_CACHE_TTL_HOURS = 6

# ── Severity thresholds ───────────────────────────────────────────────────────
SIGMA_CRITICAL = 2.5
SIGMA_WATCH = 1.5
MIN_BASELINE_DAYS_FOR_SIGMA = 14  # fall back to hard overrides only below this

# ── Weekly comparison windows ─────────────────────────────────────────────────
WEEKLY_CURRENT_DAYS = 7
WEEKLY_PRIOR_DAYS = 7
WEEKLY_PRIOR_OFFSET = 7  # days 8–14 ago
YEARLY_OFFSET_DAYS = 365  # same window last year (using 365 not 371 to hit same weekday ±)
