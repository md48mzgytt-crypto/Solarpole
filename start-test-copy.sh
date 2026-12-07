#!/usr/bin/env bash
# Test copy (staging): a throw-away SQLite database refilled with demo data at every start.
set -o errexit
rm -f "${SOLARPOLE_DATA:-data}/solarpole.sqlite3"
python manage.py migrate --no-input
python manage.py seed_demo
exec gunicorn config.wsgi:application --workers 1 --timeout 120
