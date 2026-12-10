# Putting the bot + API on a server (old laptop) for everybody

Idea: the bot and the API run on the laptop. Nothing is opened on the router: a Cloudflare Tunnel makes
`https://api.YOURDOMAIN` point to the API (`127.0.0.1:8080`). The mod talks to that address.

## 0. What you need
- a domain on Cloudflare (free account; the domain itself costs a few dollars a year)
- the laptop with Ubuntu / Debian (always on, always connected)

## 1. The bot on the laptop
```
sudo apt update && sudo apt install -y python3 python3-venv sqlite3
sudo useradd -r -m -d /opt/notebot notebot
# copy the NoteBot folder content into /opt/notebot, then:
sudo -u notebot python3 -m venv /opt/notebot/.venv
sudo -u notebot /opt/notebot/.venv/bin/pip install -r /opt/notebot/requirements.txt
sudo -u notebot cp /opt/notebot/.env.example /opt/notebot/.env      # put the (new) bot token into it
sudo cp /opt/notebot/deploy/notebot.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now notebot
sudo journalctl -u notebot -f                                        # logs
```
Keep `API_HOST=127.0.0.1` in `.env`: only the tunnel may reach the API.

## 2. The tunnel
```
sudo mkdir -p --mode=0755 /usr/share/keyrings
curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg | sudo tee /usr/share/keyrings/cloudflare-main.gpg >/dev/null
echo 'deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main' | sudo tee /etc/apt/sources.list.d/cloudflared.list
sudo apt update && sudo apt install -y cloudflared
cloudflared tunnel login                      # opens a link: choose your domain
cloudflared tunnel create notevisuals         # prints the tunnel id
cloudflared tunnel route dns notevisuals api.YOURDOMAIN
```
Create `/etc/cloudflared/config.yml` (replace ID and domain; the json path is printed by `tunnel create`):
```
tunnel: TUNNEL-ID
credentials-file: /root/.cloudflared/TUNNEL-ID.json
ingress:
  - hostname: api.YOURDOMAIN
    service: http://127.0.0.1:8080
  - service: http_status:404
```
```
sudo cloudflared service install
sudo systemctl enable --now cloudflared
curl https://api.YOURDOMAIN/api/version      # -> {"version":""}
```

## 3. Backups
```
sudo chmod +x /opt/notebot/deploy/backup.sh
echo "0 4 * * * notebot /opt/notebot/deploy/backup.sh" | sudo tee /etc/cron.d/notebot-backup
```
Also copy `.env` and `backups/` somewhere else from time to time.

## 4. The mod
Tell the mod the address once (it is written into the jar as the default server). Players do nothing.
For your own tests you can override it in `.minecraft/notevisuals/server.txt` (one line, the URL).
