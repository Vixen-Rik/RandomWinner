"""Собрать release/RandomWinner-Windows.zip. Нужен готовый frontend/dist.

В архив попадает только явно перечисленное: база, .env и копии
с данными покупателей в него не входят.
"""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "windows"
OUTPUT = ROOT / "release" / "RandomWinner-Windows.zip"


def windows_text(path: Path, bom: bool) -> bytes:
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\n", "\r\n")
    return text.encode("utf-8-sig" if bom else "utf-8")


def main() -> None:
    dist = ROOT / "frontend" / "dist"
    if not (dist / "index.html").exists():
        raise SystemExit("Сначала выполните npm run build в папке frontend.")
    files = [
        ROOT / "backend" / "requirements.txt",
        HERE / "start.py", HERE / "constraints.txt",
        *sorted((ROOT / "backend" / "app").rglob("*.py")),
        *sorted(p for p in dist.rglob("*") if p.is_file() and p.name != ".DS_Store"),
    ]
    OUTPUT.parent.mkdir(exist_ok=True)
    with ZipFile(OUTPUT, "w", ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, f"RandomWinner/{path.relative_to(ROOT).as_posix()}")
        # cmd.exe не понимает BOM, а старому Блокноту он нужен.
        for name, bom in (("Запустить RandomWinner.bat", False), ("ИНСТРУКЦИЯ.txt", True)):
            archive.writestr(f"RandomWinner/{name}", windows_text(HERE / name, bom))
    print(f"{OUTPUT} ({OUTPUT.stat().st_size // 1024} КБ, файлов: {len(files) + 2})")


if __name__ == "__main__":
    main()
