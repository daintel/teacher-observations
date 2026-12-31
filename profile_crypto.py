import ctypes
import os
from ctypes import wintypes

from cryptography.fernet import Fernet


class DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]


def windows_protect(value: bytes, decrypt: bool = False) -> bytes:
    source = (ctypes.c_ubyte * len(value)).from_buffer_copy(value)
    input_blob = DataBlob(len(value), source)
    output_blob = DataBlob()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    operation = crypt32.CryptUnprotectData if decrypt else crypt32.CryptProtectData
    operation.argtypes = [ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p,
                          ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DataBlob)]
    operation.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    if not operation(ctypes.byref(input_blob), None, None, None, None, 1, ctypes.byref(output_blob)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(output_blob.pbData, output_blob.cbData)
    finally:
        kernel32.LocalFree(output_blob.pbData)


def encrypt_iin(iin: str) -> bytes:
    key = os.getenv("PROFILE_ENCRYPTION_KEY")
    if key:
        return b"fernet:" + Fernet(key.encode("ascii")).encrypt(iin.encode("ascii"))
    if os.name == "nt":
        return b"dpapi:" + windows_protect(iin.encode("ascii"))
    raise RuntimeError("Configure PROFILE_ENCRYPTION_KEY before storing personal data")


def decrypt_iin(value: bytes) -> str:
    if value.startswith(b"fernet:"):
        return Fernet(os.environ["PROFILE_ENCRYPTION_KEY"].encode("ascii")).decrypt(value[7:]).decode("ascii")
    if value.startswith(b"dpapi:") and os.name == "nt":
        return windows_protect(value[6:], decrypt=True).decode("ascii")
    raise ValueError("Unsupported IIN encryption format")
