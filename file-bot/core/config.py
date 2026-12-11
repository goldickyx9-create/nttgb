"""Настройки из окружения. Всё читается один раз при старте."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parent.parent

BOT_TOKEN: str = os.getenv("BOT_TOKEN", "").strip()
if not BOT_TOKEN or BOT_TOKEN.startswith("put_the_token"):
    sys.exit("BOT_TOKEN не задан: впиши ключ от BotFather в .env")

OWNER_IDS: set[int] = {
    int(x) for x in os.getenv("OWNER_IDS", "").replace(" ", "").split(",") if x
}
if not OWNER_IDS:
    sys.exit("OWNER_IDS пуст: укажи свой Telegram ID в .env")

UPLOAD_ALLOWED_IDS: set[int] = {
    int(x)
    for x in os.getenv("UPLOAD_ALLOWED_IDS", "").replace(" ", "").split(",")
    if x
}

FILES_DIR = Path(os.getenv("FILES_DIR", str(ROOT / "files"))).resolve()
FILES_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = Path(os.getenv("DB_PATH", str(ROOT / "filebot.db"))).resolve()

MAX_CAPTION = 900
LIST_PAGE = 10
