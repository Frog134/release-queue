"""Планирование поставок по одному каналу. Только стандартная библиотека Python."""

import argparse
import hashlib
import json
import math
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from fractions import Fraction
from pathlib import Path

POLICY = "priority-fifo-v1"
RANK = {"urgent": 0, "normal": 1, "planned": 2}
SCHEMA = Path(__file__).with_name("schema.sql")
REQUEST_FIELDS = {
    "id", "version", "kind", "priority", "arrival",
    "size_mb", "license_ok", "integrity_ok",
}


def canonical(value):
    """Однозначное представление входа для хранения и вычисления ключа."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def require_fields(obj, expected, label):
    if not isinstance(obj, dict):
        raise ValueError(f"{label}: ожидается объект")
    missing, extra = expected - obj.keys(), obj.keys() - expected
    if missing:
        raise ValueError(f"{label}: нет полей {', '.join(sorted(missing))}")
    if extra:
        raise ValueError(f"{label}: неизвестные поля {', '.join(sorted(extra))}")


def validate(data):
    require_fields(data, {"link", "requests"}, "JSON")
    link = data["link"]
    require_fields(link, {"capacity_mbps", "efficiency", "setup_s"}, "link")
    if type(link["capacity_mbps"]) is not int or link["capacity_mbps"] <= 0:
        raise ValueError("capacity_mbps: требуется положительное целое число")
    if type(link["setup_s"]) is not int or link["setup_s"] < 0:
        raise ValueError("setup_s: требуется неотрицательное целое число")
    eta = link["efficiency"]
    if type(eta) not in (int, float) or not 0 < eta <= 1:
        raise ValueError("efficiency: ожидается число от 0 (не включая) до 1")
    if not isinstance(data["requests"], list):
        raise ValueError("requests: ожидается массив")
    seen = set()
    for i, row in enumerate(data["requests"]):
        require_fields(row, REQUEST_FIELDS, f"requests[{i}]")
        for field in ("id", "version"):
            value = row[field]
            if not isinstance(value, str) or not value.strip() or value != value.strip():
                raise ValueError(f"requests[{i}].{field}: нужна строка без пробелов по краям")
        code = row["id"]
        if code in seen:
            raise ValueError(f"Повторный id: {code}")
        seen.add(code)
        if row["kind"] not in ("release", "update"):
            raise ValueError(f"{code}: неизвестный тип поставки")
        if not isinstance(row["priority"], str) or row["priority"] not in RANK:
            raise ValueError(f"{code}: неизвестная срочность")
        if type(row["size_mb"]) is not int or row["size_mb"] <= 0:
            raise ValueError(f"{code}: size_mb должен быть целым и положительным")
        for field in ("license_ok", "integrity_ok"):
            if type(row[field]) is not bool:
                raise ValueError(f"{code}: {field} принимает только true или false")
        stamp = row["arrival"]
        if not isinstance(stamp, str) or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", stamp
        ):
            raise ValueError(f"{code}: arrival в UTC, пример 2026-11-18T09:00:00Z")
        try:
            datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ")
        except ValueError as exc:
            raise ValueError(f"{code}: несуществующая дата или время") from exc


def plan(data):
    """Проверить допуск и вернуть интервалы в секундах от начала окна."""
    validate(data)
    link = data["link"]
    rows = sorted(data["requests"], key=lambda row: row["id"])
    payload = {"policy": POLICY, "link": link, "requests": rows}
    key = hashlib.sha256(canonical(payload).encode("utf-8")).hexdigest()
    ready, holds = [], []
    for row in rows:
        reasons = []
        if not row["license_ok"]:
            reasons.append("license_unconfirmed")
        if not row["integrity_ok"]:
            reasons.append("integrity_unconfirmed")
        if reasons:
            holds.append({"id": row["id"], "reasons": reasons})
        else:
            ready.append(row)

    # Время в едином формате UTC можно сравнивать как строку.
    ready.sort(key=lambda r: (RANK[r["priority"]], r["arrival"], r["id"]))
    # Точная дробь позволяет избежать лишней секунды при округлении вверх.
    rate = link["capacity_mbps"] * Fraction(str(link["efficiency"]))
    queue = []
    cursor = 0
    for pos, row in enumerate(ready, start=1):
        duration = link["setup_s"] + math.ceil(8 * row["size_mb"] / rate)
        finish = cursor + duration
        if finish > 2**63 - 1:
            raise ValueError("Длительность не помещается в целое число SQLite")
        queue.append({
            "position": pos, "id": row["id"], "version": row["version"],
            "kind": row["kind"], "priority": row["priority"],
            "start_s": cursor, "duration_s": duration, "finish_s": finish,
        })
        cursor = finish
    return {
        "snapshot": key, "policy": POLICY, "effective_mbps": float(rate),
        "queue": queue, "holds": holds, "total_s": cursor,
    }


def open_db(path):
    db = sqlite3.connect(path)
    try:
        db.executescript(SCHEMA.read_text(encoding="utf-8"))
    except Exception:
        db.close()
        raise
    return db


def save_plan(db, data):
    """Сохранить либо весь снимок, либо ни одной его строки."""
    result = plan(data)
    key = result["snapshot"]
    with db:
        inserted = db.execute(
            "INSERT INTO snapshot(key, policy, link_json) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO NOTHING",
            (key, POLICY, canonical(data["link"])),
        )
        if inserted.rowcount == 0:
            return result
        db.executemany(
            "INSERT INTO request(snapshot_key, id, input_json) VALUES (?, ?, ?)",
            [(key, r["id"], canonical(r)) for r in data["requests"]],
        )
        db.executemany(
            "INSERT INTO slot(snapshot_key, id, position, start_s, finish_s) "
            "VALUES (?, ?, ?, ?, ?)",
            [(key, s["id"], s["position"], s["start_s"], s["finish_s"])
             for s in result["queue"]],
        )
        db.executemany(
            "INSERT INTO hold(snapshot_key, id, reason) VALUES (?, ?, ?)",
            [(key, h["id"], reason) for h in result["holds"] for reason in h["reasons"]],
        )
    return result


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"Повтор поля JSON: {key}")
        obj[key] = value
    return obj


def read_input(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique_object)


def main():
    parser = argparse.ArgumentParser(description="Составить очередь выпусков и обновлений")
    parser.add_argument("--input", type=Path, required=True, help="Файл с заявками в JSON")
    parser.add_argument("--db", help="Путь к SQLite. Без этого аргумента расчёт не сохраняется")
    args = parser.parse_args()
    try:
        data = read_input(args.input)
        if args.db:
            with closing(open_db(args.db)) as db:
                result = save_plan(db, data)
        else:
            result = plan(data)
    except (ValueError, OverflowError, OSError, sqlite3.Error) as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
