"""Запуск RandomWinner на Windows. Вызывается из «Запустить RandomWinner.bat».

Первый проход (системный Python) готовит окружение backend/.venv,
второй (--serve, уже из окружения) подставляет базу и запускает сервер.
"""
from __future__ import annotations

import hashlib
import ipaddress
import logging
import mimetypes
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
DATA = ROOT / "data"
VENV = BACKEND / ".venv"
VENV_PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
REQUIREMENTS = BACKEND / "requirements.txt"
CONSTRAINTS = ROOT / "windows" / "constraints.txt"
PORT = 8020
URL = f"http://127.0.0.1:{PORT}"


class LaunchError(Exception):
    """Ошибка с понятным пользователю текстом."""


def install() -> None:
    """Создать окружение и поставить библиотеки, если это ещё не сделано."""
    wanted = hashlib.sha256(
        REQUIREMENTS.read_bytes() + CONSTRAINTS.read_bytes() + sys.version.encode()
    ).hexdigest()
    marker = VENV / "installed.txt"
    if VENV_PYTHON.exists() and marker.exists() and marker.read_text() == wanted:
        return
    print("Первый запуск: устанавливаю библиотеки. Нужен интернет, это займёт несколько минут.")
    steps = (
        ([sys.executable, "-m", "venv", "--clear", str(VENV)],
         "Не удалось подготовить Python. Переустановите его по инструкции и запустите ещё раз."),
        ([str(VENV_PYTHON), "-m", "pip", "install", "--disable-pip-version-check", "-q",
          "-r", str(REQUIREMENTS), "-c", str(CONSTRAINTS)],
         "Не удалось установить библиотеки. Проверьте интернет и запустите ещё раз."),
    )
    for command, problem in steps:
        if subprocess.run(command).returncode:
            raise LaunchError(problem)
    marker.write_text(wanted)
    print("Библиотеки установлены.")


def prepare_database() -> None:
    """При первом запуске взять самую новую копию, лежащую рядом с файлом запуска."""
    target = DATA / "raffle.db"
    if target.exists():
        return
    copies = sorted(ROOT.glob("raffle_backup_*.db"), key=lambda path: path.name)
    if not copies:
        raise LaunchError(
            "Не найдена база с участниками.\n"
            "Положите файл raffle_backup_....db в эту папку и запустите ещё раз:\n"
            f"{ROOT}")
    from app.services.backup import _inspect_uploaded_database

    source = copies[-1]
    DATA.mkdir(exist_ok=True)
    draft = DATA / "raffle.db.new"
    shutil.copyfile(source, draft)
    try:
        summary = _inspect_uploaded_database(str(draft))
        os.replace(draft, target)
    except ValueError as error:
        raise LaunchError(f"Файл {source.name} не подходит: {error}") from error
    finally:
        draft.unlink(missing_ok=True)
    print(f"База взята из файла {source.name}")
    print(f"Розыгрышей: {summary['raffles']}, участников: {summary['participants']}, "
          f"номерков: {summary['tickets']}")


def is_running() -> bool:
    try:
        with urllib.request.urlopen(f"{URL}/api/health", timeout=2) as response:
            return response.status == 200 and "Aroma" in response.read().decode("utf-8")
    except (OSError, ValueError):
        return False


def port_is_busy() -> bool:
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", PORT)) == 0


def home_addresses(found: list[str]) -> list[str]:
    """Оставить адреса домашних сетей: VPN и служебные телефону не подойдут."""
    networks = [ipaddress.ip_network(net) for net in
                ("192.168.0.0/16", "10.0.0.0/8", "172.16.0.0/12")]
    result: list[str] = []
    for network in networks:
        for ip in found:
            if ipaddress.ip_address(ip) in network and ip not in result:
                result.append(ip)
    return result


def local_ips() -> list[str]:
    found: list[str] = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            # UDP-connect только выбирает маршрут и ничего не отправляет.
            probe.connect(("192.0.2.1", 9))
            found.append(probe.getsockname()[0])
        except OSError:
            pass
    try:
        found += socket.gethostbyname_ex(socket.gethostname())[2]
    except OSError:
        pass
    return home_addresses(found)


def announce() -> None:
    for _ in range(60):
        if is_running():
            break
        time.sleep(0.5)
    else:
        return
    addresses = local_ips()
    print()
    print("==================================")
    print(" RANDOM WINNER ГОТОВ К РАБОТЕ")
    print("==================================")
    print(f"На этом ноутбуке: {URL}")
    if addresses:
        print("На телефоне в той же сети Wi-Fi:")
        for ip in addresses:
            print(f"  http://{ip}:{PORT}")
    print()
    print("Не закрывайте это окно, пока пользуетесь приложением.")
    print("Для остановки нажмите Ctrl + C.")
    webbrowser.open(URL)


def serve() -> None:
    if is_running():
        print("Приложение уже запущено, открываю его в браузере.")
        webbrowser.open(URL)
        return
    if port_is_busy():
        raise LaunchError(f"Порт {PORT} занят другой программой. Перезагрузите ноутбук и попробуйте снова.")
    if not (ROOT / "frontend" / "dist" / "index.html").exists():
        raise LaunchError("В папке не хватает файлов приложения. Распакуйте архив заново.")

    DATA.mkdir(exist_ok=True)
    # Журнал пишем в файл: выделение текста мышью в окне Windows
    # приостанавливает вывод и вместе с ним мог бы замереть сервер.
    logging.basicConfig(
        filename=DATA / "app.log", encoding="utf-8", level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    # В реестре Windows для .js бывает указан text/plain, тогда страница пустая.
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("text/css", ".css")
    mimetypes.add_type("image/svg+xml", ".svg")

    os.chdir(BACKEND)
    sys.path.insert(0, str(BACKEND))
    prepare_database()

    import uvicorn
    from app.main import app

    print("Запускаю приложение...")
    threading.Thread(target=announce, daemon=True).start()
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_config=None, access_log=False)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    try:
        if "--serve" in sys.argv:
            serve()
            return 0
        install()
        return subprocess.run([str(VENV_PYTHON), str(Path(__file__).resolve()), "--serve"]).returncode
    except LaunchError as error:
        print(f"\nОшибка: {error}")
        return 1
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
