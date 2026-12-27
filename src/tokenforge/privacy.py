"""Use Windows user-scope DPAPI for raw captures."""

from __future__ import annotations

import ctypes
import re
from ctypes import wintypes


class DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]


def windows_protect(data: bytes, *, decrypt: bool = False) -> bytes:
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    operation = crypt32.CryptUnprotectData if decrypt else crypt32.CryptProtectData
    blob_pointer = ctypes.POINTER(DataBlob)
    operation.argtypes = [
        blob_pointer, ctypes.c_void_p, blob_pointer, ctypes.c_void_p,
        ctypes.c_void_p, wintypes.DWORD, blob_pointer,
    ]
    operation.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    buffer = ctypes.create_string_buffer(data)
    source = DataBlob(len(data), ctypes.addressof(buffer))
    result = DataBlob()
    ui_forbidden = 0x01
    if not operation(ctypes.byref(source), None, None, None, None, ui_forbidden, ctypes.byref(result)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        kernel32.LocalFree(result.data)


SENSITIVE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)"
    r"|(?:authorization|proxy-authorization)[\x22']?\s*[:=][^\r\n]*"
    r"|(?:password|passwd|secret|api[_-]?key|(?:access[_-]?|refresh[_-]?)?token)[\x22']?\s*[:=][^\r\n]*"
    r"|(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|mssql)://[^\s]+"
    r"|\b(?:sk-|gh[pousr]_|github_pat_|AKIA|xox[baprs]-)[\w.-]{8,}"
    r"|\bbearer +[^\s]+", re.I)


def redact(value):
    """Apply best-effort masks to JSON keys, values and both output streams."""
    if isinstance(value, str):
        return SENSITIVE.sub("[REDACTED]", value)
    if isinstance(value, (tuple, list)):
        return [redact(v) for v in value]
    if isinstance(value, dict):
        if value.get("encoding") == "base64":
            return {"encoding": "withheld", "data": "[binary withheld]"}
        return {redact(k): redact(v) for k, v in value.items()}
    return value
