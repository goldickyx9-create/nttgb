#!/bin/sh
# daily backup of the database, keeps the last 14 copies. Cron: 0 4 * * * /opt/notebot/deploy/backup.sh
cd /opt/notebot || exit 1
mkdir -p backups
sqlite3 notevisuals.db ".backup 'backups/notevisuals-$(date +%F).db'"
ls -1t backups/notevisuals-*.db | tail -n +15 | xargs -r rm --
