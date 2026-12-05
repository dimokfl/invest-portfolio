"""Connect Companion to the verified, separate T-Invest source profiles."""
from hashlib import file_digest
from pathlib import Path
import os
import re
from subprocess import Popen
import subprocess
from threading import Thread, Timer


PROFILE_SLOTS = {
    'broker-cash-test-profile': ('Облигационный', 'bond'),
    'broker-stock-test-profile-20261116': ('Акционный', 'stock'),
    'broker-iis-test-profile-20261116': ('ИИС', 'iis'),
}
BOND = {
    'broker-cash-module-20261115/Launch-Pilot.ps1':
        '885d065f34f7bf7ecb848011c7fa4904e4e2901c498ccf982db5a8037b3e1561',
    'broker-cash-module-20261115/cash-module40-files.sha256':
        'a79d08583116c233fd80e9a6ab1a5767ca39a0a2ed8a58c18ad5d807b022d6f8',
}
STOCK_AND_IIS = {
    'broker-valuation-launcher-20261116/Launch-Account.ps1':
        'b9396fa61e165ee2c012455ee2d64891e99b3d6f3f1f2a5c76c5ba472bfd2d45',
    'broker-valuation-module-20261116/cash-module40-files.sha256':
        'd83f474f4aab409d100f87d236341c002bca59ee59bd21d48949647bd1a9007d',
}
REFRESHED_ROOT = 'companion-broker-20261118'
REFRESHED_PINS = {
    'broker-cash-module-20261115/cash-module40-files.sha256':
        'abe9639cb48c8187ba904b4c37b666dcbac9ee6dab7c7e988201b73600d27530',
    'broker-valuation-module-20261116/cash-module40-files.sha256':
        '79594713c4049881be501995ebd15e659ed838ff45b5501d8d95e6e49ebfcfa3',
    'broker-valuation-launcher-20261116/Launch-Account.ps1':
        'f28b227f3f7deaa002088761429fa88aecb94df463f9f9cf41e9e6f35d593f98',
}
APPROVED_BOND_ADAPTER = re.compile(rb'^\s*([1-9][0-9]*)[^\r\n]+ IPv4 192\.168\.1\.144, [^0-9\r\n]+16\s*$')


def launcher_command(root, label, link, *, direct=False):
    """Return a command only when the local account matches the fixed module slot."""
    if os.name != 'nt' or root is None or not isinstance(link, dict):
        raise ValueError('Модуль подключения недоступен.')
    try:
        root, profile = Path(root), Path(link['profile'])
        if any(not path.is_absolute() or path.drive.startswith('\\\\') for path in (root, profile)):
            raise ValueError()
        root = root.resolve(strict=True)
        profile = profile.resolve(strict=True)
        expected_label, slot = PROFILE_SLOTS[profile.name]
        if profile.parent != root or expected_label != label:
            raise ValueError()
        package = BOND if slot == 'bond' else STOCK_AND_IIS
        for relative, expected in package.items():
            if root.name == REFRESHED_ROOT:
                expected = REFRESHED_PINS.get(relative, expected)
            path = root / relative
            if path.resolve(strict=True) != path:
                raise ValueError()
            with path.open('rb') as stream:
                if file_digest(stream, 'sha256').hexdigest() != expected:
                    raise ValueError()
    except (KeyError, OSError, RuntimeError, TypeError, ValueError):
        raise ValueError('Не удалось подтвердить модуль для этого счёта.') from None
    powershell = Path(os.environ.get('SystemRoot', 'C:/Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    script = root / next(iter(package))
    choose_adapter = slot == 'bond' and direct
    arguments = [str(powershell), '-NoProfile']
    if not choose_adapter:
        arguments.append('-NonInteractive')
    arguments += ['-File', str(script)]
    if slot == 'bond':
        arguments += ['-Route', 'Direct' if choose_adapter else 'System']
    else:
        arguments += ['-Slot', slot]
    return arguments, script.parent, choose_adapter


def open_launcher(root, label, link, *, direct=False, theme='light'):
    arguments, directory, choose_adapter = launcher_command(root, label, link, direct=direct)
    environment = {key: value for key, value in os.environ.items() if key.casefold() != 'psmodulepath'}
    # Companion may be started from PowerShell 7. Its module path does not
    # necessarily include the Windows PowerShell modules used by these launchers.
    environment['PSModulePath'] = str(Path(arguments[0]).parent / 'Modules')
    environment['INVESTMENTS_BROKER_APPEARANCE'] = 'dark' if theme == 'dark' else 'light'
    if choose_adapter:
        process = Popen(
            arguments, cwd=directory, env=environment, creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        Thread(target=select_bond_adapter, args=(process,), daemon=True).start()
        return process
    return Popen(
        arguments, cwd=directory, env=environment, creationflags=subprocess.CREATE_NO_WINDOW,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def select_bond_adapter(process):
    """Respond to the frozen script only for the previously approved interface."""
    def cancel_selection():
        # EOF makes the launcher's own selector refuse to proceed.
        try:
            process.stdin.close()
        except OSError:
            pass

    timeout = Timer(35, cancel_selection)
    timeout.daemon = True
    timeout.start()
    try:
        with process.stdout:
            for line in process.stdout:
                match = APPROVED_BOND_ADAPTER.fullmatch(line.rstrip(b'\r\n'))
                if match is not None and timeout.is_alive():
                    timeout.cancel()
                    try:
                        process.stdin.write(match[1] + b'\r\n')
                        process.stdin.flush()
                    except (OSError, ValueError):
                        pass
                    finally:
                        cancel_selection()
                    # Keep draining output until the child closes.
                    for _ in process.stdout:
                        pass
                    break
    finally:
        timeout.cancel()
        cancel_selection()
