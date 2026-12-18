"""SQLite storage. One file, everything about accounts lives here."""
import json
import secrets
import time

import aiosqlite

from . import gh_sync
from .config import (BETA_GRANT_DAYS, CODE_TTL_SECONDS, DB_PATH, FOREVER,
                     OWNER_IDS, SESSION_TIMEOUT)

ROLE_USER, ROLE_ADMIN, ROLE_OWNER = 0, 1, 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    telegram_id INTEGER PRIMARY KEY,
    nick        TEXT NOT NULL UNIQUE COLLATE NOCASE,
    lang        TEXT NOT NULL DEFAULT 'en',
    beta_until  INTEGER,
    created_at  INTEGER NOT NULL,
    role        INTEGER NOT NULL DEFAULT 0,
    banned_until INTEGER
);
CREATE TABLE IF NOT EXISTS login_codes (
    code        TEXT PRIMARY KEY,
    created_at  INTEGER NOT NULL,
    expires_at  INTEGER NOT NULL,
    telegram_id INTEGER,
    token       TEXT,
    delivered   INTEGER NOT NULL DEFAULT 0,
    kind        TEXT NOT NULL DEFAULT 'game',
    device_id   TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS sessions (
    token       TEXT PRIMARY KEY,
    telegram_id INTEGER NOT NULL,
    created_at  INTEGER NOT NULL,
    last_seen   INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS launcher_sessions (
    token       TEXT PRIMARY KEY,
    telegram_id INTEGER NOT NULL,
    device_id   TEXT NOT NULL DEFAULT '',
    created_at  INTEGER NOT NULL,
    last_seen   INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS friends (
    user_id     INTEGER NOT NULL,
    friend_id   INTEGER NOT NULL,
    PRIMARY KEY (user_id, friend_id)
);
CREATE TABLE IF NOT EXISTS friend_requests (
    from_id     INTEGER NOT NULL,
    to_id       INTEGER NOT NULL,
    created_at  INTEGER NOT NULL,
    PRIMARY KEY (from_id, to_id)
);
CREATE TABLE IF NOT EXISTS cloud_configs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    scope       TEXT NOT NULL,            -- 'all' | 'beta' | 'user'
    target_id   INTEGER,                  -- telegram id for scope 'user'
    data        TEXT NOT NULL,            -- the config json
    uploaded_by INTEGER NOT NULL,
    created_at  INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS purchases (
    telegram_id INTEGER NOT NULL,
    item        TEXT NOT NULL,
    bought_at   INTEGER NOT NULL,
    PRIMARY KEY (telegram_id, item)
);
CREATE TABLE IF NOT EXISTS beta_keys (
    key_code    TEXT PRIMARY KEY,
    days        INTEGER NOT NULL,         -- >0 = days, 0 = forever
    max_uses    INTEGER NOT NULL DEFAULT 1,
    used_count  INTEGER NOT NULL DEFAULT 0,
    created_by  INTEGER NOT NULL,
    created_at  INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS beta_key_uses (
    key_code    TEXT NOT NULL,
    telegram_id INTEGER NOT NULL,
    used_at     INTEGER NOT NULL,
    PRIMARY KEY (key_code, telegram_id)
);
"""


async def _add_column(db, table: str, col: str, ddl: str) -> None:
    cur = await db.execute(f"PRAGMA table_info({table})")
    if col not in [r[1] for r in await cur.fetchall()]:
        await db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")


async def init() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript(SCHEMA)
        # databases created by the first version get the new columns
        await _add_column(db, "users", "role", "INTEGER NOT NULL DEFAULT 0")
        await _add_column(db, "users", "banned_until", "INTEGER")
        await _add_column(db, "sessions", "last_seen", "INTEGER NOT NULL DEFAULT 0")
        await _add_column(db, "login_codes", "kind", "TEXT NOT NULL DEFAULT 'game'")
        await _add_column(db, "login_codes", "device_id", "TEXT NOT NULL DEFAULT ''")
        for oid in OWNER_IDS:
            await db.execute("UPDATE users SET role = ?, beta_until = ?, banned_until = NULL WHERE telegram_id = ?",
                             (ROLE_OWNER, FOREVER, oid))
        await db.commit()


def _now() -> int:
    return int(time.time())


# ---------------------------------------------------------------- users

async def get_user(telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM users WHERE telegram_id = ?", (telegram_id,))
        return await cur.fetchone()


async def get_user_by_nick(nick: str):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM users WHERE nick = ?", (nick,))
        return await cur.fetchone()


async def nick_taken(nick: str) -> bool:
    return await get_user_by_nick(nick) is not None


async def create_user(telegram_id: int, nick: str, lang: str) -> bool:
    owner = telegram_id in OWNER_IDS
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute(
                "INSERT INTO users (telegram_id, nick, lang, created_at, role, beta_until) VALUES (?, ?, ?, ?, ?, ?)",
                (telegram_id, nick, lang, _now(), ROLE_OWNER if owner else ROLE_USER, FOREVER if owner else None))
            await db.commit()
        gh_sync.mark_dirty()
        return True
    except aiosqlite.IntegrityError:
        return False


async def set_lang(telegram_id: int, lang: str) -> None:
    lang = "ru" if lang == "ru" else "en"
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET lang = ? WHERE telegram_id = ?", (lang, telegram_id))
        await db.commit()
    gh_sync.mark_dirty()


def is_banned(row) -> bool:
    return bool(row and row["banned_until"] and row["banned_until"] > time.time())


def beta_active(row) -> bool:
    return bool(row and row["beta_until"] and row["beta_until"] > time.time())


async def list_users(offset: int, limit: int, query: str | None = None):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        where, args = ("WHERE nick LIKE ?", (f"%{query}%",)) if query else ("", ())
        cur = await db.execute(f"SELECT COUNT(*) FROM users {where}", args)
        total = (await cur.fetchone())[0]
        cur = await db.execute(f"SELECT * FROM users {where} ORDER BY created_at DESC LIMIT ? OFFSET ?",
                               args + (limit, offset))
        return await cur.fetchall(), total


async def ban(telegram_id: int, days: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET banned_until = ? WHERE telegram_id = ?", (_now() + days * 86400, telegram_id))
        await db.execute("DELETE FROM sessions WHERE telegram_id = ?", (telegram_id,))   # kicked out of the game
        await db.execute("DELETE FROM launcher_sessions WHERE telegram_id = ?", (telegram_id,))  # kicked out of launcher
        await db.commit()
    gh_sync.mark_dirty()


async def unban(telegram_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET banned_until = NULL WHERE telegram_id = ?", (telegram_id,))
        await db.commit()
    gh_sync.mark_dirty()


async def give_beta(telegram_id: int, days: int | None = None, forever: bool = False) -> int:
    """Grants Beta for `days` (default BETA_GRANT_DAYS) or forever (days == 0 or forever=True).
    Adds onto the current active subscription when it is not already forever. Returns new beta_until."""
    row = await get_user(telegram_id)
    if not row:
        return 0
    cur_end = row["beta_until"] or 0
    if cur_end >= FOREVER:
        return FOREVER
    if forever or (days is not None and days <= 0):
        new_end = FOREVER
    else:
        grant_days = BETA_GRANT_DAYS if days is None else days
        start = max(_now(), cur_end)
        new_end = start + grant_days * 86400
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET beta_until = ? WHERE telegram_id = ?", (new_end, telegram_id))
        await db.commit()
    gh_sync.mark_dirty()
    return new_end


# ---------------------------------------------------------------- beta keys

_KEY_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _gen_key_code() -> str:
    def chunk() -> str:
        return "".join(secrets.choice(_KEY_ALPHABET) for _ in range(4))
    return f"NV-{chunk()}-{chunk()}-{chunk()}"


async def create_beta_keys(days: int, max_uses: int, count: int, created_by: int) -> list[str]:
    """Creates `count` unique Beta keys. days == 0 means forever."""
    now = _now()
    days = max(0, int(days))
    max_uses = max(1, min(10000, int(max_uses)))
    count = max(1, min(100, int(count)))
    created: list[str] = []
    async with aiosqlite.connect(DB_PATH) as db:
        for _ in range(count):
            for _attempt in range(30):
                code = _gen_key_code()
                cur = await db.execute("SELECT 1 FROM beta_keys WHERE key_code = ?", (code,))
                if await cur.fetchone() is None:
                    await db.execute(
                        "INSERT INTO beta_keys (key_code, days, max_uses, used_count, created_by, created_at) "
                        "VALUES (?, ?, ?, 0, ?, ?)",
                        (code, days, max_uses, created_by, now))
                    created.append(code)
                    break
        await db.commit()
    gh_sync.mark_dirty()
    return created


async def list_beta_keys(limit: int = 30):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM beta_keys ORDER BY created_at DESC LIMIT ?", (limit,))
        return await cur.fetchall()


async def delete_beta_key(key_code: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM beta_key_uses WHERE key_code = ?", (key_code,))
        await db.execute("DELETE FROM beta_keys WHERE key_code = ?", (key_code,))
        await db.commit()
    gh_sync.mark_dirty()


async def redeem_beta_key(key_code: str, telegram_id: int) -> tuple[str, int, int]:
    """Activates a Beta key for telegram_id. Sums onto active Beta if present.
    Returns (status, days, new_beta_until):
      status in ('ok', 'invalid', 'exhausted', 'already_used', 'already_forever', 'banned')
      days == 0 means forever."""
    code = (key_code or "").strip().upper()
    if not code:
        return "invalid", 0, 0
    now = _now()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM users WHERE telegram_id = ?", (telegram_id,))
        user = await cur.fetchone()
        if user is None:
            return "invalid", 0, 0
        if is_banned(user):
            return "banned", 0, 0
        cur = await db.execute("SELECT * FROM beta_keys WHERE key_code = ?", (code,))
        k = await cur.fetchone()
        if k is None:
            return "invalid", 0, 0
        if k["used_count"] >= k["max_uses"]:
            return "exhausted", 0, 0
        cur = await db.execute(
            "SELECT 1 FROM beta_key_uses WHERE key_code = ? AND telegram_id = ?", (code, telegram_id))
        if await cur.fetchone() is not None:
            return "already_used", 0, 0
        cur_end = user["beta_until"] or 0
        if cur_end >= FOREVER:
            return "already_forever", 0, FOREVER

        days = int(k["days"])
        if days <= 0:
            new_end = FOREVER
        else:
            start = max(now, cur_end)
            new_end = start + days * 86400

        await db.execute(
            "UPDATE beta_keys SET used_count = used_count + 1 WHERE key_code = ?", (code,))
        await db.execute(
            "INSERT INTO beta_key_uses (key_code, telegram_id, used_at) VALUES (?, ?, ?)",
            (code, telegram_id, now))
        await db.execute(
            "UPDATE users SET beta_until = ? WHERE telegram_id = ?", (new_end, telegram_id))
        await db.commit()
    gh_sync.mark_dirty()
    return "ok", days, new_end


async def take_beta(telegram_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET beta_until = NULL WHERE telegram_id = ?", (telegram_id,))
        await db.commit()
    gh_sync.mark_dirty()


async def set_role(telegram_id: int, role: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET role = ? WHERE telegram_id = ?", (role, telegram_id))
        await db.commit()
    gh_sync.mark_dirty()


# ---------------------------------------------------------------- friends

async def list_friends(telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT u.* FROM friends f JOIN users u ON u.telegram_id = f.friend_id WHERE f.user_id = ? ORDER BY u.nick",
            (telegram_id,))
        return await cur.fetchall()


async def are_friends(a: int, b: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT 1 FROM friends WHERE user_id = ? AND friend_id = ?", (a, b))
        return await cur.fetchone() is not None


async def has_request(from_id: int, to_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT 1 FROM friend_requests WHERE from_id = ? AND to_id = ?", (from_id, to_id))
        return await cur.fetchone() is not None


async def add_request(from_id: int, to_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR IGNORE INTO friend_requests (from_id, to_id, created_at) VALUES (?, ?, ?)",
                         (from_id, to_id, _now()))
        await db.commit()


async def incoming_requests(to_id: int):
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT u.* FROM friend_requests r JOIN users u ON u.telegram_id = r.from_id WHERE r.to_id = ? "
            "ORDER BY r.created_at", (to_id,))
        return await cur.fetchall()


async def drop_request(from_id: int, to_id: int) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("DELETE FROM friend_requests WHERE from_id = ? AND to_id = ?", (from_id, to_id))
        await db.commit()
        return cur.rowcount > 0


async def make_friends(a: int, b: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR IGNORE INTO friends (user_id, friend_id) VALUES (?, ?)", (a, b))
        await db.execute("INSERT OR IGNORE INTO friends (user_id, friend_id) VALUES (?, ?)", (b, a))
        await db.execute("DELETE FROM friend_requests WHERE (from_id = ? AND to_id = ?) OR (from_id = ? AND to_id = ?)",
                         (a, b, b, a))
        await db.commit()
    gh_sync.mark_dirty()


async def remove_friends(a: int, b: int) -> None:
    """Removing a friend removes it on both sides."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM friends WHERE (user_id = ? AND friend_id = ?) OR (user_id = ? AND friend_id = ?)",
                         (a, b, b, a))
        await db.commit()
    gh_sync.mark_dirty()


# ---------------------------------------------------------------- cloud configs

async def add_cloud_config(name: str, scope: str, target_id: int | None, data: str, uploaded_by: int) -> int:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "INSERT INTO cloud_configs (name, scope, target_id, data, uploaded_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (name, scope, target_id, data, uploaded_by, _now()))
        await db.commit()
        cid = cur.lastrowid
    gh_sync.mark_dirty()
    return cid


async def list_cloud_configs():
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT c.id, c.name, c.scope, c.target_id, u.nick AS target_nick FROM cloud_configs c "
            "LEFT JOIN users u ON u.telegram_id = c.target_id ORDER BY c.id DESC LIMIT 40")
        return await cur.fetchall()


async def delete_cloud_config(config_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM cloud_configs WHERE id = ?", (config_id,))
        await db.commit()
    gh_sync.mark_dirty()


async def cloud_configs_for(user_row) -> list[dict]:
    """Everything this user may see: configs for all, for Beta (only with an active Beta) and personal ones."""
    beta = beta_active(user_row)
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT name, data FROM cloud_configs WHERE scope = 'all' OR (scope = 'beta' AND ?) "
            "OR (scope = 'user' AND target_id = ?) ORDER BY id", (1 if beta else 0, user_row["telegram_id"]))
        return [{"name": r["name"], "data": r["data"]} for r in await cur.fetchall()]


# ---------------------------------------------------------------- login codes

async def create_code(kind: str = "game", device_id: str = "") -> tuple[str, int]:
    """New random 6 digit code made by the server. kind is 'game' or 'launcher'."""
    now = _now()
    kind = "launcher" if kind == "launcher" else "game"
    device_id = (device_id or "").strip()[:64]
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM login_codes WHERE expires_at < ?", (now - 3600,))
        for _ in range(30):
            code = f"{secrets.randbelow(1_000_000):06d}"
            cur = await db.execute("SELECT 1 FROM login_codes WHERE code = ?", (code,))
            if await cur.fetchone() is None:
                await db.execute(
                    "INSERT INTO login_codes (code, created_at, expires_at, kind, device_id) VALUES (?, ?, ?, ?, ?)",
                    (code, now, now + CODE_TTL_SECONDS, kind, device_id))
                await db.commit()
                return code, CODE_TTL_SECONDS
    raise RuntimeError("could not create a code")


async def activate_code(code: str, telegram_id: int) -> tuple[str, str]:
    """Called by the bot (/login code). Returns (status, kind) where kind is 'game' or 'launcher'."""
    now = _now()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM users WHERE telegram_id = ?", (telegram_id,))
        user = await cur.fetchone()
        if is_banned(user):
            return "banned", "game"
        cur = await db.execute("SELECT * FROM login_codes WHERE code = ?", (code,))
        row = await cur.fetchone()
        if row is None or row["telegram_id"] is not None:
            return "invalid", "game"
        kind = row["kind"] if "kind" in row.keys() and row["kind"] else "game"
        if row["expires_at"] < now:
            return "expired", kind
        if kind == "launcher":
            # Persistent launcher session: stays active until explicit logout in launcher or bot
            cur = await db.execute("SELECT 1 FROM launcher_sessions WHERE telegram_id = ?", (telegram_id,))
            if await cur.fetchone() is not None:
                await db.commit()
                return "already_active", "launcher"
            token = secrets.token_urlsafe(32)
            device_id = row["device_id"] if "device_id" in row.keys() and row["device_id"] else ""
            await db.execute(
                "INSERT INTO launcher_sessions (token, telegram_id, device_id, created_at, last_seen) VALUES (?, ?, ?, ?, ?)",
                (token, telegram_id, device_id, now, now))
        else:
            await db.execute("DELETE FROM sessions WHERE telegram_id = ? AND last_seen < ?",
                             (telegram_id, now - SESSION_TIMEOUT))
            cur = await db.execute("SELECT 1 FROM sessions WHERE telegram_id = ?", (telegram_id,))
            if await cur.fetchone() is not None:
                await db.commit()
                return "already_active", "game"
            token = secrets.token_urlsafe(32)
            await db.execute("INSERT INTO sessions (token, telegram_id, created_at, last_seen) VALUES (?, ?, ?, ?)",
                             (token, telegram_id, now, now))
        await db.execute("UPDATE login_codes SET telegram_id = ?, token = ? WHERE code = ?", (telegram_id, token, code))
        await db.commit()
        return "ok", kind


async def poll_code(code: str, expected_kind: str = "game"):
    """Called by the game or launcher. Returns (status, token). The token is handed over exactly once."""
    now = _now()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM login_codes WHERE code = ?", (code,))
        row = await cur.fetchone()
        if row is None:
            return "invalid", None
        kind = row["kind"] if "kind" in row.keys() and row["kind"] else "game"
        if kind != expected_kind:
            return "invalid", None
        if row["token"] is None:
            return ("expired", None) if row["expires_at"] < now else ("pending", None)
        if row["delivered"]:
            return "used", None
        await db.execute("UPDATE login_codes SET delivered = 1 WHERE code = ?", (code,))
        await db.commit()
        return "ok", row["token"]


# ---------------------------------------------------------------- sessions

async def session_user(token: str, touch: bool = False):
    """Returns (user_row | None, reason). A session lives while the game keeps pinging."""
    now = _now()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM sessions WHERE token = ?", (token,))
        s = await cur.fetchone()
        if s is None:
            return None, "no_session"
        if now - s["last_seen"] > SESSION_TIMEOUT:
            await db.execute("DELETE FROM sessions WHERE token = ?", (token,))
            await db.commit()
            return None, "timeout"
        cur = await db.execute("SELECT * FROM users WHERE telegram_id = ?", (s["telegram_id"],))
        user = await cur.fetchone()
        if user is None or is_banned(user):
            await db.execute("DELETE FROM sessions WHERE token = ?", (token,))
            await db.commit()
            return None, "banned"
        if touch:
            await db.execute("UPDATE sessions SET last_seen = ? WHERE token = ?", (now, token))
            await db.commit()
        return user, "ok"


async def end_session(token: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM sessions WHERE token = ?", (token,))
        await db.commit()


async def has_active_session(telegram_id: int) -> bool:
    """True when this account currently has a live (non-expired) game session."""
    now = _now()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM sessions WHERE telegram_id = ? AND last_seen < ?",
                         (telegram_id, now - SESSION_TIMEOUT))
        cur = await db.execute("SELECT 1 FROM sessions WHERE telegram_id = ?", (telegram_id,))
        alive = await cur.fetchone() is not None
        await db.commit()
        return alive


async def end_user_sessions(telegram_id: int) -> bool:
    """Force-ends all active game sessions for this Telegram user (kicks them in-game on next ping)."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("DELETE FROM sessions WHERE telegram_id = ?", (telegram_id,))
        await db.commit()
        return cur.rowcount > 0


# ---------------------------------------------------------------- launcher sessions (1 per device/account)

async def launcher_session_user(token: str, device_id: str = "", touch: bool = False):
    """Returns (user_row | None, reason). Persistent across restarts; ends only on logout, bot kick, or ban."""
    now = _now()
    device_id = (device_id or "").strip()[:64]
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute("SELECT * FROM launcher_sessions WHERE token = ?", (token,))
        s = await cur.fetchone()
        if s is None:
            return None, "no_session"
        if s["device_id"] and device_id and s["device_id"] != device_id:
            return None, "wrong_device"
        cur = await db.execute("SELECT * FROM users WHERE telegram_id = ?", (s["telegram_id"],))
        user = await cur.fetchone()
        if user is None or is_banned(user):
            await db.execute("DELETE FROM launcher_sessions WHERE token = ?", (token,))
            await db.commit()
            return None, "banned"
        if touch:
            await db.execute("UPDATE launcher_sessions SET last_seen = ? WHERE token = ?", (now, token))
            await db.commit()
        return user, "ok"


async def end_launcher_session(token: str) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM launcher_sessions WHERE token = ?", (token,))
        await db.commit()


async def has_active_launcher_session(telegram_id: int) -> bool:
    """True when this account currently has an active launcher session."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT 1 FROM launcher_sessions WHERE telegram_id = ?", (telegram_id,))
        return await cur.fetchone() is not None


async def end_user_launcher_sessions(telegram_id: int) -> bool:
    """Force-ends all active launcher sessions for this Telegram user."""
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("DELETE FROM launcher_sessions WHERE telegram_id = ?", (telegram_id,))
        await db.commit()
        return cur.rowcount > 0


async def create_game_session_for_user(telegram_id: int) -> tuple[str, str | None]:
    """Creates a fresh game session directly for an authenticated launcher user (enforces max 1 game session).
    Gives a 90s startup grace window while Minecraft & mods load; first ping resets last_seen to now."""
    now = _now()
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM sessions WHERE telegram_id = ? AND last_seen < ?",
                         (telegram_id, now - SESSION_TIMEOUT))
        cur = await db.execute("SELECT 1 FROM sessions WHERE telegram_id = ?", (telegram_id,))
        if await cur.fetchone() is not None:
            await db.commit()
            return "already_active", None
        token = secrets.token_urlsafe(32)
        await db.execute("INSERT INTO sessions (token, telegram_id, created_at, last_seen) VALUES (?, ?, ?, ?)",
                         (token, telegram_id, now, now + 90))
        await db.commit()
        return "ok", token


async def online_friends(telegram_id: int):
    async with aiosqlite.connect(DB_PATH) as conn:
        conn.row_factory = aiosqlite.Row
        cur = await conn.execute(
            "SELECT DISTINCT u.* FROM friends f JOIN users u ON u.telegram_id = f.friend_id "
            "JOIN sessions s ON s.telegram_id = u.telegram_id "
            "WHERE f.user_id = ? AND s.last_seen >= ? ORDER BY u.nick",
            (telegram_id, _now() - SESSION_TIMEOUT))
        return [row for row in await cur.fetchall() if not is_banned(row)]
