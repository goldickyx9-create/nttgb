"""Automatic GitHub backup & startup restore for notevisuals.db (users, friends, beta, cloud_configs)."""
import asyncio
import base64
import logging
import os
import shutil
import sqlite3
import tempfile
import time

import aiohttp

from . import config

log = logging.getLogger("notebot.gh_sync")

_dirty = False
_last_push = 0.0


def mark_dirty() -> None:
    """Marks the database as changed so the background loop pushes a fresh snapshot shortly."""
    global _dirty
    _dirty = True


def _db_stats(path: str) -> tuple[int, int]:
    """Returns (users_count, cloud_configs_count) for a SQLite file, or (-1, -1) if invalid/missing."""
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        return -1, -1
    try:
        con = sqlite3.connect(path)
        try:
            u = int(con.execute("SELECT COUNT(*) FROM users").fetchone()[0])
            try:
                c = int(con.execute("SELECT COUNT(*) FROM cloud_configs").fetchone()[0])
            except sqlite3.Error:
                c = 0
            return u, c
        finally:
            con.close()
    except Exception:
        return -1, -1


def _snapshot_bytes() -> tuple[bytes, int, int]:
    """Takes a consistent SQLite snapshot and returns (raw_bytes, users_count, configs_count)."""
    tmp = tempfile.NamedTemporaryFile(prefix="nv_gh_", suffix=".db", delete=False)
    tmp.close()
    try:
        src = sqlite3.connect(config.DB_PATH)
        dst = sqlite3.connect(tmp.name)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        u, c = _db_stats(tmp.name)
        with open(tmp.name, "rb") as f:
            return f.read(), u, c
    finally:
        try:
            os.remove(tmp.name)
        except OSError:
            pass


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"token {config.GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
    }


def _api_url() -> str:
    return f"https://api.github.com/repos/{config.GITHUB_DB_REPO}/contents/{config.GITHUB_DB_FILE}"


async def restore_from_github() -> bool:
    """Called on startup before db.init(). Restores notevisuals.db from GitHub if local DB is missing or emptier."""
    if not config.GITHUB_TOKEN or not config.GITHUB_DB_REPO:
        return False
    try:
        async with aiohttp.ClientSession(headers=_headers()) as session:
            async with session.get(_api_url(), timeout=aiohttp.ClientTimeout(total=15)) as r:
                if r.status != 200:
                    return False
                data = await r.json()
                raw_b64 = data.get("content", "")
                if not raw_b64 and data.get("download_url"):
                    async with session.get(data["download_url"], timeout=aiohttp.ClientTimeout(total=20)) as dr:
                        if dr.status != 200:
                            return False
                        content = await dr.read()
                else:
                    content = base64.b64decode(raw_b64)

        tmp = tempfile.NamedTemporaryFile(prefix="nv_gh_dl_", suffix=".db", delete=False)
        tmp.close()
        try:
            with open(tmp.name, "wb") as f:
                f.write(content)
            gh_u, gh_c = _db_stats(tmp.name)
            if gh_u < 0:
                return False
            loc_u, loc_c = _db_stats(config.DB_PATH)
            # Restore if local is missing/invalid, or if GitHub has more users/configs than local
            if loc_u < 0 or (gh_u > loc_u) or (gh_u == loc_u and gh_c > loc_c):
                parent = os.path.dirname(config.DB_PATH)
                if parent:
                    os.makedirs(parent, exist_ok=True)
                shutil.copy2(tmp.name, config.DB_PATH)
                log.info("Restored DB from GitHub (%s): users=%d, cloud_configs=%d", config.GITHUB_DB_REPO, gh_u, gh_c)
                return True
            return False
        finally:
            try:
                os.remove(tmp.name)
            except OSError:
                pass
    except Exception as e:
        log.warning("GitHub DB restore failed: %s", e)
        return False


async def push_to_github(reason: str = "auto") -> bool:
    """Uploads a consistent snapshot of notevisuals.db to GitHub, overwriting the previous copy."""
    global _dirty, _last_push
    if not config.GITHUB_TOKEN or not config.GITHUB_DB_REPO or not os.path.exists(config.DB_PATH):
        return False
    try:
        raw, u_cnt, c_cnt = await asyncio.to_thread(_snapshot_bytes)
        if u_cnt <= 0 and c_cnt <= 0:
            # Never overwrite a valid remote DB with an empty one
            _dirty = False
            return False

        async with aiohttp.ClientSession(headers=_headers()) as session:
            sha = None
            async with session.get(_api_url(), timeout=aiohttp.ClientTimeout(total=12)) as r:
                if r.status == 200:
                    sha = (await r.json()).get("sha")

            payload = {
                "message": f"Sync DB ({reason}): {u_cnt} users, {c_cnt} cloud configs",
                "content": base64.b64encode(raw).decode("ascii"),
            }
            if sha:
                payload["sha"] = sha

            async with session.put(_api_url(), json=payload, timeout=aiohttp.ClientTimeout(total=20)) as pr:
                if pr.status in (200, 201):
                    _dirty = False
                    _last_push = time.monotonic()
                    log.info("Synced DB to GitHub (%s): users=%d, configs=%d", reason, u_cnt, c_cnt)
                    return True
                log.warning("GitHub DB push HTTP %s", pr.status)
                return False
    except Exception as e:
        log.warning("GitHub DB push failed: %s", e)
        return False


async def sync_loop() -> None:
    """Background loop: pushes within ~15s after DB changes and periodically every 5 minutes."""
    while True:
        await asyncio.sleep(15)
        if not config.GITHUB_TOKEN:
            continue
        now = time.monotonic()
        if _dirty or (now - _last_push >= 300):
            await push_to_github("change" if _dirty else "periodic")
