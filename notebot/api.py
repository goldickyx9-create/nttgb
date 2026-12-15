"""The API the game talks to. Everything that matters is decided here, never inside the mod."""
import re
import time
from collections import defaultdict, deque

from fastapi import FastAPI, Header, HTTPException, Request

from . import db, releases

app = FastAPI(title="NoteVisuals API", docs_url=None, redoc_url=None)

_hits: dict[str, deque] = defaultdict(deque)


def limit(key: str, per_minute: int) -> None:
    now = time.time()
    q = _hits[key]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= per_minute:
        raise HTTPException(status_code=429, detail="slow down")
    q.append(now)


def ip(request: Request) -> str:
    # behind Cloudflare Tunnel the real address is in this header
    return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "?")


def account_info(user) -> dict:
    return {"nick": user["nick"], "beta": db.beta_active(user), "beta_until": user["beta_until"] or 0,
            "role": user["role"]}


async def auth(authorization: str, touch: bool = False):
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(status_code=401, detail="no token")
    user, reason = await db.session_user(token, touch=touch)
    if user is None:
        raise HTTPException(status_code=401, detail=reason)
    return user, token


async def auth_launcher(authorization: str, device_id: str = "", touch: bool = False):
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(status_code=401, detail="no token")
    user, reason = await db.launcher_session_user(token, device_id=device_id, touch=touch)
    if user is None:
        raise HTTPException(status_code=401, detail=reason)
    return user, token


async def auth_any(authorization: str):
    """Accepts either a game session token or a launcher session token."""
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(status_code=401, detail="no token")
    user, _ = await db.session_user(token)
    if user is not None:
        return user, token
    user, reason = await db.launcher_session_user(token)
    if user is None:
        raise HTTPException(status_code=401, detail=reason)
    return user, token


# Shared IRC chat allowed charset: Russian, English, digits, spaces, and standard symbols (max 300 chars)
_CHAT_RE = re.compile(r"^[A-Za-zА-Яа-яЁё0-9 !@#$%^&*()_+\-=\[\]{};:'\",.<>/?\\|~`№—–]+$")


@app.post("/api/login/start")
async def login_start(request: Request):
    """The game asks for a fresh 6 digit code (once per game launch)."""
    limit("start:" + ip(request), 30)
    code, ttl = await db.create_code()
    return {"code": code, "expires_in": ttl}


@app.get("/api/login/poll")
async def login_poll(code: str, request: Request):
    """The game polls until the code is activated in the bot (/login code)."""
    limit("poll:" + ip(request), 90)
    status, token = await db.poll_code(code)
    if status != "ok":
        return {"status": status}
    user, _ = await db.session_user(token)
    if user is None:
        return {"status": "invalid"}
    return {"status": "ok", "token": token, **account_info(user)}


@app.post("/api/session/ping")
async def session_ping(
    request: Request,
    nick: str = "",
    client: str = "1.21.4",
    authorization: str = Header(default=""),
):
    """Keeps the session alive (10s TTL), enforces Beta on 26.2, and keeps the player's MC nick fresh."""
    limit("ping:" + ip(request), 60)
    user, token = await auth(authorization, touch=True)
    if client.strip() == "26.2" and not db.beta_active(user):
        raise HTTPException(status_code=403, detail="beta_required")
    import re
    if nick and re.fullmatch(r"[A-Za-z0-9_]{3,16}", nick):
        _minecraft_names[user["telegram_id"]] = (token, nick, time.monotonic())
    return account_info(user)


@app.post("/api/logout")
async def logout(authorization: str = Header(default="")):
    token = authorization.removeprefix("Bearer ").strip()
    if token:
        user, _ = await db.session_user(token)
        await db.end_session(token)
        if user is not None:
            drop_user_runtime(user["telegram_id"])
    return {"ok": True}


# ---------------------------------------------------------------- launcher auth & sessions (1 per device)

@app.post("/api/launcher/login/start")
async def launcher_login_start(request: Request, device_id: str = ""):
    """Launcher asks for a fresh 6 digit code bound to its device_id."""
    limit("lstart:" + ip(request), 30)
    code, ttl = await db.create_code(kind="launcher", device_id=device_id)
    return {"code": code, "expires_in": ttl}


@app.get("/api/launcher/login/poll")
async def launcher_login_poll(code: str, request: Request):
    """Launcher polls until the code is activated in the bot (/login code)."""
    limit("lpoll:" + ip(request), 90)
    status, token = await db.poll_code(code, expected_kind="launcher")
    if status != "ok":
        return {"status": status}
    user, _ = await db.launcher_session_user(token)
    if user is None:
        return {"status": "invalid"}
    return {"status": "ok", "token": token, **account_info(user)}


@app.post("/api/launcher/session/ping")
async def launcher_session_ping(request: Request, device_id: str = "", authorization: str = Header(default="")):
    """Keeps the launcher session alive (15s TTL) and validates single-device binding."""
    limit("lping:" + ip(request), 60)
    user, _ = await auth_launcher(authorization, device_id=device_id, touch=True)
    return account_info(user)


