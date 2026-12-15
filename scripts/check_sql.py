"""Сравнить независимый SQL-расчёт с результатом планировщика."""

import argparse
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from release_queue import plan, read_input  # noqa: E402


def sqlite_rows(sql):
    # Полезно для проверки самой формулы без доступа к серверу PostgreSQL.
    with closing(sqlite3.connect(":memory:")) as db:
        statement = ""
        for line in sql.splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                cursor = db.execute(statement)
                if cursor.description:
                    yield from cursor
                statement = ""
        if statement.strip():
            raise ValueError("Незавершённый запрос")


def postgres_rows(source):
    command = ["psql", "-X", "-w", "-qAt", "-F", ",", "-v", "ON_ERROR_STOP=1", "-f", str(source)]
    text = subprocess.run(command, capture_output=False, stdout=subprocess.PIPE,
                          check=True, encoding="utf-8").stdout
    for line in text.splitlines():
        code, duration, finish = line.split(",")
        yield code, int(duration), int(finish)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", choices=["sqlite", "postgres"])
    args = parser.parse_args()
    source = ROOT / "sql" / "postgres.sql"
    result = plan(read_input(ROOT / "data" / "demo.json"))
    expected = [(s["id"], s["duration_s"], s["finish_s"]) for s in result["queue"]]
    if args.engine == "sqlite":
        rows = list(sqlite_rows(source.read_text(encoding="utf-8")))
        print("Engine: SQLite", sqlite3.sqlite_version)
    else:
        rows = list(postgres_rows(source))
        print("Engine: PostgreSQL (psql)")
    print("id duration_s finish_s")
    for row in rows:
        print(*row)
    if rows != expected:
        raise SystemExit(f"SQL differs from Python. Expected: {expected!r}")
    print("Matches Python: OK")


if __name__ == "__main__":
    main()
