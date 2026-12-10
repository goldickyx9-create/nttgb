import re
import time
from collections import defaultdict, deque

from aiogram import BaseMiddleware, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, FSInputFile, Message

from . import config, db, releases
from .texts import t
from .ui import beta_text, btn, fmt_date, kb, role_text

router = Router()
NICK_RE = re.compile(r"^[A-Za-z0-9_]+$")


class Reg(StatesGroup):
    nick = State()
    confirm = State()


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


def main_menu(lang: str, row) -> object:
    def link(key, url, cb):
        return btn(t(lang, key), url=url) if url else btn(t(lang, key), cb)

    rows = [
        [link("btn_download", config.DOWNLOAD_URL, "dl")],
        [link("btn_support", config.SUPPORT_URL, "soon")],
        [btn(t(lang, "btn_account"), "acc"), btn(t(lang, "btn_friends"), "fr")],
        [btn(t(lang, "btn_buy_beta"), "beta")],
        [link("btn_channel", config.CHANNEL_URL, "soon"), link("btn_discord", config.DISCORD_URL, "soon")],
    ]
    if row and row["role"] >= db.ROLE_ADMIN:
        rows.append([btn(t(lang, "btn_admin"), "admin")])
    return kb(*rows)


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
    await target.answer(t(row["lang"], "welcome", nick=row["nick"]), reply_markup=main_menu(row["lang"], row))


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
        await call.message.edit_text(t(user["lang"], "welcome", nick=user["nick"]),
                                     reply_markup=main_menu(user["lang"], user))
    await call.answer()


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
    result = await db.activate_code(code, message.from_user.id)
    if result == "ok":
        await message.answer(t(lang, "login_ok", nick=user["nick"]))
    elif result == "expired":
        await message.answer(t(lang, "login_expired"))
    elif result == "banned":
        await message.answer(t(lang, "banned", until=fmt_date(user["banned_until"])))
    else:
        await message.answer(t(lang, "login_invalid"))
