import asyncio
import datetime
import os
import re
import shutil
import sqlite3
import tempfile
import time
from collections import defaultdict, deque

from aiogram import BaseMiddleware, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, FSInputFile, Message

from . import api, config, db, releases
from .texts import t
from .ui import beta_text, btn, fmt_date, kb, role_text

router = Router()
NICK_RE = re.compile(r"^[A-Za-z0-9_]+$")


class Reg(StatesGroup):
    nick = State()
    confirm = State()


class Redeem(StatesGroup):
    key = State()


class BanMiddleware(BaseMiddleware):
    """A banned account can not use the bot at all."""

    async def __call__(self, handler, event, data):
        u = data.get("event_from_user")
        row = await db.get_user(u.id) if u else None
        if db.is_banned(row):
            text = t(row["lang"], "banned", until=fmt_date(row["banned_until"]))
            if isinstance(event, CallbackQuery):
                await event.answer(text, show_alert=True)
            elif isinstance(event, Message):
                await event.answer(text)
            return None
        return await handler(event, data)


def main_menu(lang: str, row, active_session: bool = False, active_launcher: bool = False) -> object:
    def link(key, url, cb):
        return btn(t(lang, key), url=url) if url else btn(t(lang, key), cb)

    rows = [
        [link("btn_download", config.DOWNLOAD_URL, "dl")],
        [link("btn_support", config.SUPPORT_URL, "soon")],
        [btn(t(lang, "btn_account"), "acc"), btn(t(lang, "btn_friends"), "fr")],
        [btn(t(lang, "btn_buy_beta"), "beta"), btn(t(lang, "btn_redeem_key"), "redeem_key")],
        [btn(t(lang, "btn_lang"), "toggle_lang")],
        [link("btn_channel", config.CHANNEL_URL, "soon"), link("btn_discord", config.DISCORD_URL, "soon")],
    ]
    if active_session:
        rows.append([btn(t(lang, "btn_end_session"), "end_session")])
    if active_launcher:
        rows.append([btn(t(lang, "btn_end_launcher_session"), "end_launcher_session")])
    if row and row["role"] >= db.ROLE_ADMIN:
        rows.append([btn(t(lang, "btn_admin"), "admin")])
    return kb(*rows)


def menu_text(row, active_session: bool, active_launcher: bool = False) -> str:
    lang = row["lang"]
    game_st = t(lang, "session_active" if active_session else "session_inactive")
    launcher_st = t(lang, "launcher_session_active" if active_launcher else "launcher_session_inactive")
    return t(lang, "welcome", nick=row["nick"]) + "\n\n" + game_st + "\n" + launcher_st


_attempts: dict[int, deque] = defaultdict(deque)


def too_many_attempts(user_id: int) -> bool:
    """5 /login tries per minute and user."""
    now = time.time()
    q = _attempts[user_id]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= 5:
        return True
    q.append(now)
    return False


async def show_menu(target, row) -> None:
    active = await db.has_active_session(row["telegram_id"])
    launcher_active = await db.has_active_launcher_session(row["telegram_id"])
    await target.answer(menu_text(row, active, launcher_active),
                        reply_markup=main_menu(row["lang"], row, active, launcher_active))


# ---------------------------------------------------------------- start + registration

@router.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    user = await db.get_user(message.from_user.id)
    if user:
        await show_menu(message, user)
        return
    await message.answer(t("en", "pick_lang"), reply_markup=kb(
        [btn("Русский", "lang:ru"), btn("English", "lang:en")]))


@router.callback_query(F.data.startswith("lang:"))
async def pick_lang(call: CallbackQuery, state: FSMContext):
    if await db.get_user(call.from_user.id):
        await call.answer()
        return
    lang = call.data.split(":")[1]
    await state.set_state(Reg.nick)
    await state.update_data(lang=lang)
    await call.message.edit_text(t(lang, "ask_nick"))
    await call.answer()


