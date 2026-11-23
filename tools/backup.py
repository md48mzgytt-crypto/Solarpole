"""
Copies the database to the backups folder and keeps the last 30 copies.

    python tools/backup.py [destination folder]

Default destination: <app>/backups. Point it at a USB key or second disk for real protection.
"""
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("SOLARPOLE_DATA", ROOT / "data"))
KEEP = 30


def main():
    dest = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "backups"
    dest.mkdir(parents=True, exist_ok=True)
    src = DATA / "solarpole.sqlite3"
    if not src.exists():
        print(f"No database found at {src}")
        return 1
    target = dest / f"solarpole-{datetime.now():%Y%m%d-%H%M%S}.sqlite3"
    # SQLite online backup: safe even while the application is running.
    with sqlite3.connect(src) as s, sqlite3.connect(target) as t:
        s.backup(t)
    copies = sorted(dest.glob("solarpole-*.sqlite3"))
    for old in copies[:-KEEP]:
        old.unlink()
    print(f"Backup written: {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
