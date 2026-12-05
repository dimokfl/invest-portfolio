"""Local update channel for versioned Companion installations."""
from dataclasses import dataclass
import hashlib
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory

from .companion_install import EXE, activate, install, installation_lock, plain, version_name


PACKAGE = re.compile(r'Investments-Companion-(\d+\.\d+\.\d+(?:-beta)?)-windows-x64\.zip')


def version_tuple(version):
    base, suffix, _ = version_name(version).partition('-')
    return (*map(int, base.split('.')), not suffix)


def install_root(executable, version):
    executable = executable.resolve()
    folder = executable.parent
    apps = folder.parent
    root = apps.parent
    if (executable.name != EXE or folder.name != version or apps.name != 'App'
            or not (folder / 'manifest.json').is_file() or not (root / 'current-version.txt').is_file()):
        return None
    return root


def active_version(root):
    return version_name(plain(root / 'current-version.txt').read_text(encoding='ascii').strip())


def installed_executable(root, version):
    path = plain(plain(plain(root / 'App') / version_name(version)) / EXE)
    if not path.is_file() or not plain(path.with_name('manifest.json')).is_file():
        raise ValueError('Файлы выбранной версии отсутствуют.')
    return path


@dataclass(frozen=True)
class LocalPackage:
    filename: str
    version: str
    sha256: str


def find_package(root, current):
    folder = plain(root / 'Update')
    folder.mkdir(exist_ok=True)
    packages = []
    for path in folder.glob('*.zip'):
        match = PACKAGE.fullmatch(path.name)
        if not match or version_tuple(match[1]) <= version_tuple(current):
            continue
        plain(path)
        checksum = plain(path.with_suffix('.zip.sha256'))
        if not checksum.is_file():
            continue
        with checksum.open(encoding='ascii') as stream:
            line = stream.read(512).strip()
        digest, _, filename = line.partition('  ')
        if not re.fullmatch(r'[\da-fA-F]{64}', digest) or filename != path.name:
            raise ValueError('В файле SHA-256 не указана контрольная сумма этого пакета.')
        packages.append(LocalPackage(path.name, match[1], digest.lower()))
    return max(packages, key=lambda package: version_tuple(package.version), default=None)


def apply_package(root, current, package):
    match = PACKAGE.fullmatch(package.filename)
    if not match or match[1] != package.version or version_tuple(package.version) <= version_tuple(current):
        raise ValueError('Пакет должен содержать более новую версию Companion.')
    source = plain(plain(root / 'Update') / package.filename)
    if not source.is_file() or source.stat().st_size > 1024**3:
        raise ValueError('Пакет недоступен или превышает допустимый размер.')
    with installation_lock(root):
        if active_version(root) != current:
            raise ValueError('Активная версия Companion изменилась. Запустите приложение снова.')
        with TemporaryDirectory(prefix='update-', dir=root) as folder:
            staged = Path(folder) / package.filename
            with source.open('rb') as original, staged.open('xb') as copy:
                shutil.copyfileobj(original, copy)
            with staged.open('rb') as copy:
                if hashlib.file_digest(copy, 'sha256').hexdigest() != package.sha256:
                    raise ValueError('Контрольная сумма ZIP не совпала. Установка отменена.')
            return install(root, staged, expected_version=package.version)


def restore_version(root, expected, previous):
    with installation_lock(root):
        if active_version(root) == expected:
            installed_executable(root, previous)
            activate(root, previous)
