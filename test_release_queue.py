"""Контрольные примеры для планировщика и хранилища."""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from copy import deepcopy
from pathlib import Path

from release_queue import open_db, plan, read_input, save_plan

ROOT = Path(__file__).resolve().parent
SAMPLE = ROOT / "data" / "demo.json"


def counts(db):
    return tuple(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                 for table in ("snapshot", "request", "slot", "hold"))


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.data = read_input(SAMPLE)
        self.rows = self.data["requests"]
        self.db = open_db(":memory:")
        self.addCleanup(self.db.close)

    def test_demo_matches_schedule(self):
        result = save_plan(self.db, self.data)
        self.assertEqual(result["effective_mbps"], 60)
        self.assertEqual(result["total_s"], 300)
        expected = [("R02", 0, 90), ("R05", 90, 120), ("R01", 120, 170), ("R06", 170, 300)]
        self.assertEqual([(s["id"], s["start_s"], s["finish_s"]) for s in result["queue"]], expected)
        self.assertEqual(self.db.execute(
            "SELECT id, start_s, finish_s FROM slot ORDER BY position"
        ).fetchall(), expected)
        self.assertEqual(result["holds"], [
            {"id": "R03", "reasons": ["license_unconfirmed"]},
            {"id": "R04", "reasons": ["integrity_unconfirmed"]},
        ])

    def test_license_approval_moves_r03_between_urgent_updates(self):
        self.rows[2]["license_ok"] = True
        result = plan(self.data)
        self.assertEqual([s["id"] for s in result["queue"]], ["R02", "R03", "R05", "R01", "R06"])
        self.assertEqual(result["queue"][2]["finish_s"], 230)
        self.assertEqual(result["total_s"], 410)

    def test_both_reasons_are_saved(self):
        self.rows[2]["integrity_ok"] = False
        result = save_plan(self.db, self.data)
        self.assertEqual(result["holds"][0]["reasons"], ["license_unconfirmed", "integrity_unconfirmed"])
        self.assertEqual(counts(self.db), (1, 6, 4, 3))

    def test_tied_arrival_resolved_by_id(self):
        self.rows[4]["arrival"] = self.rows[1]["arrival"]
        self.rows.reverse()
        self.assertEqual([s["id"] for s in plan(self.data)["queue"][:2]], ["R02", "R05"])

    def test_empty_or_all_blocked(self):
        for rows in ([], self.rows[2:4]):
            with self.subTest(count=len(rows)):
                result = plan({"link": self.data["link"], "requests": rows})
                self.assertEqual((result["queue"], result["total_s"]), ([], 0))
                self.assertEqual(len(result["holds"]), len(rows))

    def test_each_transfer_rounds_up(self):
        for row in self.rows:
            row["size_mb"] = 1
        self.assertEqual(plan(self.data)["total_s"], 44)
        self.data["link"].update(capacity_mbps=100, efficiency=0.07, setup_s=0)
        self.rows[1]["size_mb"] = 7
        self.assertEqual(plan(self.data)["queue"][0]["duration_s"], 8)

    def test_invalid_requests_and_duplicate_ids(self):
        for field, value in (("id", "R02"), ("version", ""), ("kind", "other"),
                             ("priority", "vip"), ("arrival", "2026-02-30T12:00:00Z"),
                             ("arrival", "2026-11-18T09:00:00"), ("license_ok", 1),
                             ("integrity_ok", "false"), ("size_mb", 0), ("size_mb", True)):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                data = deepcopy(self.data)
                data["requests"][0][field] = value
                plan(data)
        del self.rows[1]["arrival"]
        with self.assertRaises(ValueError):
            plan(self.data)

    def test_invalid_link(self):
        for field, value in (("capacity_mbps", 0), ("capacity_mbps", True),
                             ("efficiency", 1.1), ("efficiency", 0),
                             ("efficiency", "0.75"), ("setup_s", -1)):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                data = deepcopy(self.data)
                data["link"][field] = value
                plan(data)

    def test_reimport_in_different_order_is_idempotent(self):
        first = save_plan(self.db, self.data)
        self.rows.reverse()
        self.assertEqual(save_plan(self.db, self.data), first)
        self.assertEqual(counts(self.db), (1, 6, 4, 2))

    def test_changed_capacity_creates_new_snapshot(self):
        first = save_plan(self.db, self.data)
        self.data["link"]["capacity_mbps"] = 40
        second = save_plan(self.db, self.data)
        self.assertNotEqual(first["snapshot"], second["snapshot"])
        self.assertEqual(second["queue"][0]["duration_s"], 170)
        self.assertEqual(second["total_s"], 560)
        self.assertEqual(counts(self.db), (2, 12, 8, 4))

    def test_rollback_after_partial_insert(self):
        # Прерываем запись после сохранения карточек и первого места в очереди.
        self.db.execute("""
            CREATE TRIGGER simulate_error BEFORE INSERT ON slot WHEN NEW.position = 2
            BEGIN SELECT RAISE(ABORT, 'simulated failure'); END
        """)
        with self.assertRaisesRegex(sqlite3.IntegrityError, "simulated failure"):
            save_plan(self.db, self.data)
        self.assertEqual(counts(self.db), (0, 0, 0, 0))

    def test_backup_survives_reopen(self):
        first = save_plan(self.db, self.data)
        with tempfile.TemporaryDirectory() as folder:
            backup = Path(folder) / "backup.sqlite"
            with closing(sqlite3.connect(backup)) as target:
                self.db.backup(target)
            with closing(open_db(backup)) as restored:
                self.assertEqual(restored.execute("PRAGMA integrity_check").fetchone(), ("ok",))
                self.assertFalse(restored.execute("PRAGMA foreign_key_check").fetchall())
                self.assertEqual(counts(restored), (1, 6, 4, 2))
                self.assertEqual(save_plan(restored, self.data), first)
                self.assertEqual(counts(restored), (1, 6, 4, 2))

    def test_command_line_success_and_bad_input(self):
        cmd = [sys.executable, str(ROOT / "release_queue.py"), "--input"]
        good = subprocess.run(cmd + [str(SAMPLE)], capture_output=True, check=True)
        self.assertEqual(json.loads(good.stdout)["total_s"], 300)
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / "input.json"
            for text in ("{", '{"link": {}, "link": {}}', '{"requests": []}'):
                bad.write_text(text, encoding="utf-8")
                run = subprocess.run(cmd + [str(bad)], capture_output=True)
                self.assertEqual(run.returncode, 2)
                self.assertEqual(run.stdout, b"")
                self.assertTrue(run.stderr)
                self.assertNotIn(b"Traceback", run.stderr)


if __name__ == "__main__":
    unittest.main()
