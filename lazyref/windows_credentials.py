"""Small Windows Credential Manager adapter, scoped to the current Windows user."""

import ctypes
from ctypes import wintypes
import os


CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
ERROR_NOT_FOUND = 1168


class _Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.c_void_p), ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR),
    ]


def _api():
    api = ctypes.WinDLL("advapi32", use_last_error=True)
    pointer = ctypes.POINTER(_Credential)
    api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(pointer)]
    api.CredReadW.restype = wintypes.BOOL
    api.CredWriteW.argtypes = [pointer, wintypes.DWORD]
    api.CredWriteW.restype = wintypes.BOOL
    api.CredFree.argtypes = [ctypes.c_void_p]
    api.CredFree.restype = None
    return api


def read(target: str) -> bytes | None:
    if os.name != "nt":
        return None
    api = _api()
    row = ctypes.POINTER(_Credential)()
    if not api.CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(row)):
        error = ctypes.get_last_error()
        if error == ERROR_NOT_FOUND:
            return None
        raise ctypes.WinError(error)
    try:
        record = row.contents
        if not record.CredentialBlob or not record.CredentialBlobSize:
            raise ValueError("Empty credential in Windows")
        return ctypes.string_at(record.CredentialBlob, record.CredentialBlobSize)
    finally:
        api.CredFree(row)


def create(target: str, raw: bytes):
    if os.name != "nt":
        raise OSError("Windows Credential Manager is required")
    if read(target) is not None:
        raise FileExistsError("Credential already configured")
    api = _api()
    buf = ctypes.create_string_buffer(raw)
    record = _Credential(Type=CRED_TYPE_GENERIC, TargetName=target, UserName="LazyRef",
                         CredentialBlobSize=len(raw), CredentialBlob=ctypes.addressof(buf),
                         Persist=CRED_PERSIST_LOCAL_MACHINE)
    try:
        if not api.CredWriteW(ctypes.byref(record), 0):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        ctypes.memset(buf, 0, len(raw))
    if read(target) != raw:
        raise OSError("Could not verify the credential in Windows")
