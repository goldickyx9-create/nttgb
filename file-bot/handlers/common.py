"""Информация, список, поиск, скачивание."""
from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from core.config import LIST_PAGE
from core.db import count_files, find_files, get_file, page_files

router = Router()


@router.message(Command("start", "help"))
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "📁 Файловый бот\n\n"
        "• <b>/list</b> — показать файлы\n"
        "• <b>/get &lt;номер&gt;</b> — отправить файл по номеру\n"
        "• <b>/search &lt;слово&gt;</b> — найти по имени или описанию\n"
        "• <b>/count</b> — сколько файлов\n\n"
        "Загружать могут только владелец и те, кому он выдал право."
    )


@router.message(Command("count"))
async def cmd_count(message: Message) -> None:
    await message.answer(f"📦 Всего файлов: {count_files()}")


@router.message(Command("list"))
async def cmd_list(message: Message) -> None:
    rows = page_files(offset=0, limit=LIST_PAGE)
    if not rows:
        await message.answer("Пока файлов нет.")
        return
    lines = [f"<b>{r['id']}</b> — {r['file_name']}" for r in rows]
    lines.append(f"Показано {len(rows)} из {count_files()}. Откройте: /get &lt;номер&gt;")
    await message.answer("\n".join(lines))


@router.message(Command("search"))
async def cmd_search(message: Message) -> None:
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        await message.answer("Напишите слово для поиска: /search документ")
        return
    rows = find_files(parts[1].strip())
    if not rows:
        await message.answer("Ничего не найдено.")
        return
    lines = [f"<b>{r['id']}</b> — {r['file_name']}" for r in rows]
    await message.answer("\n".join(lines))


@router.message(Command("get"))
async def cmd_get(message: Message) -> None:
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip().isdigit():
        await message.answer("Укажите номер файла: /get 3")
        return
    row = get_file(int(parts[1].strip()))
    if not row:
        await message.answer("Файл не найден.")
        return
    cap = f"#{row['id']} {row['file_name']}\n{row['caption']}" if row["caption"] else f"#{row['id']} {row['file_name']}"
    await message.bot.send_document(
        chat_id=message.chat.id, document=row["file_id"], caption=cap
    )
