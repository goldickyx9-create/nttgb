"""Admin panel inside the bot: accounts, bans, Beta, admins and cloud configs."""
import io
import json
import re

from aiogram import F, Router
from aiogram.filters import BaseFilter, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from . import config, db, releases
from .config import FOREVER
from .ui import beta_text, btn, fmt_date, kb, role_text, tr

PAGE = 8
router = Router()


class AdminFilter(BaseFilter):
    async def __call__(self, event) -> bool:
        row = await db.get_user(event.from_user.id)
        return bool(row and row["role"] >= db.ROLE_ADMIN)


router.message.filter(AdminFilter())
router.callback_query.filter(AdminFilter())


class Adm(StatesGroup):
    search = State()
    ban_days = State()
    beta_days = State()
    key_days = State()
    key_uses = State()
    key_count = State()
    upload = State()
    build = State()


def can_manage(actor, target) -> bool:
    """Owners manage everybody except owners, admins manage only normal users, nobody manages himself."""
    if target["telegram_id"] == actor["telegram_id"]:
        return False
    if actor["role"] >= db.ROLE_OWNER:
        return target["role"] < db.ROLE_OWNER
    return target["role"] == db.ROLE_USER


async def notify(call_or_msg, tid: int, ru: str, en: str) -> None:
    row = await db.get_user(tid)
    try:
        await call_or_msg.bot.send_message(tid, tr(row["lang"] if row else "en", ru, en))
    except Exception:
        pass


def tag(u) -> str:
    s = u["nick"]
    if u["role"] >= db.ROLE_OWNER:
        s += " 👑"
    elif u["role"] >= db.ROLE_ADMIN:
        s += " ★"
    if db.beta_active(u):
        s += " β"
    if db.is_banned(u):
        s += " 🚫"
    return s


# ---------------------------------------------------------------- panel

async def panel_markup(lang: str):
    return kb([btn(tr(lang, "📋 Все аккаунты", "📋 All accounts"), "adm:list:0")],
              [btn(tr(lang, "🔎 Поиск по нику", "🔎 Search by nick"), "adm:search")],
              [btn(tr(lang, "🔑 Ключи Beta", "🔑 Beta keys"), "adm:keys")],
              [btn(tr(lang, "☁ Облачные конфиги", "☁ Cloud configs"), "adm:cc")],
              [btn(tr(lang, "⬆ Загрузить сборку мода", "⬆ Upload a mod build"), "adm:build")],
              [btn(tr(lang, "Назад", "Back"), "menu")])


@router.message(Command("admin"))
async def admin_cmd(message: Message, state: FSMContext):
    await state.clear()
    me = await db.get_user(message.from_user.id)
    await message.answer(tr(me["lang"], "🛠 Админ-панель", "🛠 Admin panel"), reply_markup=await panel_markup(me["lang"]))


@router.callback_query(F.data == "admin")
async def admin_btn(call: CallbackQuery, state: FSMContext):
    await state.clear()
    me = await db.get_user(call.from_user.id)
    await call.message.edit_text(tr(me["lang"], "🛠 Админ-панель", "🛠 Admin panel"), reply_markup=await panel_markup(me["lang"]))
    await call.answer()


# ---------------------------------------------------------------- list + search

async def show_list(target_msg, me, page: int, query: str | None = None, edit: bool = True):
    lang = me["lang"]
    rows, total = await db.list_users(page * PAGE, PAGE, query)
    lines = [tr(lang, f"📋 Аккаунты: {total}", f"📋 Accounts: {total}") + (f"  («{query}»)" if query else "")]
    buttons = [[btn(tag(u), f"adm:u:{u['telegram_id']}")] for u in rows]
    nav = []
    if page > 0 and not query:
        nav.append(btn("◀", f"adm:list:{page - 1}"))
    if (page + 1) * PAGE < total and not query:
        nav.append(btn("▶", f"adm:list:{page + 1}"))
    if nav:
        buttons.append(nav)
    buttons.append([btn(tr(lang, "Назад", "Back"), "admin")])
    markup = kb(*buttons)
    if edit:
        await target_msg.edit_text("\n".join(lines), reply_markup=markup)
    else:
        await target_msg.answer("\n".join(lines), reply_markup=markup)


@router.callback_query(F.data.startswith("adm:list:"))
async def list_cb(call: CallbackQuery):
    me = await db.get_user(call.from_user.id)
    await show_list(call.message, me, int(call.data.split(":")[2]))
    await call.answer()


