"""Small helpers shared by the handlers."""
from datetime import datetime, timezone

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from . import db
from .config import FOREVER


def tr(lang: str, ru: str, en: str) -> str:
    return ru if lang == "ru" else en


def btn(text: str, data: str | None = None, url: str | None = None) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, url=url) if url else InlineKeyboardButton(text=text, callback_data=data)


def kb(*rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows])


def fmt_date(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%d.%m.%Y")


def beta_text(row, lang: str) -> str:
    if not db.beta_active(row):
        return tr(lang, "нет", "no")
    if row["beta_until"] >= FOREVER - 1:
        return tr(lang, "навсегда", "forever")
    return tr(lang, f"активна до {fmt_date(row['beta_until'])}", f"active until {fmt_date(row['beta_until'])}")


def role_text(row) -> str:
    return {2: "owner", 1: "admin"}.get(row["role"], "user")
