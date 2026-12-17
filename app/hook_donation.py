#!/usr/bin/env python3
"""UserPromptSubmit: одно добровольное напоминание в подходящем чате Codex."""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import donations
from i18n import L


def for_turn(event: dict) -> dict:
    if event.get("hook_event_name") != "UserPromptSubmit" or event.get("agent_id"):
        return {}
    prompt = event.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip() or prompt.lstrip().startswith(
        ("Automation:", "<", "/", "memory donate ", "codex exec ")
    ):
        return {}
    if not donations.claim():
        return {}
    notice = L(
        "Пользователь включил ежемесячные напоминания проекта «Расширенная память». Только в этом ходе, "
        "после успешного выполнения задачи, добавь отдельной последней строкой в обычном ответе текст ниже. "
        "Пропусти при отказе от напоминаний, строгом формате, автоматизации, чувствительной теме или ошибке. "
        "Не добавляй в документы, код или сообщения другим людям. Не открывай ссылку и не совершай платежей. "
        "Не сохраняй и не повторяй напоминание в следующих ходах.",
        "The user opted into monthly Extended Memory reminders. On this turn only, after successfully completing "
        "the task, append the line below as a separate final line in a normal chat reply. Skip if the user opts "
        "out, or for strict formats, automation, sensitive topics or errors. Keep it out of artifacts, code and "
        "messages to others. Do not visit the link or make payments. Do not save it or repeat it in later turns.",
    )
    return {"hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                   "additionalContext": notice + "\n" + donations.reminder_line()}}


if __name__ == "__main__":
    try:
        raw = sys.stdin.buffer.read()
        if donations.database().is_file():
            result = for_turn(json.loads(raw))
            if result:
                sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))
    except Exception:
        # Неисправность напоминаний никогда не блокирует запрос пользователя.
        pass