@router.callback_query(F.data == "adm:search")
async def search_start(call: CallbackQuery, state: FSMContext):
    me = await db.get_user(call.from_user.id)
    await state.set_state(Adm.search)
    await call.message.edit_text(tr(me["lang"], "Введите ник (или часть ника):", "Send a nickname (or a part of it):"),
                                 reply_markup=kb([btn(tr(me["lang"], "Отмена", "Cancel"), "admin")]))
    await call.answer()


@router.message(Adm.search, F.text)
async def search_do(message: Message, state: FSMContext):
    me = await db.get_user(message.from_user.id)
    await state.clear()
    await show_list(message, me, 0, query=message.text.strip()[:32], edit=False)


# ---------------------------------------------------------------- account card

async def card(me, target) -> tuple[str, object]:
    lang = me["lang"]
    ban = tr(lang, "нет", "no")
    if db.is_banned(target):
        ban = tr(lang, f"до {fmt_date(target['banned_until'])}", f"until {fmt_date(target['banned_until'])}")
    text = tr(lang,
              f"👤 {target['nick']}\nTelegram ID: {target['telegram_id']}\nРоль: {role_text(target)}\n"
              f"Beta: {beta_text(target, lang)}\nБан: {ban}\nСоздан: {fmt_date(target['created_at'])}",
              f"👤 {target['nick']}\nTelegram ID: {target['telegram_id']}\nRole: {role_text(target)}\n"
              f"Beta: {beta_text(target, lang)}\nBan: {ban}\nCreated: {fmt_date(target['created_at'])}")
    tid = target["telegram_id"]
    rows = []
    if can_manage(me, target):
        rows.append([btn(tr(lang, "🚫 Забанить", "🚫 Ban"), f"adm:ban:{tid}"),
                     btn(tr(lang, "♻ Разбанить", "♻ Unban"), f"adm:unban:{tid}")])
        rows.append([btn(tr(lang, "β Выдать Beta", "β Give Beta"), f"adm:bg:{tid}"),
                     btn(tr(lang, "β Забрать Beta", "β Take Beta"), f"adm:bt:{tid}")])
        if target["role"] == db.ROLE_USER:
            rows.append([btn(tr(lang, "★ Назначить админом", "★ Make admin"), f"adm:mk:{tid}")])
        elif me["role"] >= db.ROLE_OWNER and target["role"] == db.ROLE_ADMIN:
            rows.append([btn(tr(lang, "★ Снять админа", "★ Remove admin"), f"adm:rm:{tid}")])
        rows.append([btn(tr(lang, "☁ Загрузить конфиг этому юзеру", "☁ Upload a config for this user"), f"adm:cfg:user:{tid}")])
    rows.append([btn(tr(lang, "К списку", "To the list"), "adm:list:0")])
    return text, kb(*rows)


async def show_card(call_or_msg, me, tid: int, edit: bool) -> None:
    target = await db.get_user(tid)
    if not target:
        return
    text, markup = await card(me, target)
    if edit:
        await call_or_msg.edit_text(text, reply_markup=markup)
    else:
        await call_or_msg.answer(text, reply_markup=markup)


@router.callback_query(F.data.startswith("adm:u:"))
async def open_card(call: CallbackQuery):
    me = await db.get_user(call.from_user.id)
    await show_card(call.message, me, int(call.data.split(":")[2]), edit=True)
    await call.answer()


async def guarded(call: CallbackQuery):
    """Loads actor + target and checks the rights. Returns (me, target) or None."""
    me = await db.get_user(call.from_user.id)
    target = await db.get_user(int(call.data.split(":")[-1]))
    if not target or not can_manage(me, target):
        await call.answer(tr(me["lang"], "Нет прав на это действие.", "You have no rights for this."), show_alert=True)
        return None
    return me, target


@router.callback_query(F.data.startswith("adm:unban:"))
async def do_unban(call: CallbackQuery):
    g = await guarded(call)
    if g:
        await db.unban(g[1]["telegram_id"])
        await notify(call, g[1]["telegram_id"], "Ваш аккаунт разблокирован.", "Your account was unbanned.")
        await show_card(call.message, g[0], g[1]["telegram_id"], edit=True)
    await call.answer()


