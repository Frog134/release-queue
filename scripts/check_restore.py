"""Проверка резервной копии на временных файлах, без изменения рабочей базы."""

import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from release_queue import open_db, read_input, save_plan  # noqa: E402


def main():
    data = read_input(ROOT / "data" / "demo.json")
    query = (ROOT / "sql" / "plan.sql").read_text(encoding="utf-8")
    with TemporaryDirectory() as folder:
        source = Path(folder) / "original.sqlite"
        backup = Path(folder) / "backup.sqlite"
        with closing(open_db(source)) as db, closing(sqlite3.connect(backup)) as target:
            result = save_plan(db, data)
            db.backup(target)
        with closing(sqlite3.connect(backup)) as restored:
            restored.execute("PRAGMA foreign_keys = ON")
            integrity = restored.execute("PRAGMA integrity_check").fetchall()
            errors = restored.execute("PRAGMA foreign_key_check").fetchall()
            if integrity != [("ok",)] or errors:
                raise RuntimeError("Нарушена целостность копии")
            print("integrity_check: ok")
            print("foreign_key_check: 0 errors")
            key = result["snapshot"]
            print("snapshot:", key)
            rows = restored.execute(query, {"key": key}).fetchall()
            expected = [(s["position"], s["id"], s["start_s"], s["finish_s"])
                        for s in result["queue"]]
            if rows != expected:
                raise RuntimeError("Расписание в копии отличается от исходного")
            print("position id start_s finish_s")
            for row in rows:
                print(*row)
            data["requests"].reverse()
            for phase in ("before_reimport", "after_reimport"):
                if phase == "after_reimport":
                    save_plan(restored, data)
                totals = {}
                for table in ("snapshot", "request", "slot", "hold"):
                    totals[table] = restored.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                print(phase, " ".join(f"{k}={v}" for k, v in totals.items()))
                if list(totals.values()) != [1, 6, 4, 2]:
                    raise RuntimeError("Неверное количество записей")


if __name__ == "__main__":
    main()
