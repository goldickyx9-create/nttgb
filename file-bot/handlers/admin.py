"""Админ-команды: выдача/отзыв прав, удаление."""
from __future__ import annotations

from aiogram import Router
from aiogram.filters import BaseFilter, Command
from aiogram.types import Message

from core.config import OWNER_IDS
from core.db import (add_uploader, delete_file_row, get_file, list_uploaders, remove_uploader)

router = Router()


class OwnerFilter(BaseFilter):
    async def __call__(self, message: Message) -> bool:
        return message.from_user is not None and message.from_user.id in OWNER_IDS


def _target_id(message: Message) -> int | None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        return None
    arg = parts[1].strip().split()[0]
    if arg.startswith("@"):
        return None
    try:
        return int(arg)
    except ValueError:
        return None


@router.message(Command("allow"), OwnerFilter())
async def cmd_allow(message: Message) -> None:
    uid = _target_id(message)
    if uid is None:
        await message.answer("Укажите числовой ID: /allow 123456789\nID можно узнать командой /whoami")
        return
    add_uploader(uid, message.from_user.id)
    await message.answer(f"✅ Пользователь <code>{uid}</code> может загружать файлы.")


@router.message(Command("deny"), OwnerFilter())
async def cmd_deny(message: Message) -> None:
    uid = _target_id(message)
    if uid is None:
        await message.answer("Укажите числовой ID: /deny 123456789")
        return
    if uid in OWNER_IDS:
        await message.answer("Владелец не может быть лишён загрузки.")
        return
    ok = remove_uploader(uid)
    await message.answer(f"Право загрузки снято с <code>{uid}</code>." if ok else "Такого пользователя нет.")


@router.message(Command("uploaders"), OwnerFilter())
async def cmd_uploaders(message: Message) -> None:
    extra = list_uploaders()
    owners = ", ".join(f"<code>{o}</code>" for o in sorted(OWNER_IDS))
    lines = [f"👑 Владельцы: {owners}"]
    if extra:
        lines.append("✍️ Право загрузки: " + ", ".join(f"<code>{u}</code>" for u in extra))
    else:
        lines.append("✍️ Другим право загрузки не выдано.")
    await message.answer("\n".join(lines))


@router.message(Command("whoami"))
async def cmd_whoami(message: Message) -> None:
    u = message.from_user
    if u is None:
        return
    await message.answer(f"Ваш ID: <code>{u.id}</code>")


@router.message(Command("del"), OwnerFilter())
async def cmd_del(message: Message) -> None:
    uid = _target_id(message)
    if uid is None:
        await message.answer("Укажите номер файла: /del 3")
        return
    row = get_file(uid)
    if not row:
        await message.answer("Файл не найден.")
        return
    delete_file_row(uid)
    await message.answer(f"🗑 Файл «{row['file_name']}» (#{uid}) удалён.")
