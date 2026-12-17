"""Контакты проекта и локальные настройки напоминаний. Нет сетевых запросов и данных переписки."""
from __future__ import annotations

import calendar
import datetime as dt
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Optional

import i18n
from i18n import L

SITE = "https://pamyat.45-144-220-141.sslip.io"
TELEGRAM = "https://t.me/bestforsmart"
ROBOKASSA = "https://auth.robokassa.ru/merchant/Invoice/1kRyIHr9KkuL8syAgW7GCw"
BOOSTY = "https://boosty.to/bestforsmart/donate"
FIRST_DELAY = 30 * 24 * 60 * 60


def project_url(lang: Optional[str] = None) -> str:
    lang = lang or i18n.current()
    return SITE + ("/en/" if lang == "en" else "/")


def support_url(lang: Optional[str] = None) -> str:
    return project_url(lang) + "#support"


def about(version: str, brief: bool = False) -> dict:
    """Контакты доступны без интернета, в том числе при отключённых напоминаниях."""
    info = {
        "name": L("Расширенная память для Кодекса", "Extended Memory for Codex"),
        "version": version,
        "author": L("Эмиль Каимов", "Emil Kaimov"),
        "telegram": TELEGRAM,
        "website": project_url(),
        "support": support_url(),
    }
    if not brief:
        card = i18n.memory_home() / "PROJECT.html"
        info.update(robokassa=ROBOKASSA, boosty=BOOSTY, project_file=str(card) if card.is_file() else None)
    return info


def format_about(info: dict) -> str:
    """Установщики показывают краткую версию, прямые ссылки доступны по запросу."""
    lines = [
        f"{info['name']} · {info['version']}",
        L(f"Автор — {info['author']} · Telegram {info['telegram']}",
          f"Author — {info['author']} · Telegram {info['telegram']}"),
        L(f"Сайт проекта — {info['website']}", f"Project website — {info['website']}"),
        L(f"Добровольная поддержка — {info['support']}", f"Optional donations — {info['support']}"),
    ]
    if "robokassa" not in info:
        lines.append(L("Контакты и способы поддержки — memory about", "Contacts and ways to donate — memory about"))
    else:
        lines.extend([
            L("Робокасса («Опушка») от 10 ₽", "Robokassa (Opushka) from 10 RUB"),
            info["robokassa"],
            f"Boosty — {info['boosty']}",
        ])
        if info["project_file"]:
            lines.append(L(f"Карточка проекта для пересылки — {info['project_file']}",
                           f"Shareable project card — {info['project_file']}"))
    return "\n".join(lines)


def next_month(timestamp: float) -> float:
    """То же местное время через календарный месяц, с поправкой на длину месяца."""
    at = dt.datetime.fromtimestamp(timestamp)
    year, month = at.year + (at.month == 12), at.month % 12 + 1
    day = min(at.day, calendar.monthrange(year, month)[1])
    return at.replace(year=year, month=month, day=day).timestamp()


def database() -> Path:
    return i18n.memory_home() / ".state" / "donations.sqlite3"


def preference(action: str = "status", now: Optional[float] = None) -> dict:
    """Одна строка. NULL означает явный отказ. Повторное включение не сдвигает срок."""
    path = database()
    if action not in ("on", "off", "status"):
        raise ValueError(action)
    if action == "status" and not path.is_file():
        return {"enabled": False, "next_at": None}
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(path))) as db, db:
        if action != "status":
            db.execute("CREATE TABLE IF NOT EXISTS reminder (id INTEGER PRIMARY KEY CHECK(id=1), due REAL)")
            db.execute("INSERT OR IGNORE INTO reminder VALUES (1, NULL)")
            if action == "on":
                due = (time.time() if now is None else now) + FIRST_DELAY
                db.execute("UPDATE reminder SET due=? WHERE due IS NULL", (due,))
            else:
                db.execute("UPDATE reminder SET due=NULL")
        row = db.execute("SELECT due FROM reminder WHERE id=1").fetchone()
    due = row[0] if row else None
    return {"enabled": due is not None, "next_at": dt.datetime.fromtimestamp(due).isoformat(timespec="seconds")
            if due is not None else None}


def describe(info: dict) -> str:
    if not info["enabled"]:
        return L("Напоминания о поддержке выключены. Включить — memory donate on.",
                 "Support reminders are off. Run memory donate on to enable them.")
    date = info["next_at"].replace("T", " ")
    return L(
        f"Напоминания включены. Следующее в чате Codex с {date}, затем раз в месяц. Отключить — memory donate off.",
        f"Reminders are on. Next eligible Codex chat from {date}, then monthly. Run memory donate off to disable.",
    )


def claim(now: Optional[float] = None) -> bool:
    """Только один параллельный чат может получить предложение. Пропущенные месяцы не копятся."""
    path = database()
    if not path.is_file():
        return False
    now = time.time() if now is None else now
    with closing(sqlite3.connect(str(path), timeout=0.25)) as db, db:
        row = db.execute("SELECT due FROM reminder WHERE id=1").fetchone()
        if not row or row[0] is None or row[0] > now:
            return False
        changed = db.execute("UPDATE reminder SET due=? WHERE id=1 AND due=?",
                             (next_month(now), row[0]))
        return changed.rowcount == 1


def reminder_line(lang: Optional[str] = None) -> str:
    lang = lang or i18n.current()
    url = support_url(lang)
    # При импорте старых сессий язык мог отличаться от текущего.
    def L(ru: str, en: str) -> str:
        return en if lang == "en" else ru

    return L(
        f"Если «Расширенная память» помогает в работе, можно [поддержать проект]({url}). Отключить напоминания — `memory donate off`.",
        f"If Extended Memory helps you, you can [support the project]({url}). Turn off reminders with `memory donate off`.",
    )


def without_reminder(text: str) -> str:
    """Не переносить служебную строку в автозаписи и импорт истории."""
    head, _, tail = text.rstrip().rpartition("\n")
    if tail.strip() in (reminder_line("ru"), reminder_line("en")):
        return head.rstrip()
    return text
