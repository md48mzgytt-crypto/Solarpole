"""Starts SolarPole on this PC and opens it in the browser."""
import os
import sys
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

PORT = int(os.environ.get("SOLARPOLE_PORT", "8000"))


def main():
    import django
    from django.core.management import call_command

    django.setup()
    call_command("migrate", verbosity=0)      # applies updates after a new version is installed
    call_command("init_app", verbosity=0)

    from waitress import serve
    from config.wsgi import application

    url = f"http://127.0.0.1:{PORT}/"
    threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print(f"SolarPole is running at {url}  (close this window to stop it)")
    serve(application, host="127.0.0.1", port=PORT, threads=8)


if __name__ == "__main__":
    main()
