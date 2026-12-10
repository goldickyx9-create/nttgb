"""The latest mod build that the bot hands out (the admin uploads it in the bot)."""
import json
from pathlib import Path

DIR = Path("releases")
META = DIR / "latest.json"


def load() -> dict | None:
    try:
        meta = json.loads(META.read_text(encoding="utf-8"))
        return meta if (DIR / meta["file"]).exists() else None
    except Exception:
        return None


def save(file_name: str, version: str, file_id: str | None = None) -> None:
    DIR.mkdir(exist_ok=True)
    META.write_text(json.dumps({"file": file_name, "version": version, "file_id": file_id}), encoding="utf-8")


def path_of(meta: dict) -> Path:
    return DIR / meta["file"]