@router.message(Reg.nick, F.text)
async def got_nick(message: Message, state: FSMContext):
    lang = (await state.get_data()).get("lang", "en")
    nick = message.text.strip()
    if not (config.NICK_MIN <= len(nick) <= config.NICK_MAX and NICK_RE.match(nick)):
        await message.answer(t(lang, "nick_bad"))
        return
    if await db.nick_taken(nick):
        await message.answer(t(lang, "nick_taken"))
        return
    await state.update_data(nick=nick)
    await state.set_state(Reg.confirm)
    await message.answer(t(lang, "confirm_nick", nick=nick), reply_markup=kb(
        [btn(t(lang, "yes"), "nick:yes"), btn(t(lang, "change"), "nick:no")]))


@router.callback_query(Reg.confirm, F.data == "nick:no")
async def nick_change(call: CallbackQuery, state: FSMContext):
    lang = (await state.get_data()).get("lang", "en")
    await state.set_state(Reg.nick)
    await call.message.edit_text(t(lang, "ask_nick"))
    await call.answer()


@router.callback_query(Reg.confirm, F.data == "nick:yes")
async def nick_confirm(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    lang, nick = data.get("lang", "en"), data.get("nick")
    if not nick:
        await call.answer()
        return
    if not await db.create_user(call.from_user.id, nick, lang):
        await state.set_state(Reg.nick)
        await call.message.edit_text(t(lang, "taken_meanwhile"))
        await call.answer()
        return
    await state.clear()
    await call.message.edit_text(t(lang, "created", nick=nick))
    await show_menu(call.message, await db.get_user(call.from_user.id))
    await call.answer()


# ---------------------------------------------------------------- menu buttons

@router.callback_query(F.data == "soon")
async def soon(call: CallbackQuery):
    user = await db.get_user(call.from_user.id)
    await call.answer(t(user["lang"] if user else "en", "soon"), show_alert=True)


@router.callback_query(F.data == "dl")
async def download(call: CallbackQuery):
    user = await db.get_user(call.from_user.id)
    lang = user["lang"] if user else "en"
    meta = releases.load()
    if not meta:
        await call.answer(t(lang, "soon"), show_alert=True)
        return
    caption = f"NoteVisuals {meta['version']}"
    if meta.get("file_id"):
        await call.message.answer_document(meta["file_id"], caption=caption)
    else:
        msg = await call.message.answer_document(FSInputFile(releases.path_of(meta), filename=meta["file"]), caption=caption)
        releases.save(meta["file"], meta["version"], msg.document.file_id)   # next time Telegram sends it from its cache
    await call.answer()


@router.callback_query(F.data == "menu")
async def menu(call: CallbackQuery, state: FSMContext):
    await state.clear()
    user = await db.get_user(call.from_user.id)
    if user:
        active = await db.has_active_session(user["telegram_id"])
        launcher_active = await db.has_active_launcher_session(user["telegram_id"])
        await call.message.edit_text(menu_text(user, active, launcher_active),
                                     reply_markup=main_menu(user["lang"], user, active, launcher_active))
    await call.answer()


@router.callback_query(F.data == "toggle_lang")
async def toggle_lang_cb(call: CallbackQuery):
    user = await db.get_user(call.from_user.id)
    if not user:
        await call.answer()
        return
    new_lang = "en" if user["lang"] == "ru" else "ru"
    await db.set_lang(user["telegram_id"], new_lang)
    user = await db.get_user(call.from_user.id)
    active = await db.has_active_session(user["telegram_id"])
    launcher_active = await db.has_active_launcher_session(user["telegram_id"])
    await call.message.edit_text(menu_text(user, active, launcher_active),
                                 reply_markup=main_menu(user["lang"], user, active, launcher_active))
    await call.answer()


@router.callback_query(F.data == "end_session")
async def end_session_cb(call: CallbackQuery):
    user = await db.get_user(call.from_user.id)
    if not user:
        await call.answer()
        return
    lang = user["lang"]
    ended = await db.end_user_sessions(user["telegram_id"])
    api.drop_user_runtime(user["telegram_id"])
    launcher_active = await db.has_active_launcher_session(user["telegram_id"])
    await call.message.edit_text(menu_text(user, False, launcher_active),
                                 reply_markup=main_menu(lang, user, False, launcher_active))
    await call.answer(t(lang, "session_ended" if ended else "session_none"), show_alert=True)


@router.callback_query(F.data == "end_launcher_session")
async def end_launcher_session_cb(call: CallbackQuery):
    user = await db.get_user(call.from_user.id)
    if not user:
        await call.answer()
        return
    lang = user["lang"]
    ended = await db.end_user_launcher_sessions(user["telegram_id"])
    game_active = await db.has_active_session(user["telegram_id"])
    await call.message.edit_text(menu_text(user, game_active, False),
                                 reply_markup=main_menu(lang, user, game_active, False))
    await call.answer(t(lang, "launcher_session_ended" if ended else "session_none"), show_alert=True)


@router.callback_query(F.data == "acc")
async def account(call: CallbackQuery):
    user = await db.get_user(call.from_user.id)
    if not user:
        await call.answer()
        return
    lang = user["lang"]
    await call.message.edit_text(
        t(lang, "account", nick=user["nick"], tid=user["telegram_id"], beta=beta_text(user, lang), role=role_text(user)),
        reply_markup=kb([btn(t(lang, "btn_back"), "menu")]))
    await call.answer()


@router.callback_query(F.data == "beta")
async def buy_beta(call: CallbackQuery):
    user = await db.get_user(call.from_user.id)
    lang = user["lang"] if user else "en"
    await call.message.edit_text(t(lang, "buy_beta"), reply_markup=kb([btn(t(lang, "btn_back"), "menu")]))
    await call.answer()


# ---------------------------------------------------------------- Beta key activation (everyone)

async def _process_key_redeem(message: Message, user, raw_key: str) -> None:
    lang = user["lang"]
    if too_many_attempts(message.from_user.id):
        await message.answer(t(lang, "too_fast"))
        return
    status, days, new_end = await db.redeem_beta_key(raw_key, message.from_user.id)
    back = kb([btn(t(lang, "btn_back"), "menu")])
    if status == "ok":
        if days <= 0 or new_end >= config.FOREVER - 1:
            await message.answer(t(lang, "key_ok_forever"), reply_markup=back)
        else:
            await message.answer(t(lang, "key_ok_days", days=days, until=fmt_date(new_end)), reply_markup=back)
    elif status == "exhausted":
        await message.answer(t(lang, "key_exhausted"), reply_markup=back)
    elif status == "already_used":
        await message.answer(t(lang, "key_already_used"), reply_markup=back)
    elif status == "already_forever":
        await message.answer(t(lang, "key_already_forever"), reply_markup=back)
    elif status == "banned":
        await message.answer(t(lang, "banned", until=fmt_date(user["banned_until"])))
    else:
        await message.answer(t(lang, "key_invalid"), reply_markup=back)


@router.callback_query(F.data == "redeem_key")
async def redeem_key_start(call: CallbackQuery, state: FSMContext):
    user = await db.get_user(call.from_user.id)
    if not user:
        await call.answer()
        return
    lang = user["lang"]
    await state.set_state(Redeem.key)
    await call.message.edit_text(
        t(lang, "ask_key"),
        reply_markup=kb([btn(t(lang, "btn_back"), "menu")]),
    )
    await call.answer()


@router.message(Redeem.key, F.text)
async def redeem_key_input(message: Message, state: FSMContext):
    user = await db.get_user(message.from_user.id)
    if not user:
        await state.clear()
        await message.answer(t("en", "need_account"))
        return
    raw = message.text.strip()
    if raw.startswith("/"):
        await state.clear()
        return
    await state.clear()
    await _process_key_redeem(message, user, raw)


@router.message(Command("key", "redeem"))
async def redeem_key_cmd(message: Message, command: CommandObject, state: FSMContext):
    await state.clear()
    user = await db.get_user(message.from_user.id)
    if not user:
        await message.answer(t("en", "need_account"))
        return
    code = (command.args or "").strip()
    if not code:
        await message.answer(t(user["lang"], "key_usage"))
        return
    await _process_key_redeem(message, user, code)


# ---------------------------------------------------------------- /login code

@router.message(Command("login", "l"))
async def login(message: Message, command: CommandObject):
    user = await db.get_user(message.from_user.id)
    if not user:
        await message.answer(t("en", "need_account"))
        return
    lang = user["lang"]
    if too_many_attempts(message.from_user.id):
        await message.answer(t(lang, "too_fast"))
        return
    code = (command.args or "").strip().strip('"')
    if not re.fullmatch(r"\d{6}", code):
        await message.answer(t(lang, "login_usage"))
        return
    result, kind = await db.activate_code(code, message.from_user.id)
    if result == "ok":
        key = "login_ok_launcher" if kind == "launcher" else "login_ok"
        await message.answer(t(lang, key, nick=user["nick"]))
    elif result == "already_active":
        key = "login_already_active_launcher" if kind == "launcher" else "login_already_active"
        await message.answer(t(lang, key))
    elif result == "expired":
        await message.answer(t(lang, "login_expired"))
    elif result == "banned":
        await message.answer(t(lang, "banned", until=fmt_date(user["banned_until"])))
    else:
        await message.answer(t(lang, "login_invalid"))


# ---------------------------------------------------------------- DB backup (every 12h) & owner restore

def _make_db_snapshot() -> tuple[str, int]:
    """Creates a clean consistent SQLite snapshot in a temp file and returns (path, user_count)."""
    tmp = tempfile.NamedTemporaryFile(prefix="notevisuals_backup_", suffix=".db", delete=False)
    tmp.close()
    src = sqlite3.connect(config.DB_PATH)
    dst = sqlite3.connect(tmp.name)
    try:
        src.backup(dst)
        cur = dst.execute("SELECT COUNT(*) FROM users")
        users_cnt = int(cur.fetchone()[0])
    finally:
        dst.close()
        src.close()
    return tmp.name, users_cnt


async def send_db_backup(bot_instance, chat_id: int, label: str = "Автобэкап (12ч)") -> None:
    if not os.path.exists(config.DB_PATH):
        return
    snap_path, users_cnt = await asyncio.to_thread(_make_db_snapshot)
    try:
        stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M")
        caption = f"💾 {label}\nПользователей: {users_cnt}\nВремя: {stamp.replace('_', ' ')}"
        await bot_instance.send_document(
            chat_id,
            FSInputFile(snap_path, filename=f"notevisuals_{stamp}.db"),
            caption=caption,
        )
    finally:
        try:
            os.remove(snap_path)
        except OSError:
            pass


async def backup_loop(bot_instance) -> None:
    """Sends a database backup to all OWNER_IDS every 12 hours."""
    while True:
        await asyncio.sleep(12 * 3600)
        for oid in config.OWNER_IDS:
            try:
                await send_db_backup(bot_instance, oid, "Автобэкап (каждые 12ч)")
            except Exception:
                pass


@router.message(Command("backup"))
async def backup_cmd(message: Message):
    if message.from_user.id not in config.OWNER_IDS:
        return
    try:
        await send_db_backup(message.bot, message.chat.id, "Ручной бэкап")
    except Exception as e:
        await message.answer(f"Ошибка бэкапа: {e}")


@router.message(F.document)
async def restore_db_doc(message: Message):
    """Owner can restore notevisuals.db by sending a .db file with caption /restore."""
    if message.from_user.id not in config.OWNER_IDS:
        return
    caption = (message.caption or "").strip().lower()
    doc = message.document
    if not doc or not (doc.file_name or "").lower().endswith(".db") or caption != "/restore":
        return
    tmp = tempfile.NamedTemporaryFile(prefix="nv_restore_", suffix=".db", delete=False)
    tmp.close()
    try:
        await message.bot.download(doc, destination=tmp.name)
        # Validate SQLite DB and check users table
        con = sqlite3.connect(tmp.name)
        try:
            cnt = int(con.execute("SELECT COUNT(*) FROM users").fetchone()[0])
        finally:
            con.close()
        shutil.copy2(tmp.name, config.DB_PATH)
        await db.init()
        await message.answer(f"✅ База данных восстановлена! Пользователей: {cnt}")
    except Exception as e:
        await message.answer(f"❌ Не удалось восстановить базу: {e}")
    finally:
        try:
            os.remove(tmp.name)
        except OSError:
            pass
