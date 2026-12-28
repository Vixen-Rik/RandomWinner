"""Проверка готового архива на Windows (запускается в CI).

Распаковывает архив, запускает .bat с вымышленной базой, входит, загружает
вторую копию и заменяет ею данные. Настоящие данные не используются.
"""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent.parent
URL = "http://127.0.0.1:8020"
PASSWORD = secrets.token_urlsafe(16)

sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "backend" / "tests")]


def make_copy(path: Path, people: int) -> None:
    from app.services.auth import hash_password
    from test_backup_transfer import _fill

    _fill(path, people)
    connection = sqlite3.connect(path)
    connection.execute("UPDATE admins SET password_hash = ?", (hash_password(PASSWORD),))
    connection.commit()
    connection.close()


def call(path: str, token: str = "", body: bytes | None = None,
         content_type: str = "application/json", method: str | None = None):
    request = urllib.request.Request(URL + path, data=body, method=method, headers={
        "X-Session-Token": token, "Content-Type": content_type})
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.headers, response.read()


def login() -> str:
    body = json.dumps({"username": "admin", "password": PASSWORD}).encode()
    return json.loads(call("/api/auth/login", body=body)[1])["token"]


def participants(token: str) -> int:
    return json.loads(call("/api/raffles/stats/dashboard", token)[1])["participants_total"]


def command(app: Path) -> list[str]:
    if os.name == "nt":
        return ["cmd", "/c", str(app / "Запустить RandomWinner.bat")]
    return [sys.executable, str(app / "windows" / "start.py")]


def check(app: Path) -> None:
    for _ in range(240):
        try:
            call("/api/health")
            break
        except (urllib.error.URLError, OSError):
            time.sleep(1)
    else:
        raise AssertionError("Приложение не запустилось.")

    script = next((app / "frontend" / "dist" / "assets").glob("*.js")).name
    headers, _ = call(f"/assets/{script}")
    assert "javascript" in headers["Content-Type"], headers["Content-Type"]

    token = login()
    assert participants(token) == 2
    call("/api/settings", token)

    other = app.parent / "other.db"
    make_copy(other, 7)
    boundary = uuid.uuid4().hex
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="other.db"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n").encode()
    body += other.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    uploaded = json.loads(call("/api/backups/upload", token, body,
                               f"multipart/form-data; boundary={boundary}")[1])
    assert uploaded["participants"] == 7
    call(f"/api/backups/{uploaded['id']}/restore?confirm_name={uploaded['filename']}",
         token, method="POST")

    token = login()
    assert participants(token) == 7
    backups = json.loads(call("/api/backups", token)[1])
    safety = next(item for item in backups if item["kind"] == "pre-restore")
    _, content = call(f"/api/backups/{safety['id']}/download", token)
    assert content.startswith(b"SQLite format 3")
    print("Запуск, вход, загрузка и замена базы работают.")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="Проверка RandomWinner ", ignore_cleanup_errors=True) as folder:
        with ZipFile(ROOT / "release" / "RandomWinner-Windows.zip") as archive:
            archive.extractall(folder)
        app = Path(folder) / "RandomWinner"
        make_copy(app / "raffle_backup_20260101_000000_000000.db", 2)
        log = Path(folder) / "console.txt"
        with log.open("wb") as output:
            process = subprocess.Popen(command(app), stdin=subprocess.DEVNULL, stdout=output,
                                       stderr=subprocess.STDOUT, start_new_session=True)
            try:
                check(app)
            except urllib.error.HTTPError as error:
                print(error.url, error.code, error.read().decode("utf-8", "replace"))
                raise
            finally:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], check=False)
                else:
                    os.killpg(process.pid, 15)
                process.wait(timeout=20)
                print("--- окно приложения ---")
                print(log.read_text(encoding="utf-8", errors="replace"))
                app_log = app / "data" / "app.log"
                if app_log.exists():
                    print("--- app.log ---")
                    print(app_log.read_text(encoding="utf-8", errors="replace")[-6000:])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
