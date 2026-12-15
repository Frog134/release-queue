#!/bin/sh
# Только локальные проверки. Использует каталог build и отдельный образ.
set -eu
cd "$(dirname "$0")/.."
mkdir -p build
for tool in python3 docker ansible-playbook nginx; do
    command -v "$tool" >/dev/null || { echo "Не найден $tool" >&2; exit 1; }
done
export ANSIBLE_NOCOLOR=1
for run in first repeat; do
    log="build/ansible-$run.txt"
    ansible-playbook -i localhost, deploy/site.yml > "$log" || { cat "$log"; exit 1; }
    cat "$log"
done
grep -Eq 'changed=0[[:space:]]' build/ansible-repeat.txt
docker build -t release_queue:practice .
docker run --rm --read-only --network none release_queue:practice > build/container.json
python3 release_queue.py --input data/demo.json > build/local.json
python3 - <<'PY' > build/container-check.txt
import json
from pathlib import Path
def load(name):
    return json.loads((Path("build") / name).read_text(encoding="utf-8"))
local, container = load("local.json"), load("container.json")
if local != container:
    raise SystemExit("JSON в контейнере и на хосте различается")
print("JSON: OK, first", container["queue"][0]["id"], "count", len(container["queue"]))
PY
cat build/container-check.txt
python3 scripts/check_balance.py > build/balance.txt
cat build/balance.txt
