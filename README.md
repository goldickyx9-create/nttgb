# NoteVisuals bot + API

Bot: language -> nick -> confirm, /login code, friends (requests), Buy Beta text, admin panel (/admin).
API for the mod: /api/login/start, /api/login/poll, /api/session/ping, /api/logout, /api/friends, /api/cloud/configs.

## Run (Windows / Linux / macOS)
```
python -m venv .venv
.venv/bin/pip install -r requirements.txt        # Windows: .venv\Scripts\pip install -r requirements.txt
cp .env.example .env                              # then put the token from @BotFather into .env
.venv/bin/python main.py                          # Windows: .venv\Scripts\python main.py
```
The bot uses long polling (no open port needed). The API for the game listens on API_HOST:API_PORT.
The owner (OWNER_IDS in .env) gets forever Beta + full admin rights automatically.

## Update an existing install
Replace the `notebot/` folder and `main.py`, keep your `.env` and `notevisuals.db` (the database is migrated on start).

## Quick API test (while the bot is running)
```
curl -X POST http://127.0.0.1:8080/api/login/start        # -> {"code":"123456","expires_in":1800}
# send /login 123456 to the bot in Telegram, then:
curl "http://127.0.0.1:8080/api/login/poll?code=123456"    # -> {"status":"ok","token":"...","nick":"..."}
```

## For everybody (not only your LAN)
See `deploy/SETUP.md`: systemd service, Cloudflare Tunnel (no router ports), daily backups.
Admin panel -> "Upload a mod build" sets the file that the Download button sends.
