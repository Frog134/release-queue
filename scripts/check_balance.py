"""Испытание двух локальных обработчиков и nginx в отдельном временном каталоге."""

import argparse
import http.client
import json
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from release_queue import plan, read_input  # noqa: E402

HOST = "127.0.0.1"


@contextmanager
def backend(port, result):
    body = json.dumps(result, ensure_ascii=False).encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/plan":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Backend", f"{HOST}:{port}")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer((HOST, port), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield
        finally:
            server.shutdown()
            thread.join()


def read_plan(port, expected):
    conn = http.client.HTTPConnection(HOST, port, timeout=4)
    try:
        conn.request("GET", "/plan")
        response = conn.getresponse()
        backend_id = response.getheader("X-Backend")
        if response.status != 200 or json.loads(response.read()) != expected:
            raise RuntimeError(f"Ошибка ответа HTTP {response.status}")
        print(response.status, backend_id, expected["queue"][0]["id"], flush=True)
        return backend_id
    finally:
        conn.close()


@contextmanager
def proxy():
    binary = shutil.which("nginx")
    if not binary:
        raise SystemExit("nginx не найден. Для проверки обработчиков запустите с --direct.")
    with tempfile.TemporaryDirectory() as folder:
        command = [binary, "-p", folder + "/", "-c", str(ROOT / "deploy/nginx.conf")]
        subprocess.run(command + ["-t"], check=True)
        proc = subprocess.Popen(command + ["-g", "daemon off;"])
        try:
            for _ in range(60):
                if proc.poll() is not None:
                    raise RuntimeError("nginx завершился при запуске")
                if (Path(folder) / "nginx.pid").exists():
                    break
                time.sleep(0.1)
            else:
                raise TimeoutError("nginx не запустился")
            yield
        finally:
            if proc.poll() is None:
                proc.send_signal(signal.SIGQUIT)
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    proc.wait(timeout=5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--direct", action="store_true", help="Проверить два сервера без nginx")
    args = parser.parse_args()
    result = plan(read_input(ROOT / "data/demo.json"))
    print("HTTP backend first_id")
    with ExitStack() as stack:
        first = stack.enter_context(ExitStack())
        first.enter_context(backend(18081, result))
        stack.enter_context(backend(18082, result))
        if args.direct:
            print("Direct requests (no proxy)")
            for port in (18081, 18082):
                if read_plan(port, result) != f"{HOST}:{port}":
                    raise RuntimeError("Неверный идентификатор обработчика")
            return
        stack.enter_context(proxy())
        before = [read_plan(18080, result) for _ in range(4)]
        if (set(before) != {f"{HOST}:18081", f"{HOST}:18082"}
                or any(a == b for a, b in zip(before, before[1:]))):
            raise RuntimeError("Обработчики не чередуются")
        first.close()
        print("Stopped 127.0.0.1:18081")
        after = [read_plan(18080, result) for _ in range(4)]
        if after != [f"{HOST}:18082"] * 4:
            raise RuntimeError("Ошибка переключения на второй обработчик")


if __name__ == "__main__":
    main()
