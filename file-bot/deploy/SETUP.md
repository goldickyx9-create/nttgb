# Деплой файлового бота (systemd)

1. Скопируйте проект на сервер
2. Создайте venv и поставьте зависимости
3. Впишите `BOT_TOKEN` в `.env`
4. Скопируйте `deploy/notebot.service` в `/etc/systemd/system/` и поправьте пути
5. `systemctl daemon-reload && systemctl enable --now notebot`
