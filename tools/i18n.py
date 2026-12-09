"""
Translation helper that works without GNU gettext (useful on Windows).

    python tools/i18n.py extract   # update locale/fr/LC_MESSAGES/django.po with new strings
    python tools/i18n.py compile   # build django.mo from django.po

Workflow: run `extract`, fill the empty msgstr entries in django.po (any text editor
or Poedit), then run `compile` and restart the application.
"""
import re
import sys
from pathlib import Path

import polib

ROOT = Path(__file__).resolve().parent.parent
PO_PATH = ROOT / "locale" / "fr" / "LC_MESSAGES" / "django.po"
APPS = ["config", "core", "catalogue", "stock", "purchasing", "production", "analytics", "sales", "lamps"]

PY_RE = re.compile(r"""\b_l?\(\s*(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)')\s*[,)]""")
TPL_TRANS_RE = re.compile(r"""(?:\{%\s*translate\s+|\b_\()(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)')""")
TPL_BLOCK_RE = re.compile(r"""\{%\s*blocktranslate([^%]*)%\}(.*?)\{%\s*endblocktranslate\s*%\}""", re.S)
VAR_RE = re.compile(r"\{\{\s*(\w+)\s*\}\}")


def _unescape(s):
    return s.encode("utf-8").decode("unicode_escape").encode("latin-1").decode("utf-8")


def collect():
    found = {}  # (msgid, plural) -> set(occurrences)

    def add(key, where):
        found.setdefault(key, set()).add(where)

    for app in APPS:
        for path in (ROOT / app).rglob("*.py"):
            if "migrations" in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            for m in PY_RE.finditer(text):
                msg = _unescape(m.group(1) if m.group(1) is not None else m.group(2))
                add((msg, None), f"{path.relative_to(ROOT)}:{text[:m.start()].count(chr(10)) + 1}")
    for path in (ROOT / "templates").rglob("*.html"):
        text = path.read_text(encoding="utf-8")
        rel = str(path.relative_to(ROOT))
        for m in TPL_TRANS_RE.finditer(text):
            msg = m.group(1) if m.group(1) is not None else m.group(2)
            add((msg, None), f"{rel}:{text[:m.start()].count(chr(10)) + 1}")
        for m in TPL_BLOCK_RE.finditer(text):
            body = m.group(2)
            parts = re.split(r"\{%\s*plural\s*%\}", body)
            singular = VAR_RE.sub(r"%(\1)s", parts[0])
            plural = VAR_RE.sub(r"%(\1)s", parts[1]) if len(parts) > 1 else None
            add((singular, plural), f"{rel}:{text[:m.start()].count(chr(10)) + 1}")
    return found


def extract():
    po = polib.pofile(str(PO_PATH)) if PO_PATH.exists() else polib.POFile()
    po.metadata.update({
        "Project-Id-Version": "SolarPole",
        "Language": "fr",
        "MIME-Version": "1.0",
        "Content-Type": "text/plain; charset=UTF-8",
        "Content-Transfer-Encoding": "8bit",
        "Plural-Forms": "nplurals=2; plural=(n > 1);",
    })
    found = collect()
    existing = {e.msgid: e for e in po}
    added = 0
    for (msgid, plural), occ in sorted(found.items()):
        entry = existing.get(msgid)
        if entry is None:
            entry = polib.POEntry(msgid=msgid, msgstr="")
            if plural:
                entry.msgid_plural = plural
                entry.msgstr_plural = {0: "", 1: ""}
                entry.msgstr = ""
            po.append(entry)
            added += 1
        entry.occurrences = [tuple(o.rsplit(":", 1)) for o in sorted(occ)]
        if "%(" in msgid and "python-format" not in entry.flags:
            entry.flags.append("python-format")
    # Mark strings no longer used as obsolete.
    used = {k[0] for k in found}
    for e in po:
        e.obsolete = e.msgid not in used and e.msgid != ""
    PO_PATH.parent.mkdir(parents=True, exist_ok=True)
    po.save(str(PO_PATH))
    missing = [e.msgid for e in po if not e.obsolete and not e.translated()]
    print(f"{added} new string(s); {len(missing)} without translation.")
    return missing


def compile_():
    po = polib.pofile(str(PO_PATH))
    po.save_as_mofile(str(PO_PATH.with_suffix(".mo")))
    print(f"Compiled {PO_PATH.with_suffix('.mo')} ({po.percent_translated()}% translated).")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "extract"
    if cmd == "extract":
        for m in extract():
            print("  MISSING:", repr(m))
    elif cmd == "compile":
        compile_()
    else:
        print(__doc__)
