#!/usr/bin/env bash
# Render build: install, collect static files, update the database structure.
set -o errexit
pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate --no-input
python manage.py init_app
python manage.py ensure_admin
