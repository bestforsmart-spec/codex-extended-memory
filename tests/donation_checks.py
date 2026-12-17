"""Offline tests for the opt-in Codex reminder. Run python3 tests/donation_checks.py."""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / "app"
sys.dont_write_bytecode = True
sys.path.insert(0, str(APP))

import donations  # noqa: E402

DAY = 86400
OFF = {"enabled": False, "next_at": None}
PROMPT = {"hook_event_name": "UserPromptSubmit", "prompt": "Explain the test result."}


class DonationChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "Моя память"
        env = patch.dict(os.environ, {
            "HOME": str(self.root), "USERPROFILE": str(self.root),
            "CODEX_HOME": str(self.root / ".codex"), "CODEX_MEMORY_HOME": str(self.home),
            "CODEX_MEMORY_LANG": "en", "PYTHONNOUSERSITE": "1", "PYTHONPATH": str(self.root),
        })
        env.start()
        self.addCleanup(env.stop)
        self.db = self.home / ".state" / "donations.sqlite3"
        self.assertEqual(donations.database(), self.db)
        # Fail even if the hook catches a network exception and exits successfully.
        (self.root / "sitecustomize.py").write_text(
            "import os, sys\n"
            "def audit(event, args):\n"
            "    if event.startswith('socket.'):\n"
            "        os._exit(91)\n"
            "sys.addaudithook(audit)\n", encoding="utf-8",
        )

    def script(self, name, *args, lang="en", data=b"", expect=0):
        result = subprocess.run(
            [sys.executable, "-B", str(APP / name), *args], cwd=self.root, timeout=15,
            input=data, capture_output=True, env=dict(os.environ, CODEX_MEMORY_LANG=lang),
        )
        self.assertEqual(result.returncode, expect, result.stderr.decode("utf-8", "replace"))
        if expect == 0:
            self.assertEqual(result.stderr, b"")
        else:
            self.assertNotIn(b"Traceback", result.stderr)
        return result.stdout.decode("utf-8").strip()

    def cli(self, *args, **kwargs):
        return self.script("hybrid_memory.py", "donate", *args, **kwargs)

    def hook(self, lang="en", **changes):
        payload = json.dumps(dict(PROMPT, **changes), ensure_ascii=False).encode("utf-8")
        return self.script("hook_donation.py", lang=lang, data=payload)

    def test_shareable_card_and_author_info_are_available_offline(self):
        for lang, author in (("ru", "Эмиль Каимов"), ("en", "Emil Kaimov")):
            about = json.loads(self.script("hybrid_memory.py", "about", "--json", lang=lang))
            self.assertEqual(about["author"], author)
            self.assertEqual(about["website"], donations.project_url(lang))
            self.assertEqual(about["support"], donations.support_url(lang))
            self.assertEqual(about["telegram"], "https://t.me/bestforsmart")
            self.assertEqual(about["boosty"], "https://boosty.to/bestforsmart/donate")
            self.assertTrue(about["robokassa"].startswith("https://auth.robokassa.ru/merchant/Invoice/"))
            self.assertIsNone(about["project_file"])
            text = self.script("hybrid_memory.py", "about", lang=lang)
            for name in ("PROJECT.html", "README.ru.md" if lang == "ru" else "README.md"):
                source = (APP.parent / name).read_text(encoding="utf-8")
                for key in ("author", "website", "support", "telegram", "robokassa", "boosty"):
                    self.assertIn(about[key], text)
                    self.assertIn(about[key], source)
            self.assertFalse(self.db.exists())

    def test_default_and_explicit_refusal(self):
        self.assertEqual(json.loads(self.cli("--json")), OFF)
        self.assertEqual(self.hook(), "")
        self.assertFalse(self.db.exists())
        self.assertEqual(json.loads(self.cli("off", "--json")), OFF)
        self.assertTrue(self.db.is_file())  # Installers must remember an explicit refusal.
        self.assertEqual(self.hook(), "")

    def test_cli_and_opt_out(self):
        enabled = json.loads(self.cli("on", "--json"))
        self.assertTrue(enabled["enabled"])
        self.assertTrue(enabled["next_at"])
        self.assertEqual(json.loads(self.cli("status", "--json")), enabled)
        self.assertEqual(self.hook(), "")
        self.assertIn("memory donate off", self.cli("status"))
        self.assertRegex(self.cli("status", lang="ru"), "[А-Яа-я]")
        self.assertEqual(json.loads(self.cli("off", "--json")), OFF)
        self.assertFalse(donations.claim(now=dt.datetime(2099, 1, 1).timestamp()))
        self.assertEqual(self.hook(), "")

    def test_30_days_once_and_no_reset_on_reinstall(self):
        start = dt.datetime(2025, 1, 1, 12, 34, 56).timestamp()
        due = start + 30 * DAY
        enabled = donations.preference("on", now=start)
        self.assertEqual(enabled["next_at"], dt.datetime.fromtimestamp(due).isoformat())
        self.assertEqual(donations.preference("on", now=start + DAY), enabled)
        self.assertFalse(donations.claim(due - 1))
        self.assertTrue(donations.claim(due))
        self.assertFalse(donations.claim(due))
        self.assertFalse(donations.claim(due + DAY))

    def test_calendar_boundaries(self):
        for first, following in (
            ((2027, 1, 31), (2027, 2, 28)),
            ((2028, 1, 31), (2028, 2, 29)),
            ((2028, 2, 29), (2028, 3, 29)),
            ((2028, 8, 31), (2028, 9, 30)),
            ((2028, 12, 31), (2029, 1, 31)),
        ):
            with self.subTest(first=first):
                at = dt.datetime(*first, 12, 34, 56).timestamp()
                next_at = dt.datetime(*following, 12, 34, 56).timestamp()
                donations.preference("off")
                donations.preference("on", now=at - 30 * DAY)
                self.assertTrue(donations.claim(at))
                self.assertFalse(donations.claim(next_at - 1))
                self.assertTrue(donations.claim(next_at))

    def test_long_absence_and_new_consent(self):
        donations.preference("on", now=1)
        back = dt.datetime(2026, 11, 12, 14).timestamp()
        self.assertTrue(donations.claim(back))
        self.assertEqual(donations.preference()["next_at"], "2026-12-12T14:00:00")
        self.assertFalse(donations.claim(back + 1))
        donations.preference("off")
        restart = back + 90 * DAY
        donations.preference("on", now=restart)
        self.assertFalse(donations.claim(restart + 30 * DAY - 1))
        self.assertTrue(donations.claim(restart + 30 * DAY))

    def test_ineligible_events_preserve_due_date(self):
        enabled = donations.preference("on", now=1)
        for changes in (
            {"hook_event_name": "Stop"}, {"agent_id": "subagent"}, {"prompt": None},
            {"prompt": "   "}, {"prompt": "/status"}, {"prompt": "Automation: report"},
            {"prompt": "<system>internal</system>"}, {"prompt": "memory donate off"},
            {"prompt": "codex exec test"},
        ):
            with self.subTest(changes=changes):
                self.assertEqual(self.hook(**changes), "")
        self.assertEqual(donations.preference(), enabled)
        self.assertTrue(self.hook())

    def test_localized_codex_output_and_no_repeat_in_new_chat(self):
        for lang, suffix, label in (("ru", "/#support", "поддержать проект"),
                                    ("en", "/en/#support", "support the project")):
            with self.subTest(lang=lang):
                donations.preference("off")
                donations.preference("on", now=1)
                result = json.loads(self.hook(lang, session_id="first", turn_id="1"))
                self.assertEqual(set(result), {"hookSpecificOutput"})
                extra = result["hookSpecificOutput"]
                self.assertEqual(extra["hookEventName"], "UserPromptSubmit")
                context = extra["additionalContext"]
                self.assertIn(label, context)
                self.assertIn(donations.SITE + suffix, context)
                self.assertIn("memory donate off", context)
                self.assertNotIn(PROMPT["prompt"], context)
                if lang == "en":
                    self.assertNotRegex(context, "[А-Яа-я]")
                line = context.splitlines()[-1]
                self.assertEqual(donations.without_reminder("Done.\n\n" + line + "\n"), "Done.")
                self.assertEqual(donations.without_reminder("Done."), "Done.")
                original = f"Docs updated.\nSee {donations.SITE}{suffix} and test `memory donate off` tomorrow."
                self.assertEqual(donations.without_reminder(original), original)
                self.assertEqual(self.hook(lang, session_id="first", turn_id="2"), "")
                self.assertEqual(self.hook(lang, session_id="other", turn_id="3"), "")

    def test_parallel_chats_claim_once(self):
        donations.preference("on", now=1)
        ready = threading.Barrier(6, timeout=10)

        def claim(_):
            ready.wait()
            return donations.claim(dt.datetime(2027, 7, 1, 12).timestamp())

        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertEqual(sum(pool.map(claim, range(6))), 1)

    def test_bad_input_and_broken_database_do_not_block_chat(self):
        enabled = donations.preference("on", now=1)
        for data in (b"", b"{", b"[]", b"\xff"):
            self.assertEqual(self.script("hook_donation.py", data=data), "")
        self.assertEqual(donations.preference(), enabled)
        broken = b"corrupt file" * 100
        self.db.write_bytes(broken)
        self.assertEqual(self.hook(), "")
        self.cli("status", expect=1)
        self.assertEqual(self.db.read_bytes(), broken)


if __name__ == "__main__":
    unittest.main(verbosity=2)