def _parse_beta_days(raw: str) -> int | None:
    """Returns 0 for forever, positive int 1..4000 for days, or None if invalid."""
    s = raw.strip().lower()
    if s in ("0", "forever", "inf", "навсегда", "вечно", "бессрочно"):
        return 0
    if s.isdigit():
        val = int(s)
        if 1 <= val <= 4000:
            return val
    return None


async def _apply_give_beta(call_or_msg, me, tid: int, days: int, edit: bool) -> None:
    target = await db.get_user(tid)
    if not target or not can_manage(me, target):
        return
    forever = (days <= 0)
    await db.give_beta(tid, days=days, forever=forever)
    if forever:
        await notify(call_or_msg, tid, "Вам выдана подписка Beta навсегда!", "You got a Beta subscription forever!")
    else:
        await notify(call_or_msg, tid,
                     f"Вам выдана подписка Beta на {days} дн.!",
                     f"You got a Beta subscription for {days} days!")
    await show_card(call_or_msg, me, tid, edit=edit)


@router.callback_query(F.data.startswith("adm:bg:"))
async def give_beta_start(call: CallbackQuery, state: FSMContext):
    g = await guarded(call)
    if not g:
        await call.answer()
        return
    me, target = g
    lang = me["lang"]
    tid = target["telegram_id"]
    await state.set_state(Adm.beta_days)
    await state.update_data(target=tid)
    await call.message.edit_text(
        tr(lang,
           f"β Выдача Beta для {target['nick']}.\nНапишите количество дней (1–4000) или «навсегда» (0), "
           f"либо выберите вариант ниже (срок суммируется с текущей подпиской):",
           f"β Grant Beta for {target['nick']}.\nSend the number of days (1–4000) or \"forever\" (0), "
           f"or choose an option below (time adds onto any active subscription):"),
        reply_markup=kb(
            [btn(tr(lang, "7 дн", "7d"), f"adm:bgd:{tid}:7"),
             btn(tr(lang, "30 дн", "30d"), f"adm:bgd:{tid}:30"),
             btn(tr(lang, "90 дн", "90d"), f"adm:bgd:{tid}:90")],
            [btn(tr(lang, "♾ Навсегда", "♾ Forever"), f"adm:bgd:{tid}:0")],
            [btn(tr(lang, "Отмена", "Cancel"), f"adm:u:{tid}")],
        ),
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:bgd:"))
async def give_beta_quick(call: CallbackQuery, state: FSMContext):
    parts = call.data.split(":")
    tid, days = int(parts[2]), int(parts[3])
    me = await db.get_user(call.from_user.id)
    target = await db.get_user(tid)
    await state.clear()
    if not target or not can_manage(me, target):
        await call.answer(tr(me["lang"], "Нет прав на это действие.", "You have no rights for this."), show_alert=True)
        return
    await _apply_give_beta(call.message, me, tid, days, edit=True)
    await call.answer()


@router.message(Adm.beta_days, F.text)
async def give_beta_text(message: Message, state: FSMContext):
    me = await db.get_user(message.from_user.id)
    days = _parse_beta_days(message.text)
    if days is None:
        await message.answer(tr(me["lang"],
                                "Напишите число дней от 1 до 4000, либо «навсегда» (0).",
                                "Send a number of days from 1 to 4000, or \"forever\" (0)."))
        return
    tid = (await state.get_data())["target"]
    await state.clear()
    await _apply_give_beta(message, me, tid, days, edit=False)


@router.callback_query(F.data.startswith("adm:bt:"))
async def do_take_beta(call: CallbackQuery):
    g = await guarded(call)
    if g:
        await db.take_beta(g[1]["telegram_id"])
        await notify(call, g[1]["telegram_id"], "Подписка Beta снята.", "Your Beta subscription was removed.")
        await show_card(call.message, g[0], g[1]["telegram_id"], edit=True)
    await call.answer()


@router.callback_query(F.data.startswith("adm:mk:"))
async def do_make_admin(call: CallbackQuery):
    g = await guarded(call)
    if g and g[1]["role"] == db.ROLE_USER:
        await db.set_role(g[1]["telegram_id"], db.ROLE_ADMIN)
        await notify(call, g[1]["telegram_id"], "Вы назначены админом бота.", "You are now an admin of the bot.")
        await show_card(call.message, g[0], g[1]["telegram_id"], edit=True)
    await call.answer()


@router.callback_query(F.data.startswith("adm:rm:"))
async def do_remove_admin(call: CallbackQuery):
    g = await guarded(call)
    if g and g[0]["role"] >= db.ROLE_OWNER and g[1]["role"] == db.ROLE_ADMIN:
        await db.set_role(g[1]["telegram_id"], db.ROLE_USER)
        await show_card(call.message, g[0], g[1]["telegram_id"], edit=True)
    await call.answer()


# ---------------------------------------------------------------- ban (1..4000 days)

@router.callback_query(F.data.startswith("adm:ban:"))
async def ban_start(call: CallbackQuery, state: FSMContext):
    g = await guarded(call)
    if not g:
        await call.answer()
        return
    await state.set_state(Adm.ban_days)
    await state.update_data(target=g[1]["telegram_id"])
    await call.message.edit_text(tr(g[0]["lang"], f"Бан для {g[1]['nick']}: на сколько дней? Напишите число от 1 до 4000.",
                                    f"Ban for {g[1]['nick']}: how many days? Send a number from 1 to 4000."),
                                 reply_markup=kb([btn(tr(g[0]["lang"], "Отмена", "Cancel"), f"adm:u:{g[1]['telegram_id']}")]))
    await call.answer()


@router.message(Adm.ban_days, F.text)
async def ban_do(message: Message, state: FSMContext):
    me = await db.get_user(message.from_user.id)
    text = message.text.strip()
    if not text.isdigit() or not 1 <= int(text) <= 4000:
        await message.answer(tr(me["lang"], "Нужно число от 1 до 4000.", "A number from 1 to 4000 is needed."))
        return
    tid = (await state.get_data())["target"]
    await state.clear()
    target = await db.get_user(tid)
    if not target or not can_manage(me, target):
        await message.answer(tr(me["lang"], "Нет прав на это действие.", "You have no rights for this."))
        return
    days = int(text)
    await db.ban(tid, days)
    await notify(message, tid, f"Ваш аккаунт заблокирован на {days} дн.", f"Your account was banned for {days} days.")
    await show_card(message, me, tid, edit=False)


# ---------------------------------------------------------------- cloud configs

@router.callback_query(F.data == "adm:cc")
async def cc_menu(call: CallbackQuery):
    me = await db.get_user(call.from_user.id)
    lang = me["lang"]
    await call.message.edit_text(
        tr(lang, "☁ Облачные конфиги. Загрузите .json конфиг из мода (Configs) — в игре он появится в Cloud Configs "
                 "и его можно только применить.", "☁ Cloud configs. Upload a .json config made in the mod (Configs): "
                                                  "in the game it shows up in Cloud Configs and can only be applied."),
        reply_markup=kb([btn(tr(lang, "⬆ Всем юзерам", "⬆ For all users"), "adm:cfg:all:0")],
                        [btn(tr(lang, "⬆ Всем с Beta", "⬆ For all Beta users"), "adm:cfg:beta:0")],
                        [btn(tr(lang, "📃 Список / удалить", "📃 List / delete"), "adm:cclist")],
                        [btn(tr(lang, "Назад", "Back"), "admin")]))
    await call.answer()


@router.callback_query(F.data.startswith("adm:cfg:"))
async def upload_start(call: CallbackQuery, state: FSMContext):
    me = await db.get_user(call.from_user.id)
    _, _, scope, target = call.data.split(":")
    await state.set_state(Adm.upload)
    await state.update_data(scope=scope, target=int(target))
    await call.message.edit_text(
        tr(me["lang"], "Отправьте файл конфига (.json). Название берётся из подписи к файлу, а если её нет — из имени файла.",
           "Send the config file (.json). The name is taken from the caption, or from the file name when there is none."),
        reply_markup=kb([btn(tr(me["lang"], "Отмена", "Cancel"), "adm:cc")]))
    await call.answer()


@router.message(Adm.upload, F.document)
async def upload_do(message: Message, state: FSMContext):
    me = await db.get_user(message.from_user.id)
    lang = me["lang"]
    doc = message.document
    if doc.file_size and doc.file_size > config.MAX_CONFIG_BYTES:
        await message.answer(tr(lang, "Файл слишком большой.", "The file is too big."))
        return
    buf = io.BytesIO()
    await message.bot.download(doc, destination=buf)
    try:
        data = json.loads(buf.getvalue().decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError
    except Exception:
        await message.answer(tr(lang, "Это не похоже на конфиг (нужен JSON-объект). Отправьте другой файл.",
                                "That does not look like a config (a JSON object is needed). Send another file."))
        return
    info = await state.get_data()
    raw = (message.caption or (doc.file_name or "config").rsplit(".", 1)[0]).strip()
    name = re.sub(r"[^A-Za-z0-9_\- ]", "", raw)[:24].strip() or "config"
    scope, target = info["scope"], info["target"] or None
    await state.clear()
    await db.add_cloud_config(name, scope, target, json.dumps(data, separators=(",", ":")), message.from_user.id)
    who = {"all": tr(lang, "всем юзерам", "all users"), "beta": tr(lang, "всем с Beta", "all Beta users")}.get(scope)
    if who is None:
        t = await db.get_user(target)
        who = t["nick"] if t else str(target)
    await message.answer(tr(lang, f"✅ Конфиг «{name}» загружен ({who}). В игре он обновится при следующем входе.",
                            f"✅ Config \"{name}\" uploaded ({who}). It reaches the game at the next login."),
                         reply_markup=kb([btn(tr(lang, "К облачным конфигам", "To cloud configs"), "adm:cc")]))


@router.callback_query(F.data == "adm:cclist")
async def cc_list(call: CallbackQuery):
    me = await db.get_user(call.from_user.id)
    lang = me["lang"]
    items = await db.list_cloud_configs()
    scope_name = {"all": tr(lang, "все", "all"), "beta": "Beta"}
    rows = [[btn(f"🗑 {c['name']} — {scope_name.get(c['scope'], c['target_nick'] or c['target_id'])}", f"adm:ccdel:{c['id']}")]
            for c in items]
    rows.append([btn(tr(lang, "Назад", "Back"), "adm:cc")])
    await call.message.edit_text(tr(lang, "📃 Облачные конфиги (нажмите, чтобы удалить):", "📃 Cloud configs (tap to delete):")
                                 if items else tr(lang, "Облачных конфигов нет.", "There are no cloud configs."),
                                 reply_markup=kb(*rows))
    await call.answer()


@router.callback_query(F.data.startswith("adm:ccdel:"))
async def cc_delete(call: CallbackQuery):
    await db.delete_cloud_config(int(call.data.split(":")[2]))
    await cc_list(call)


# ---------------------------------------------------------------- Beta keys (create batch, list, delete)

def _fmt_key_days(days: int, lang: str) -> str:
    if days <= 0:
        return tr(lang, "навсегда", "forever")
    return tr(lang, f"{days} дн.", f"{days}d")


@router.callback_query(F.data == "adm:keys")
async def keys_menu(call: CallbackQuery, state: FSMContext):
    await state.clear()
    me = await db.get_user(call.from_user.id)
    lang = me["lang"]
    await call.message.edit_text(
        tr(lang,
           "🔑 Управление ключами Beta.\nКлючи выдают только статус Beta (срок суммируется с текущей подпиской).",
           "🔑 Beta key management.\nKeys grant Beta access only (time adds onto any active subscription)."),
        reply_markup=kb(
            [btn(tr(lang, "➕ Создать ключи", "➕ Create keys"), "adm:key:new")],
            [btn(tr(lang, "📃 Список / удалить ключи", "📃 List / delete keys"), "adm:key:list")],
            [btn(tr(lang, "Назад", "Back"), "admin")],
        ),
    )
    await call.answer()


@router.callback_query(F.data == "adm:key:new")
async def key_new_start(call: CallbackQuery, state: FSMContext):
    me = await db.get_user(call.from_user.id)
    lang = me["lang"]
    await state.set_state(Adm.key_days)
    await call.message.edit_text(
        tr(lang,
           "🔑 Шаг 1/3 — Срок Beta для ключа.\nНапишите количество дней (1–4000) или «навсегда» (0), либо выберите ниже:",
           "🔑 Step 1/3 — Beta duration.\nSend number of days (1–4000) or \"forever\" (0), or pick below:"),
        reply_markup=kb(
            [btn(tr(lang, "7 дн", "7d"), "adm:kd:7"),
             btn(tr(lang, "30 дн", "30d"), "adm:kd:30"),
             btn(tr(lang, "90 дн", "90d"), "adm:kd:90")],
            [btn(tr(lang, "♾ Навсегда", "♾ Forever"), "adm:kd:0")],
            [btn(tr(lang, "Отмена", "Cancel"), "adm:keys")],
        ),
    )
    await call.answer()


async def _ask_key_uses(target_msg, lang: str, days: int, edit: bool) -> None:
    text = tr(lang,
              f"🔑 Шаг 2/3 — Количество активаций на 1 ключ (срок: {_fmt_key_days(days, lang)}).\n"
              f"Напишите число от 1 до 10000 или выберите ниже:",
              f"🔑 Step 2/3 — Activations per key (duration: {_fmt_key_days(days, lang)}).\n"
              f"Send a number from 1 to 10000 or pick below:")
    markup = kb(
        [btn("1", "adm:ku:1"), btn("5", "adm:ku:5"), btn("10", "adm:ku:10"), btn("50", "adm:ku:50")],
        [btn(tr(lang, "Отмена", "Cancel"), "adm:keys")],
    )
    if edit:
        await target_msg.edit_text(text, reply_markup=markup)
    else:
        await target_msg.answer(text, reply_markup=markup)


@router.callback_query(Adm.key_days, F.data.startswith("adm:kd:"))
async def key_days_cb(call: CallbackQuery, state: FSMContext):
    me = await db.get_user(call.from_user.id)
    days = int(call.data.split(":")[2])
    await state.update_data(key_days=days)
    await state.set_state(Adm.key_uses)
    await _ask_key_uses(call.message, me["lang"], days, edit=True)
    await call.answer()


@router.message(Adm.key_days, F.text)
async def key_days_msg(message: Message, state: FSMContext):
    me = await db.get_user(message.from_user.id)
    days = _parse_beta_days(message.text)
    if days is None:
        await message.answer(tr(me["lang"],
                                "Нужно число дней от 1 до 4000, либо «навсегда» (0).",
                                "Send a number of days from 1 to 4000, or \"forever\" (0)."))
        return
    await state.update_data(key_days=days)
    await state.set_state(Adm.key_uses)
    await _ask_key_uses(message, me["lang"], days, edit=False)


async def _ask_key_count(target_msg, lang: str, days: int, uses: int, edit: bool) -> None:
    text = tr(lang,
              f"🔑 Шаг 3/3 — Сколько ключей создать (пачкой)?\n"
              f"Срок: {_fmt_key_days(days, lang)} | Активаций на ключ: {uses}\n"
              f"Напишите число от 1 до 100 или выберите ниже:",
              f"🔑 Step 3/3 — How many keys to generate (batch)?\n"
              f"Duration: {_fmt_key_days(days, lang)} | Uses per key: {uses}\n"
              f"Send a number from 1 to 100 or pick below:")
    markup = kb(
        [btn("1", "adm:kc:1"), btn("5", "adm:kc:5"), btn("10", "adm:kc:10"), btn("25", "adm:kc:25"), btn("50", "adm:kc:50")],
        [btn(tr(lang, "Отмена", "Cancel"), "adm:keys")],
    )
    if edit:
        await target_msg.edit_text(text, reply_markup=markup)
    else:
        await target_msg.answer(text, reply_markup=markup)


@router.callback_query(Adm.key_uses, F.data.startswith("adm:ku:"))
async def key_uses_cb(call: CallbackQuery, state: FSMContext):
    me = await db.get_user(call.from_user.id)
    uses = int(call.data.split(":")[2])
    data = await state.get_data()
    await state.update_data(key_uses=uses)
    await state.set_state(Adm.key_count)
    await _ask_key_count(call.message, me["lang"], data["key_days"], uses, edit=True)
    await call.answer()


@router.message(Adm.key_uses, F.text)
async def key_uses_msg(message: Message, state: FSMContext):
    me = await db.get_user(message.from_user.id)
    raw = message.text.strip()
    if not raw.isdigit() or not 1 <= int(raw) <= 10000:
        await message.answer(tr(me["lang"], "Нужно число от 1 до 10000.", "Send a number from 1 to 10000."))
        return
    uses = int(raw)
    data = await state.get_data()
    await state.update_data(key_uses=uses)
    await state.set_state(Adm.key_count)
    await _ask_key_count(message, me["lang"], data["key_days"], uses, edit=False)


async def _finish_create_keys(target_msg, me, days: int, uses: int, count: int) -> None:
    lang = me["lang"]
    keys = await db.create_beta_keys(days, uses, count, me["telegram_id"])
    dur_str = _fmt_key_days(days, lang)
    header = tr(lang,
                f"✅ Создано ключей: {len(keys)}\nСрок Beta: {dur_str} | Активаций на ключ: {uses}",
                f"✅ Keys created: {len(keys)}\nBeta duration: {dur_str} | Uses per key: {uses}")
    back = kb([btn(tr(lang, "🔑 К ключам", "🔑 Back to keys"), "adm:keys")])
    if len(keys) <= 30:
        body = "\n".join(f"`{k}`" for k in keys)
        await target_msg.answer(f"{header}\n\n{body}", parse_mode="Markdown", reply_markup=back)
    else:
        txt = "\n".join(keys).encode("utf-8")
        await target_msg.answer_document(
            BufferedInputFile(txt, filename=f"beta_keys_{len(keys)}.txt"),
            caption=header,
            reply_markup=back,
        )


@router.callback_query(Adm.key_count, F.data.startswith("adm:kc:"))
async def key_count_cb(call: CallbackQuery, state: FSMContext):
    me = await db.get_user(call.from_user.id)
    count = int(call.data.split(":")[2])
    data = await state.get_data()
    await state.clear()
    await _finish_create_keys(call.message, me, data["key_days"], data["key_uses"], count)
    await call.answer()


@router.message(Adm.key_count, F.text)
async def key_count_msg(message: Message, state: FSMContext):
    me = await db.get_user(message.from_user.id)
    raw = message.text.strip()
    if not raw.isdigit() or not 1 <= int(raw) <= 100:
        await message.answer(tr(me["lang"], "Нужно число от 1 до 100.", "Send a number from 1 to 100."))
        return
    count = int(raw)
    data = await state.get_data()
    await state.clear()
    await _finish_create_keys(message, me, data["key_days"], data["key_uses"], count)


@router.callback_query(F.data == "adm:key:list")
async def key_list(call: CallbackQuery):
    me = await db.get_user(call.from_user.id)
    lang = me["lang"]
    items = await db.list_beta_keys(30)
    rows = [
        [btn(f"🗑 {k['key_code']} • {_fmt_key_days(k['days'], lang)} ({k['used_count']}/{k['max_uses']})",
             f"adm:key:del:{k['key_code']}")]
        for k in items
    ]
    rows.append([btn(tr(lang, "Назад", "Back"), "adm:keys")])
    await call.message.edit_text(
        tr(lang, "📃 Последние ключи Beta (нажмите, чтобы удалить):", "📃 Recent Beta keys (tap to delete):")
        if items else tr(lang, "Ключей Beta пока нет.", "There are no Beta keys yet."),
        reply_markup=kb(*rows),
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:key:del:"))
async def key_delete(call: CallbackQuery):
    code = call.data.split(":", 3)[3]
    await db.delete_beta_key(code)
    await key_list(call)


# ---------------------------------------------------------------- mod build (what the Download button sends)

@router.callback_query(F.data == "adm:build")
async def build_start(call: CallbackQuery, state: FSMContext):
    me = await db.get_user(call.from_user.id)
    lang = me["lang"]
    cur = releases.load()
    await state.set_state(Adm.build)
    await call.message.edit_text(
        tr(lang, "Отправьте .jar мода. Версию напишите в подписи к файлу (например 1.2). "
                 f"Сейчас у юзеров: {cur['version'] if cur else 'ничего'}.",
           "Send the mod .jar. Write the version in the caption (for example 1.2). "
           f"Users currently get: {cur['version'] if cur else 'nothing'}."),
        reply_markup=kb([btn(tr(lang, "Отмена", "Cancel"), "admin")]))
    await call.answer()


@router.message(Adm.build, F.document)
async def build_do(message: Message, state: FSMContext):
    me = await db.get_user(message.from_user.id)
    lang = me["lang"]
    doc = message.document
    if not (doc.file_name or "").lower().endswith(".jar"):
        await message.answer(tr(lang, "Нужен файл .jar.", "A .jar file is needed."))
        return
    version = re.sub(r"[^A-Za-z0-9._\- ]", "", (message.caption or "").strip())[:20] or "latest"
    releases.DIR.mkdir(exist_ok=True)
    name = f"NoteVisuals-{version.replace(' ', '_')}.jar"
    await message.bot.download(doc, destination=releases.DIR / name)
    releases.save(name, version)          # the file_id is cached after the first download by a user
    await state.clear()
    await message.answer(tr(lang, f"✅ Сборка {version} загружена. Кнопка «Скачать визуал» теперь отдаёт её.",
                            f"✅ Build {version} uploaded. The Download button now hands it out."),
                         reply_markup=kb([btn(tr(lang, "К админ-панели", "To the admin panel"), "admin")]))
