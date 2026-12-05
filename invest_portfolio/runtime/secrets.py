"""Windows current-user DPAPI and the settings secret-field disk contract."""
import base64
import ctypes
from ctypes import wintypes
import json
import os
import re

ENTROPY=b'Investments.settings.secrets.v1'
MAX_SECRET_BYTES=1024*1024
MARKER='$protected'
SCHEME='windows-dpapi-user-v1'


class SecretProtectionError(ValueError):
    def __init__(self):
        super().__init__('Не удалось защитить или открыть секрет. Требуется исходная учётная запись Windows.')


class _Blob(ctypes.Structure):
    _fields_=[('cbData',wintypes.DWORD),('pbData',ctypes.POINTER(ctypes.c_ubyte))]


def _transform(data, *, decrypt):
    if os.name!='nt' or not isinstance(data,bytes) or len(data)>MAX_SECRET_BYTES:
        raise SecretProtectionError()
    crypt=ctypes.WinDLL('crypt32',use_last_error=True)
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.LocalFree.argtypes=[ctypes.c_void_p];kernel.LocalFree.restype=ctypes.c_void_p
    function=crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    function.argtypes=[ctypes.POINTER(_Blob),ctypes.c_void_p,ctypes.POINTER(_Blob),
                       ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(_Blob)]
    function.restype=wintypes.BOOL
    payload=ctypes.create_string_buffer(data)
    entropy=ctypes.create_string_buffer(ENTROPY)
    incoming=_Blob(len(data),ctypes.cast(payload,ctypes.POINTER(ctypes.c_ubyte)))
    extra=_Blob(len(ENTROPY),ctypes.cast(entropy,ctypes.POINTER(ctypes.c_ubyte)))
    outgoing=_Blob()
    try:
        # CRYPTPROTECT_UI_FORBIDDEN; no machine-wide scope or plaintext fallback.
        if not function(ctypes.byref(incoming),None,ctypes.byref(extra),None,None,1,ctypes.byref(outgoing)):
            raise SecretProtectionError()
        if outgoing.cbData>MAX_SECRET_BYTES:
            raise SecretProtectionError()
        return ctypes.string_at(outgoing.pbData,outgoing.cbData)
    finally:
        if outgoing.pbData:
            ctypes.memset(outgoing.pbData,0,outgoing.cbData)
            kernel.LocalFree(ctypes.cast(outgoing.pbData,ctypes.c_void_p))
        ctypes.memset(payload,0,len(payload))


def protect_bytes(data):return _transform(data,decrypt=False)
def unprotect_bytes(data):return _transform(data,decrypt=True)


def is_secret_key(key):
    return isinstance(key,str) and bool(re.search(
        r'(?:^|_)(?:tokens?|password|secret|api_key|private_key)$',key,re.IGNORECASE))


def protect_settings(value):
    """Input is decoded application state; output is a detached disk document."""
    if isinstance(value,list):return [protect_settings(item) for item in value]
    if not isinstance(value,dict):return value
    result={}
    for key,item in value.items():
        if is_secret_key(key) and item is not None and item!='':
            raw=json.dumps(item,ensure_ascii=False,allow_nan=False).encode('utf8')
            result[key]={MARKER:SCHEME,'value':base64.b64encode(protect_bytes(raw)).decode('ascii')}
        else:result[key]=protect_settings(item)
    return result


def unprotect_settings(value, *, without_secrets=False):
    """Legacy plaintext is accepted; explicit removal never attempts decryption."""
    if isinstance(value,list):return [unprotect_settings(item,without_secrets=without_secrets) for item in value]
    if not isinstance(value,dict):return value
    result={}
    for key,item in value.items():
        if is_secret_key(key):
            if without_secrets:
                result[key]=''
            elif isinstance(item,dict) and MARKER in item:
                if set(item)!={MARKER,'value'} or item[MARKER]!=SCHEME or not isinstance(item['value'],str):
                    raise SecretProtectionError()
                try:
                    if len(item['value'])>MAX_SECRET_BYTES*2:raise ValueError()
                    raw=base64.b64decode(item['value'],validate=True)
                    decoded=unprotect_bytes(raw)
                    result[key]=json.loads(decoded)
                    json.dumps(result[key],allow_nan=False)
                except (ValueError,TypeError,UnicodeError):
                    raise SecretProtectionError() from None
            else:result[key]=unprotect_settings(item,without_secrets=without_secrets)
        else:result[key]=unprotect_settings(item,without_secrets=without_secrets)
    return result