@app.post("/api/launcher/logout")
async def launcher_logout(authorization: str = Header(default="")):
    token = authorization.removeprefix("Bearer ").strip()
    if token:
        await db.end_launcher_session(token)
    return {"ok": True}


@app.post("/api/launcher/game-session")
async def launcher_game_session(
    request: Request,
    device_id: str = "",
    client_version: str = "1.21.4",
    authorization: str = Header(default=""),
):
    """Mints a live game session directly from an active launcher session so the game auto-logs in."""
    limit("lgamesess:" + ip(request), 30)
    user, _ = await auth_launcher(authorization, device_id=device_id, touch=True)
    if client_version.strip() == "26.2" and not db.beta_active(user):
        raise HTTPException(status_code=403, detail="beta_required")
    status, game_token = await db.create_game_session_for_user(user["telegram_id"])
    if status == "already_active":
        raise HTTPException(status_code=409, detail="already_active")
    return {"status": "ok", "token": game_token, **account_info(user)}


@app.get("/api/version")
async def version():
    meta = releases.load()
    return {"version": meta["version"] if meta else ""}


@app.get("/api/friends")
async def friends(authorization: str = Header(default="")):
    user, _ = await auth_any(authorization)
    return {"friends": [f["nick"] for f in await db.list_friends(user["telegram_id"])]}


@app.get("/api/friends/state")
async def friends_state(authorization: str = Header(default="")):
    """Full friends list with online status + incoming friend requests for Launcher & Game."""
    user, _ = await auth_any(authorization)
    uid = user["telegram_id"]
    online_rows = await db.online_friends(uid)
    online_ids = {r["telegram_id"] for r in online_rows}
    all_friends = await db.list_friends(uid)
    items = []
    for f in all_friends:
        fid = f["telegram_id"]
        is_on = fid in online_ids
        entry = _minecraft_names.get(fid)
        mc_nick = entry[1] if (is_on and entry and entry[1]) else ""
        items.append({"nick": f["nick"], "online": is_on, "mc_nick": mc_nick})
    reqs = [r["nick"] for r in await db.incoming_requests(uid)]
    return {"friends": items, "requests": reqs}


@app.post("/api/friends/request")
async def friends_request(request: Request, nick: str = "", authorization: str = Header(default="")):
    limit("fadd:" + ip(request), 20)
    user, _ = await auth_any(authorization)
    target_nick = nick.strip()
    if not target_nick or len(target_nick) > 32:
        raise HTTPException(status_code=400, detail="Укажи корректный ник")
    other = await db.get_user_by_nick(target_nick)
    if other is None:
        raise HTTPException(status_code=404, detail="Пользователь с таким ником не найден")
    uid, oid = user["telegram_id"], other["telegram_id"]
    if uid == oid:
        raise HTTPException(status_code=400, detail="Нельзя добавить самого себя")
    if await db.are_friends(uid, oid):
        return {"ok": True, "status": "already_friends", "message": f"{other['nick']} уже в друзьях"}
    if await db.has_request(oid, uid):
        await db.make_friends(uid, oid)
        return {"ok": True, "status": "accepted", "message": f"{other['nick']} добавлен в друзья!"}
    if await db.has_request(uid, oid):
        return {"ok": True, "status": "already_sent", "message": "Заявка уже отправлена"}
    await db.add_request(uid, oid)
    return {"ok": True, "status": "sent", "message": f"Заявка отправлена игроку {other['nick']}"}


@app.post("/api/friends/accept")
async def friends_accept(nick: str = "", authorization: str = Header(default="")):
    user, _ = await auth_any(authorization)
    other = await db.get_user_by_nick(nick.strip())
    if other is None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    if not await db.has_request(other["telegram_id"], user["telegram_id"]):
        raise HTTPException(status_code=404, detail="Заявка не найдена")
    await db.make_friends(user["telegram_id"], other["telegram_id"])
    return {"ok": True, "message": f"{other['nick']} теперь в друзьях"}


@app.post("/api/friends/decline")
async def friends_decline(nick: str = "", authorization: str = Header(default="")):
    user, _ = await auth_any(authorization)
    other = await db.get_user_by_nick(nick.strip())
    if other is None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    await db.drop_request(other["telegram_id"], user["telegram_id"])
    return {"ok": True, "message": "Заявка отклонена"}


@app.post("/api/friends/remove")
async def friends_remove(nick: str = "", authorization: str = Header(default="")):
    user, _ = await auth_any(authorization)
    other = await db.get_user_by_nick(nick.strip())
    if other is None:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    await db.remove_friends(user["telegram_id"], other["telegram_id"])
    return {"ok": True, "message": f"{other['nick']} удалён из друзей"}


@app.get("/api/cloud/configs")
async def cloud_configs(authorization: str = Header(default="")):
    user, _ = await auth(authorization)
    return {"configs": await db.cloud_configs_for(user)}


