"""Build from a verified source ZIP; never from an owner's data directory."""
import argparse
import ast
import hashlib
import importlib.metadata
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def validate_qt_dependencies(internal):
    import pefile
    files = {p.name.lower(): p for p in internal.rglob('*') if p.suffix.lower() in ('.dll', '.pyd')}
    exports = {}
    for name in ('qtwidgets.pyd', 'qtgui.pyd', 'qtcore.pyd', 'qt6widgets.dll', 'qt6gui.dll', 'qt6core.dll'):
        source = pefile.PE(str(files[name]), fast_load=True)
        source.parse_data_directories(directories=[1])
        for library in getattr(source, 'DIRECTORY_ENTRY_IMPORT', []):
            dependency = files.get(library.dll.decode().lower())
            if dependency is None:continue  # Windows system libraries stay external.
            if dependency not in exports:
                target = pefile.PE(str(dependency), fast_load=True, max_symbol_exports=65536)
                target.parse_data_directories(directories=[0])
                exports[dependency] = {s.name for s in target.DIRECTORY_ENTRY_EXPORT.symbols}
                target.close()
            if any(symbol.name and symbol.name not in exports[dependency] for symbol in library.imports):
                raise RuntimeError(f'Incompatible bundled dependency: {name} -> {dependency.name}')
        source.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source-archive', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--broker-trust', type=Path, help='Directory with the audited public certificate and CRLs')
    args = parser.parse_args()
    source_archive = args.source_archive.resolve()
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(output)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'invest_portfolio'))
    from tools.release_pipeline import verify_archive, check_source
    verify_archive(source_archive)
    output.mkdir(parents=True)
    source = output / 'source'
    with zipfile.ZipFile(source_archive) as archive:
        archive.extractall(source)
    # Fail before packaging if the builder cannot see the locked application runtime.
    _, runtime = check_source(source)
    module = ast.parse((source / 'tools/companion_release.py').read_text(encoding='utf8'))
    version = next(ast.literal_eval(node.value) for node in module.body if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'VERSION' for t in node.targets))
    if not isinstance(version, str) or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9.]+)?', version):
        raise ValueError('Unsafe release version')
    command = [sys.executable, '-B', '-m', 'PyInstaller', '--noconfirm', '--clean', '--onedir', '--windowed',
               '--name', 'InvestmentsCompanion', '--distpath', str(output / 'dist'), '--workpath', str(output / 'work'),
               '--specpath', str(output), '--paths', str(source), '--add-data', f'{source / "assets"};assets',
               '--collect-data', 'tzdata', '--exclude-module', 'PySide6', '--exclude-module', 'PyQt5',
               '--exclude-module', 'tkinter', str(source / 'tools/companion_release.py')]
    if (icon_path := source / 'assets' / 'investments.ico').is_file():
        command[6:6] = ['--icon', str(icon_path)]
    # Do not let unrelated Codex/Poppler binaries on PATH shadow Windows ICU.
    from PyQt6.QtCore import QLibraryInfo
    windows = Path(os.environ.get('WINDIR', 'C:/Windows'))
    environment = dict(os.environ)
    environment['PATH'] = os.pathsep.join(map(str, (windows / 'System32', windows, Path(sys.base_prefix), Path(sys.base_prefix) / 'DLLs', QLibraryInfo.path(QLibraryInfo.LibraryPath.BinariesPath))))
    for key in ('QT_PLUGIN_PATH', 'QT_QPA_PLATFORM_PLUGIN_PATH', 'PYTHONHOME', 'PYTHONPATH'):
        environment.pop(key, None)
    with (output / 'build.log').open('w', encoding='utf8') as log:
        subprocess.run(command, cwd=source, env=environment, stdout=log, stderr=subprocess.STDOUT, check=True)
    dist = output / 'dist/InvestmentsCompanion'
    validate_qt_dependencies(dist / '_internal')
    if args.broker_trust:
        from features.portfolio._cash40.tinvest_candidate_transport import root_only_context
        names = ('russian_trusted_root_ca.candidate.pem', 'chain-crls.pem')
        public_files = [(args.broker_trust / name).read_bytes() for name in names]
        root_only_context(*public_files)
        trust = dist / 'broker-valuation-module-20261116/trust'
        trust.mkdir(parents=True)
        for name, public_bytes in zip(names, public_files):
            (trust / name).write_bytes(public_bytes)
    shutil.copyfile(source / 'RELEASE_README.md', dist / 'README.md')
    with (dist / 'README.md').open('a', encoding='utf8') as instructions:
        instructions.write('\n## Classic\nСсылка «Открыть Classic» внизу меню запускает прежний интерфейс на отдельной временной копии. Для постоянного ведения записей используйте существующее рабочее приложение.\n')
    source_dir = dist / 'source'
    source_dir.mkdir()
    shutil.copyfile(source_archive, source_dir / 'InvestFolio-source.zip')
    notices = dist / 'third-party-notices'
    notices.mkdir()
    for package in runtime['packages']:
        distribution = importlib.metadata.distribution(package)
        for relative in distribution.files or ():
            if 'licenses' in relative.parts or relative.name in ('LICENSE', 'LICENSE.txt', 'COPYING', 'METADATA'):
                origin = Path(distribution.locate_file(relative))
                if origin.is_file():
                    target = notices / package / str(relative).replace('..', '_')
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(origin, target)
    python_license = Path(sys.base_prefix) / 'LICENSE.txt'
    if python_license.is_file():shutil.copyfile(python_license, notices / 'Python-LICENSE.txt')
    manifest = {'version': version, 'source_archive_sha256': digest(source_archive),
                'builder': subprocess.check_output([sys.executable, '-m', 'PyInstaller', '--version'], text=True).strip(), 'runtime': runtime,
                'files': {p.relative_to(dist).as_posix(): digest(p) for p in sorted(dist.rglob('*')) if p.is_file()}}
    if any(p.name.lower() in ('portfolio.db', 'settings.json') for p in dist.rglob('*')):
        raise ValueError('Private profile in distribution')
    (dist / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf8')
    archive = Path(shutil.make_archive(str(output / f'Investments-Companion-{version}-windows-x64'), 'zip', dist.parent, dist.name))
    checksum = digest(archive)
    checksum_line = f'{checksum}  {archive.name}\n'
    (output / 'SHA256.txt').write_text(checksum_line, encoding='ascii')
    archive.with_suffix('.zip.sha256').write_text(checksum_line, encoding='ascii')
    print(json.dumps({'archive': str(archive), 'sha256': checksum, 'files': len(manifest['files'])}))


if __name__ == '__main__':
    main()
