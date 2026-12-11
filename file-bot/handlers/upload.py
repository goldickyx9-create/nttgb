"""Загрузка. Только владелец и выданные пользователи."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import BaseFilter
from aiogram.types import Document, Message

from core.config import FILES_DIR, MAX_CAPTION, OWNER_IDS
from core.db import add_file, is_uploader

router = Router()


class CanUploadFilter(BaseFilter):
    async def __call__(self, message: Message) -> bool:
        user = message.from_user
        if user is None:
            return False
        return user.id in OWNER_IDS or is_uploader(user.id)


def _caption_text(message: Message) -> str | None:
    text = (message.caption or "").strip()
    if not text:
        return None
    return text[:MAX_CAPTION]


@router.message(F.document, CanUploadFilter())
async def on_document(message: Message) -> None:
    doc: Document = message.document
    user = message.from_user
    assert user is not None

    filename = doc.file_name or f"file_{doc.file_unique_id}"
    safe_name = filename.replace("/", "_").replace("\\", "_")

    local_path = FILES_DIR / f"{doc.file_unique_id}_{safe_name}"
    try:
        await message.bot.download(doc, destination=local_path)
    except Exception:
        local_path = None

    caption = _caption_text(message)
    file_id = message.document.file_id
    pk = add_file(
        file_id=file_id,
        message_id=message.message_id,
        chat_id=message.chat.id,
        file_name=safe_name,
        file_size=doc.file_size or 0,
        caption=caption,
        uploaded_by=user.id,
    )

    size_kb = (doc.file_size or 0) / 1024
    await message.reply(
        f"✅ Файл добавлен под номером <b>{pk}</b>\n"
        f"📄 {safe_name} ({size_kb:.0f} КБ)\n"
        + (f"💬 {caption}\n" if caption else "")
        + ("" if local_path else "\n⚠️ Локальная копия не сохранена (>20 МБ).")
    )


@router.message(F.document)
async def on_document_denied(message: Message) -> None:
    await message.reply("🚫 Нет права загрузки. Скачивать: /list")


@router.message(F.photo | F.video | F.audio | F.voice | F.animation)
async def on_other_media(message: Message) -> None:
    await message.reply("Загружать можно только файлы (документы), не фото и видео.")
