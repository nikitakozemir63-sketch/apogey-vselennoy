#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Сборка готовой версии «Апогей Вселенной» для игроков (PyInstaller onefile).

Запуск:
    python build_release.py

Результат в dist_release/:
    ApogeyVselennoy/ApogeyVselennoy.exe — готовая игра одним файлом (без Python)
    ApogeyVselennoy/README.txt          — инструкция для игрока
    ApogeyVselennoy/space_shooter_icon.ico
    ApogeyVselennoy_v1.0.zip            — архив для отправки
"""
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
APP_NAME = "ApogeyVselennoy"
VERSION = "1.0"
DIST_ROOT = os.path.join(ROOT, "dist_release")
BUILD_ROOT = os.path.join(ROOT, "build", "release")
RELEASE_DIR = os.path.join(DIST_ROOT, APP_NAME)
ZIP_PATH = os.path.join(DIST_ROOT, "%s_v%s.zip" % (APP_NAME, VERSION))


def run_pyinstaller():
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onefile", "--windowed",
        "--name", APP_NAME,
        "--icon", os.path.join(ROOT, "space_shooter_icon.ico"),
        "--add-data", os.path.join(ROOT, "space_shooter_icon.png") + os.pathsep + ".",
        "--distpath", os.path.join(BUILD_ROOT, "dist"),
        "--workpath", os.path.join(BUILD_ROOT, "work"),
        "--specpath", os.path.join(BUILD_ROOT, "spec"),
        os.path.join(ROOT, "space_shooter.py"),
    ]
    print("PyInstaller:", " ".join(cmd))
    subprocess.check_call(cmd, cwd=ROOT)


def main():
    if not os.path.exists(os.path.join(ROOT, "space_shooter.py")):
        print("Не найден space_shooter.py")
        return 1
    run_pyinstaller()
    exe_src = os.path.join(BUILD_ROOT, "dist", APP_NAME + ".exe")
    if not os.path.exists(exe_src):
        print("Сборка не создала exe:", exe_src)
        return 1
    if os.path.isdir(RELEASE_DIR):
        shutil.rmtree(RELEASE_DIR)
    os.makedirs(RELEASE_DIR, exist_ok=True)
    exe_dst = os.path.join(RELEASE_DIR, APP_NAME + ".exe")
    shutil.copy2(exe_src, exe_dst)
    # README для игрока: пишем в UTF-8 с BOM, чтобы старый «Блокнот» тоже понял
    with open(os.path.join(ROOT, "RELEASE_README.txt"), "r", encoding="utf-8") as f:
        readme_text = f.read()
    with open(os.path.join(RELEASE_DIR, "README.txt"), "w", encoding="utf-8-sig") as f:
        f.write(readme_text)
    shutil.copy2(os.path.join(ROOT, "space_shooter_icon.ico"),
                 os.path.join(RELEASE_DIR, "space_shooter_icon.ico"))
    # архив для отправки
    if os.path.exists(ZIP_PATH):
        os.remove(ZIP_PATH)
    with zipfile.ZipFile(ZIP_PATH, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(os.listdir(RELEASE_DIR)):
            zf.write(os.path.join(RELEASE_DIR, name), os.path.join(APP_NAME, name))
    print("Готово:")
    print("  exe: %s (%.1f МБ)" % (exe_dst, os.path.getsize(exe_dst) / (1024 * 1024)))
    print("  zip: %s (%.1f МБ)" % (ZIP_PATH, os.path.getsize(ZIP_PATH) / (1024 * 1024)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
