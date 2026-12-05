"""Shared per-user installation operations for Companion on Windows."""
from contextlib import contextmanager
import hashlib
import json
import msvcrt
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
from time import sleep
from uuid import uuid4
from zipfile import ZipFile


EXE = 'InvestmentsCompanion.exe'
PREFIX = 'InvestmentsCompanion/'
LAUNCHER = r"""@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
set "version="
set /p "version="<"current-version.txt"
if not defined version exit /b 1
set "app=%~dp0App\%version%\InvestmentsCompanion.exe"
if not exist "%app%" exit /b 1
set "profile=--new-profile"
if exist "%~dp0Data\portfolio.db" set "profile=--data-dir"
start "" "%app%" %profile% "%~dp0Data"
"""


def version_name(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d+\.\d+\.\d+(?:-beta)?', value):
        raise ValueError('Недопустимая версия Companion.')
    return value


def plain(path):
    try:
        attributes = path.lstat().st_file_attributes
    except FileNotFoundError:
        return path
    if attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError('Папка установки содержит перенаправление.')
    return path


@contextmanager
def installation_lock(root):
    root.mkdir(parents=True, exist_ok=True)
    with plain(root / 'setup.lock').open('ab+') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def activate(root, version):
    current = plain(root / 'current-version.txt')
    temporary = plain(root / 'current-version.pending')
    temporary.write_text(version_name(version), encoding='ascii')
    temporary.replace(current)


def verified(path, expected):
    with plain(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest() == expected


def move(source, destination):
    # Windows can briefly hold a newly created executable open during inspection.
    for attempt in range(8):
        try:
            source.rename(destination)
            return
        except OSError as error:
            if attempt == 7 or getattr(error, 'winerror', None) not in (5, 32, 33) or destination.exists():
                raise
            sleep(0.25 * (attempt + 1))


@contextmanager
def staging_folder(apps):
    stage = apps / ('staging-' + uuid4().hex)
    stage.mkdir()
    try:
        yield stage
    finally:
        if stage.exists() and plain(stage).resolve().parent == apps.resolve():
            shutil.rmtree(stage)


def install(root, payload, *, expected_version=None):
    apps = plain(root / 'App')
    apps.mkdir(exist_ok=True)
    plain(root / 'Update').mkdir(exist_ok=True)
    launcher = plain(root / 'Open Companion.cmd')
    with ZipFile(payload) as archive:
        manifest_entry = archive.getinfo(PREFIX + 'manifest.json')
        if manifest_entry.file_size > 2 * 1024 * 1024:
            raise ValueError('Описание пакета слишком большое.')
        raw_manifest = archive.read(manifest_entry)
        manifest = json.loads(raw_manifest)
        version = version_name(manifest['version'])
        files = manifest['files']
        if expected_version is not None and version != expected_version:
            raise ValueError('Версия внутри пакета не совпадает с его именем.')
        if not isinstance(files, dict) or EXE not in files:
            raise ValueError('В комплекте отсутствует приложение Companion.')
        target = plain(apps / version)
        if len({name.casefold() for name in files}) != len(files):
            raise ValueError('В пакете есть повторяющиеся пути.')
        total_size = 0
        with staging_folder(apps) as stage:
            for relative, expected in files.items():
                parts = PurePosixPath(relative).parts
                if (not parts or relative != '/'.join(parts)
                        or any(part in ('.', '..', '/') or part.endswith(('.', ' ')) or os.path.isreserved(part)
                               for part in parts)):
                    raise ValueError('Недопустимый путь в комплекте.')
                member = archive.getinfo(PREFIX + relative)
                total_size += member.file_size
                if total_size > 2 * 1024**3:
                    raise ValueError('Размер пакета превышает допустимый.')
                destination = stage.joinpath(*parts)
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source, destination.open('xb') as output:
                    shutil.copyfileobj(source, output)
                if not verified(destination, expected):
                    raise ValueError('Контрольная сумма файла не совпала.')
            (stage / 'manifest.json').write_bytes(raw_manifest)
            if target.exists():
                for relative, expected in files.items():
                    parent = target
                    parts = PurePosixPath(relative).parts
                    for part in parts:
                        parent = plain(parent / part)
                    if not verified(parent, expected):
                        raise ValueError('Уже установленная версия повреждена.')
            else:
                move(stage, target)
        launcher.write_text(LAUNCHER, encoding='ascii')
        activate(root, version)
        return target / EXE
