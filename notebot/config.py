import os
import sys

from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
if not BOT_TOKEN or BOT_TOKEN.startswith("put_the_token"):
    sys.exit("BOT_TOKEN is missing. Copy .env.example to .env and put the token from @BotFather into it.")

OWNER_IDS = {int(x) for x in os.getenv("OWNER_IDS", "5798930731").replace(" ", "").split(",") if x}

API_HOST = os.getenv("API_HOST", "0.0.0.0")
API_PORT = int(os.getenv("PORT") or os.getenv("API_PORT", "8080"))
DATA_DIR = os.getenv("DATA_DIR", "").strip()
_default_db = os.path.join(DATA_DIR, "notevisuals.db") if DATA_DIR else "notevisuals.db"
DB_PATH = os.getenv("DB_PATH", _default_db)

# Optional automatic GitHub DB sync (set GITHUB_TOKEN in hosting environment variables)
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
GITHUB_DB_REPO = os.getenv("GITHUB_DB_REPO", "goldickyx9-create/NoteVisuals").strip()
GITHUB_DB_FILE = os.getenv("GITHUB_DB_FILE", "backups/notevisuals.db").strip()

DOWNLOAD_URL = os.getenv("DOWNLOAD_URL", "").strip()
SUPPORT_URL = os.getenv("SUPPORT_URL", "").strip()
CHANNEL_URL = os.getenv("CHANNEL_URL", "").strip()
DISCORD_URL = os.getenv("DISCORD_URL", "").strip()

CODE_TTL_SECONDS = 1800      # a login code lives 30 minutes (one code per launch)
SESSION_TIMEOUT = 10         # a game session dies when the game has not pinged for 10 seconds
LAUNCHER_SESSION_TIMEOUT = 15  # a launcher session dies when the launcher has not pinged for 15 seconds
NICK_MIN, NICK_MAX = 3, 16
FOREVER = 9_999_999_999      # "beta_until" value that means forever
BETA_GRANT_DAYS = 90         # an admin grants Beta for 3 months
MAX_CONFIG_BYTES = 256 * 1024
