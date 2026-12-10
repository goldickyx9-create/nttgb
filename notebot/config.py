import os
import sys

from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
if not BOT_TOKEN or BOT_TOKEN.startswith("put_the_token"):
    sys.exit("BOT_TOKEN is missing. Copy .env.example to .env and put the token from @BotFather into it.")

OWNER_IDS = {int(x) for x in os.getenv("OWNER_IDS", "5798930731").replace(" ", "").split(",") if x}

API_HOST = os.getenv("API_HOST", "127.0.0.1")
API_PORT = int(os.getenv("API_PORT", "8080"))
DB_PATH = os.getenv("DB_PATH", "notevisuals.db")

DOWNLOAD_URL = os.getenv("DOWNLOAD_URL", "").strip()
SUPPORT_URL = os.getenv("SUPPORT_URL", "").strip()
CHANNEL_URL = os.getenv("CHANNEL_URL", "").strip()
DISCORD_URL = os.getenv("DISCORD_URL", "").strip()

CODE_TTL_SECONDS = 1800      # a login code lives 30 minutes (one code per game launch)
SESSION_TIMEOUT = 90         # a session dies when the game has not pinged for this many seconds
NICK_MIN, NICK_MAX = 3, 16
FOREVER = 9_999_999_999      # "beta_until" value that means forever
BETA_GRANT_DAYS = 90         # an admin grants Beta for 3 months
MAX_CONFIG_BYTES = 256 * 1024
