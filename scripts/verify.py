"""Запустить проверки стандартной библиотеки и сохранить протоколы в build/."""

import json
import os
import platform
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build"


def run(log, *args):
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", *args], cwd=ROOT,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
    )
    (OUT / log).write_text(proc.stdout, encoding="utf-8", newline="\n")
    print(proc.stdout, end="")
    proc.check_returncode()
    return proc.stdout


def main():
    OUT.mkdir(exist_ok=True)
    env = (f"OS: {platform.system()} {platform.release()} {platform.machine()}\n"
           f"Python: {platform.python_version()}\nSQLite: {sqlite3.sqlite_version}\n")
    (OUT / "environment.txt").write_text(env, encoding="utf-8", newline="\n")
    print(env)
    run("tests.txt", "-m", "unittest", "-v", "test_release_queue")
    with tempfile.TemporaryDirectory() as folder:
        result = run("result.json", "release_queue.py", "--input", "data/demo.json",
                     "--db", str(Path(folder) / "demo.sqlite"))
        if json.loads(result)["total_s"] != 300:
            raise RuntimeError("Нарушена контрольная длительность окна")
    run("restore.txt", "scripts/check_restore.py")
    run("sqlite-query.txt", "scripts/check_sql.py", "sqlite")


if __name__ == "__main__":
    main()
