"""Windows folders and elevation for machine-wide Companion installations."""
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import subprocess

SEE_MASK_NOCLOSEPROCESS = 0x00000040
SEE_MASK_NOASYNC = 0x00000100


def known_folder(csidl):
    buffer = c.create_unicode_buffer(32768)
    result = c.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buffer)
    if result:
        raise OSError('Windows не вернула путь к системной папке.')
    return Path(buffer.value)


def machine_root():
    return known_folder(0x26) / 'Investments Companion'


def profile_folder():
    return known_folder(0x1c) / 'Investments Companion' / 'ProgramFiles Profile'


def desktop_shortcut(executable):
    shortcut = known_folder(0x19) / 'Investments Companion.lnk'
    script = (
        '$ErrorActionPreference="Stop";'
        '$config=$input | Out-String | ConvertFrom-Json;'
        '$link=(New-Object -ComObject WScript.Shell).CreateShortcut($config.shortcut);'
        '$link.TargetPath=$config.executable;'
        '$link.WorkingDirectory=$config.folder;'
        '$link.Description="Investments Companion";$link.Save()'
    )
    command = known_folder(0x25) / 'WindowsPowerShell/v1.0/powershell.exe'
    subprocess.run([str(command), '-NoProfile', '-NonInteractive', '-Command', script],
                   input=json.dumps({'shortcut': str(shortcut), 'executable': str(executable),
                                     'folder': str(executable.parent)}),
                   encoding='ascii', check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    if not shortcut.is_file():
        raise OSError('Ярлык на рабочем столе не создан.')
    return shortcut


class ShellExecuteInfo(c.Structure):
    _fields_ = [('cbSize', w.DWORD), ('fMask', w.ULONG), ('hwnd', w.HWND),
                ('lpVerb', w.LPCWSTR), ('lpFile', w.LPCWSTR), ('lpParameters', w.LPCWSTR),
                ('lpDirectory', w.LPCWSTR), ('nShow', w.INT), ('hInstApp', w.HINSTANCE),
                ('lpIDList', c.c_void_p), ('lpClass', w.LPCWSTR), ('hkeyClass', w.HKEY),
                ('dwHotKey', w.DWORD), ('hIcon', w.HANDLE), ('hProcess', w.HANDLE)]


def elevate_and_wait(executable, arguments):
    shell = c.WinDLL('shell32', use_last_error=True)
    kernel = c.WinDLL('kernel32', use_last_error=True)
    shell.ShellExecuteExW.argtypes = [c.POINTER(ShellExecuteInfo)]
    shell.ShellExecuteExW.restype = w.BOOL
    kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    kernel.GetExitCodeProcess.argtypes = [w.HANDLE, c.POINTER(w.DWORD)]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    # Qt has already left its event loop when the updater requests elevation.
    request = ShellExecuteInfo(cbSize=c.sizeof(ShellExecuteInfo),
                               fMask=SEE_MASK_NOCLOSEPROCESS | SEE_MASK_NOASYNC, lpVerb='runas',
                               lpFile=str(executable), lpParameters=subprocess.list2cmdline(arguments),
                               lpDirectory=str(executable.parent), nShow=1)
    reset_key = 'PYINSTALLER_RESET_ENVIRONMENT'
    previous = os.environ.get(reset_key)
    os.environ[reset_key] = '1'
    try:
        if not shell.ShellExecuteExW(c.byref(request)):
            raise c.WinError(c.get_last_error())
    finally:
        if previous is None:
            os.environ.pop(reset_key, None)
        else:
            os.environ[reset_key] = previous
    try:
        code = w.DWORD()
        if kernel.WaitForSingleObject(request.hProcess, 0xffffffff) != 0 or not kernel.GetExitCodeProcess(request.hProcess, c.byref(code)):
            raise c.WinError(c.get_last_error())
        return code.value
    finally:
        kernel.CloseHandle(request.hProcess)
