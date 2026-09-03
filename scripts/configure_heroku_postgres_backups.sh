#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 1 ]; then
  echo "Usage: $0 <heroku-app-name>"
  exit 2
fi

app_name="$1"
heroku pg:backups:schedule DATABASE_URL --at '02:00 Asia/Kolkata' --app "$app_name"
heroku pg:backups:schedules --app "$app_name"

echo "Daily PostgreSQL backup schedule configured."
echo "Create an on-demand backup: heroku pg:backups:capture --app $app_name"
echo "List backups: heroku pg:backups --app $app_name"
