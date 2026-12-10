"""Cloud friends: request by nick, accept / decline, remove (removes on both sides)."""
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from . import db
from .ui import btn, kb, tr

router = Router()


class FriendAdd(StatesGroup):
    nick = State()


async def render(user) -> tuple[str, object]:
    lang = user["lang"]
    friends = await db.list_friends(user["telegram_id"])
    reqs = await db.incoming_requests(user["telegram_id"])
    text = tr(lang, f"👥 Друзья ({len(friends)})\nНажмите на ник, чтобы удалить из друзей.",
              f"👥 Friends ({len(friends)})\nTap a nickname to remove the friend.")
    rows = [[btn(tr(lang, "➕ Добавить", "➕ Add friend"), "fr:add"),
             btn(tr(lang, f"📨 Заявки ({len(reqs)})", f"📨 Requests ({len(reqs)})"), "fr:req")]]
    pair = []
    for f in friends[:40]:
        pair.append(btn(f"❌ {f['nick']}", f"fr:del:{f['telegram_id']}"))
        if len(pair) == 2:
            rows.append(pair)
            pair = []
    if pair:
        rows.append(pair)
    rows.append([btn(tr(lang, "Назад", "Back"), "menu")])
    return text, kb(*rows)


@router.callback_query(F.data == "fr")
async def friends_menu(call: CallbackQuery, state: FSMContext):
    await state.clear()
    user = await db.get_user(call.from_user.id)
    if user:
        text, markup = await render(user)
        await call.message.edit_text(text, reply_markup=markup)
    await call.answer()


@router.callback_query(F.data == "fr:add")
async def add_start(call: CallbackQuery, state: FSMContext):
    user = await db.get_user(call.from_user.id)
    await state.set_state(FriendAdd.nick)
    await call.message.edit_text(tr(user["lang"], "Напишите ник друга, которого хотите добавить:",
                                    "Send the nickname of the friend you want to add:"),
                                 reply_markup=kb([btn(tr(user["lang"], "Отмена", "Cancel"), "fr")]))
    await call.answer()


@router.message(FriendAdd.nick, F.text)
async def add_nick(message: Message, state: FSMContext):
    me = await db.get_user(message.from_user.id)
    lang = me["lang"]
    target = await db.get_user_by_nick(message.text.strip())
    back = kb([btn(tr(lang, "К друзьям", "To friends"), "fr")])
    if target is None:
        await message.answer(tr(lang, "Аккаунт с таким ником не найден. Попробуйте ещё раз.",
                                "No account with this nickname. Try again."))
        return
    tid = target["telegram_id"]
    await state.clear()
    if tid == me["telegram_id"]:
        await message.answer(tr(lang, "Нельзя добавить самого себя.", "You can not add yourself."), reply_markup=back)
    elif await db.are_friends(me["telegram_id"], tid):
        await message.answer(tr(lang, "Вы уже друзья.", "You are already friends."), reply_markup=back)
    elif await db.has_request(me["telegram_id"], tid):
        await message.answer(tr(lang, "Заявка уже отправлена.", "The request was already sent."), reply_markup=back)
    elif await db.has_request(tid, me["telegram_id"]):
        # he already asked us: that is a yes
        await db.make_friends(me["telegram_id"], tid)
        await message.answer(tr(lang, f"Вы теперь друзья с {target['nick']}!", f"You are now friends with {target['nick']}!"),
                             reply_markup=back)
    else:
        await db.add_request(me["telegram_id"], tid)
        await message.answer(tr(lang, f"Заявка отправлена игроку {target['nick']}.", f"Request sent to {target['nick']}."),
                             reply_markup=back)
        try:
            tl = target["lang"]
            await message.bot.send_message(tid, tr(tl, f"📨 {me['nick']} хочет добавить вас в друзья.",
                                                   f"📨 {me['nick']} wants to add you as a friend."),
                                           reply_markup=kb([btn(tr(tl, "Принять", "Accept"), f"fr:acc:{me['telegram_id']}"),
                                                            btn(tr(tl, "Отклонить", "Decline"), f"fr:dec:{me['telegram_id']}")]))
        except Exception:
            pass  # he blocked the bot or never opened the chat: the request waits in "Requests"


@router.callback_query(F.data == "fr:req")
async def requests(call: CallbackQuery):
    user = await db.get_user(call.from_user.id)
    lang = user["lang"]
    reqs = await db.incoming_requests(user["telegram_id"])
    rows = []
    for r in reqs[:20]:
        rows.append([btn(f"✅ {r['nick']}", f"fr:acc:{r['telegram_id']}"), btn("✖", f"fr:dec:{r['telegram_id']}")])
    rows.append([btn(tr(lang, "Назад", "Back"), "fr")])
    await call.message.edit_text(tr(lang, "📨 Входящие заявки (✅ принять, ✖ отклонить):", "📨 Incoming requests (✅ accept, ✖ decline):")
                                 if reqs else tr(lang, "Входящих заявок нет.", "No incoming requests."),
                                 reply_markup=kb(*rows))
    await call.answer()


@router.callback_query(F.data.startswith("fr:acc:"))
async def accept(call: CallbackQuery):
    me, other = call.from_user.id, int(call.data.split(":")[2])
    user = await db.get_user(me)
    if await db.drop_request(other, me):
        await db.make_friends(me, other)
        o = await db.get_user(other)
        await call.message.edit_text(tr(user["lang"], f"Вы теперь друзья с {o['nick']}!", f"You are now friends with {o['nick']}!"),
                                     reply_markup=kb([btn(tr(user["lang"], "К друзьям", "To friends"), "fr")]))
        try:
            await call.bot.send_message(other, tr(o["lang"], f"✅ {user['nick']} принял(а) вашу заявку в друзья.",
                                                  f"✅ {user['nick']} accepted your friend request."))
        except Exception:
            pass
    else:
        await call.answer(tr(user["lang"], "Заявка уже недействительна.", "The request is no longer valid."), show_alert=True)
    await call.answer()


@router.callback_query(F.data.startswith("fr:dec:"))
async def decline(call: CallbackQuery):
    me, other = call.from_user.id, int(call.data.split(":")[2])
    user = await db.get_user(me)
    await db.drop_request(other, me)
    await call.message.edit_text(tr(user["lang"], "Заявка отклонена.", "Request declined."),
                                 reply_markup=kb([btn(tr(user["lang"], "К друзьям", "To friends"), "fr")]))
    await call.answer()


@router.callback_query(F.data.startswith("fr:del:"))
async def remove(call: CallbackQuery):
    me, other = call.from_user.id, int(call.data.split(":")[2])
    await db.remove_friends(me, other)
    user = await db.get_user(me)
    text, markup = await render(user)
    await call.message.edit_text(text, reply_markup=markup)
    await call.answer(tr(user["lang"], "Удалён из друзей (у обоих).", "Removed (on both sides)."))
