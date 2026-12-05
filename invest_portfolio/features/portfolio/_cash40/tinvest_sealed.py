"""Local Windows user-scope DPAPI. No token, fallback, export or OS policy changes."""
import ctypes
from ctypes import wintypes
import os

class SealError(ValueError):pass

class Blob(ctypes.Structure):
    _fields_=[('length',wintypes.DWORD),('data',ctypes.POINTER(ctypes.c_ubyte))]

def _input(value):
    if type(value) is not bytes or len(value)>32*1024*1024:raise SealError('seal_size')
    buffer=ctypes.create_string_buffer(value)
    return buffer,Blob(len(value),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte)))

def transform(value,entropy,*,decrypt=False):
    if os.name!='nt':raise SealError('seal_platform')
    source,ib=_input(value);context,eb=_input(entropy);out=Blob()
    crypt=ctypes.WinDLL('crypt32',use_last_error=True);kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.LocalFree.argtypes=[ctypes.c_void_p];kernel.LocalFree.restype=ctypes.c_void_p
    function=crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    function.argtypes=[ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.c_void_p,wintypes.DWORD,ctypes.POINTER(Blob)]
    function.restype=wintypes.BOOL
    try:
        if not function(ctypes.byref(ib),None,ctypes.byref(eb),None,None,1,ctypes.byref(out)):
            raise SealError('seal_failed')
        return ctypes.string_at(out.data,out.length)
    finally:
        if out.data:
            ctypes.memset(out.data,0,out.length);kernel.LocalFree(out.data)
        ctypes.memset(source,0,len(source));ctypes.memset(context,0,len(context))

def protect(value,entropy):return transform(value,entropy)
def unprotect(value,entropy):return transform(value,entropy,decrypt=True)