# Shared authenticated chat. A bounded history is kept until the bot restarts.
_chat_messages = deque(maxlen=200)
_chat_id = 0
_chat_sent = {}


@app.get("/api/chat/poll")
async def chat_poll(after: int = 0, authorization: str = Header(default="")):
    await auth_any(authorization)
    return {"messages": [m for m in _chat_messages if m["id"] > after]}


@app.post("/api/chat/send")
async def chat_send(text: str, authorization: str = Header(default="")):
    global _chat_id
    user, _ = await auth_any(authorization)
    text = text.strip()
    if not text or len(text) > 300 or not _CHAT_RE.fullmatch(text):
        raise HTTPException(
            status_code=400,
            detail="Допустимы только RU/EN буквы, цифры и символы (макс. 300)",
        )
    now = time.monotonic()
    uid = user["telegram_id"]
    if now - _chat_sent.get(uid, -10) < 2:
        raise HTTPException(status_code=429, detail="slow down")
    for key, sent in list(_chat_sent.items()):
        if now - sent > 60:
            del _chat_sent[key]
    _chat_sent[uid] = now
    _chat_id += 1
    message = {"id": _chat_id, "nick": user["nick"], "text": text}
    _chat_messages.append(message)
    return {"ok": True, "id": _chat_id}


# Minecraft names are session-bound and disappear on restart or session expiry.
_minecraft_names = {}


@app.get("/api/friends/online")
async def friends_online(nick: str = "", authorization: str = Header(default="")):
    user, token = await auth(authorization)
    import re
    if nick and not re.fullmatch(r"[A-Za-z0-9_]{3,16}", nick):
        raise HTTPException(status_code=400, detail="invalid nickname")
    now = time.monotonic()
    for key, value in list(_minecraft_names.items()):
        if now - value[2] > db.SESSION_TIMEOUT:
            del _minecraft_names[key]
    _minecraft_names[user["telegram_id"]] = (token, nick, now)
    result = []
    details = []
    for friend in await db.online_friends(user["telegram_id"]):
        entry = _minecraft_names.get(friend["telegram_id"])
        mc_name = ""
        if entry is not None and entry[1]:
            active, _ = await db.session_user(entry[0])
            if active is not None:
                mc_name = entry[1]
                if mc_name.lower() != nick.lower():
                    result.append(mc_name)
        details.append({"bot_nick": friend["nick"], "mc_nick": mc_name})
    return {"friends": result, "online_details": details}


# Live cosmetics synced per active session (disappear on logout, expiry or bot restart).
_cosmetics: dict[int, tuple[str, str, dict, float]] = {}


def drop_user_runtime(telegram_id: int) -> None:
    """Clears cached MC nick and cosmetics immediately when a user logs out or ends session."""
    _minecraft_names.pop(telegram_id, None)
    _cosmetics.pop(telegram_id, None)


def _clamp(v: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, v))


@app.post("/api/cosmetics/set")
async def cosmetics_set(
    nick: str = "",
    wings: int = -1,
    hat: int = -1,
    mask: int = -1,
    cape: int = 0,
    chinahat: int = 0,
    pet: int = -1,
    theme: int = 0,
    authorization: str = Header(default=""),
):
    """Stores the caller's active cosmetics loadout for their current Minecraft nickname."""
    user, token = await auth(authorization, touch=True)
    import re
    if not nick or not re.fullmatch(r"[A-Za-z0-9_]{3,16}", nick):
        raise HTTPException(status_code=400, detail="invalid nickname")
    now = time.monotonic()
    ttl = max(db.SESSION_TIMEOUT + 5, 15)
    for key, value in list(_cosmetics.items()):
        if now - value[3] > ttl:
            del _cosmetics[key]
    loadout = {
        "wings": _clamp(wings, -1, 10),
        "hat": _clamp(hat, -1, 10),
        "mask": _clamp(mask, -1, 10),
        "cape": bool(cape),
        "chinahat": bool(chinahat),
        "pet": _clamp(pet, -1, 10),
        "theme": _clamp(theme, 0, 30),
    }
    _minecraft_names[user["telegram_id"]] = (token, nick, now)
    _cosmetics[user["telegram_id"]] = (token, nick, loadout, now)
    return {"ok": True}


@app.get("/api/cosmetics/all")
@app.get("/api/cosmetics/friends")
async def cosmetics_all(authorization: str = Header(default="")):
    """Returns active cosmetics of ALL online NoteVisuals users (excluding offline users)."""
    user, _ = await auth(authorization)
    now = time.monotonic()
    ttl = max(db.SESSION_TIMEOUT + 5, 15)
    result = {}
    for uid, entry in list(_cosmetics.items()):
        if uid == user["telegram_id"]:
            continue
        if not entry[1] or now - entry[3] > ttl:
            _cosmetics.pop(uid, None)
            continue
        active, _ = await db.session_user(entry[0])
        if active is not None:
            result[entry[1]] = entry[2]
        else:
            _cosmetics.pop(uid, None)
    return {"cosmetics": result}
