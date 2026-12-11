#!/bin/sh
# Бэкап БД и файлов
set -e
TS=$(date +%Y%m%d-%H%M%S)
cp /srv/filebot/filebot.db /srv/filebot/backups/filebot-$TS.db
cp -r /srv/filebot/files /srv/filebot/backups/files-$TS
