"""The API the game talks to. Everything that matters is decided here, never inside the mod."""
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
async def session_ping(request: Request, authorization: str = Header(default="")):
    """Keeps the session alive and returns the current account state (Beta can start / end meanwhile)."""
    limit("ping:" + ip(request), 30)
    user, _ = await auth(authorization, touch=True)
    return account_info(user)


@app.post("/api/logout")
async def logout(authorization: str = Header(default="")):
    token = authorization.removeprefix("Bearer ").strip()
    if token:
        await db.end_session(token)
    return {"ok": True}


@app.get("/api/version")
async def version():
    meta = releases.load()
    return {"version": meta["version"] if meta else ""}


@app.get("/api/friends")
async def friends(authorization: str = Header(default="")):
    user, _ = await auth(authorization)
    return {"friends": [f["nick"] for f in await db.list_friends(user["telegram_id"])]}


@app.get("/api/cloud/configs")
async def cloud_configs(authorization: str = Header(default="")):
    user, _ = await auth(authorization)
    return {"configs": await db.cloud_configs_for(user)}
