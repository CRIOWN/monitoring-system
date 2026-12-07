"""Authenticated encryption; secrets never fall back to plaintext storage."""
from __future__ import annotations

import base64
import ctypes
import hashlib
import os


class SecretProtector:
    def __init__(self, mode=None):
        self.mode = mode or ('dpapi' if os.name == 'nt' else 'aesgcm')

    @staticmethod
    def _key():
        try:
            key = base64.b64decode(os.environ.get('GIT_CREDENTIAL_MASTER_KEY',''), validate=True)
            if len(key) != 32:
                raise ValueError()
            return key
        except Exception as exc:
            raise ValueError('请配置独立的 32 字节 Base64 GIT_CREDENTIAL_MASTER_KEY') from exc

    def encrypt(self, value: str, aad: bytes) -> bytes:
        if self.mode == 'dpapi':
            return b'D1'+self._dpapi(value.encode('utf-8'),aad,False)
        if self.mode != 'aesgcm':
            raise ValueError('不支持的凭据加密方式')
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        nonce = os.urandom(12)
        return b'A1'+nonce+AESGCM(self._key()).encrypt(nonce,value.encode('utf-8'),aad)

    def decrypt(self, value: bytes, aad: bytes) -> str:
        try:
            if value[:2] == b'D1':
                return self._dpapi(value[2:],aad,True).decode('utf-8')
            if value[:2] == b'A1':
                from cryptography.hazmat.primitives.ciphers.aead import AESGCM
                return AESGCM(self._key()).decrypt(value[2:14],value[14:],aad).decode('utf-8')
        except Exception as exc:
            raise ValueError('凭据无法解密，请使用原部署账户/主密钥，或删除后重建') from exc
        raise ValueError('凭据密文格式无效')

    @staticmethod
    def _dpapi(data: bytes, aad: bytes, decrypt: bool) -> bytes:
        if os.name != 'nt':
            raise ValueError('Windows DPAPI 凭据只能在原 Windows 部署环境解密')
        class Blob(ctypes.Structure):
            _fields_ = [('size',ctypes.c_uint32),('data',ctypes.POINTER(ctypes.c_ubyte))]
        def blob(value):
            buffer = ctypes.create_string_buffer(value)
            return Blob(len(value),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte))), buffer
        source, source_buffer = blob(data)
        entropy, entropy_buffer = blob(hashlib.sha256(aad).digest())
        result = Blob()
        crypt32 = ctypes.WinDLL('crypt32',use_last_error=True)
        kernel32 = ctypes.WinDLL('kernel32',use_last_error=True)
        method = crypt32.CryptUnprotectData if decrypt else crypt32.CryptProtectData
        method.argtypes = [ctypes.POINTER(Blob),ctypes.c_void_p,ctypes.POINTER(Blob),ctypes.c_void_p,
                           ctypes.c_void_p,ctypes.c_uint32,ctypes.POINTER(Blob)]
        method.restype = ctypes.c_int
        if not method(ctypes.byref(source),None,ctypes.byref(entropy),None,None,1,ctypes.byref(result)):
            raise ValueError('当前 Windows 部署账户无法使用 DPAPI 保护凭据')
        try:
            return ctypes.string_at(result.data,result.size)
        finally:
            kernel32.LocalFree.argtypes = [ctypes.c_void_p]
            kernel32.LocalFree.restype = ctypes.c_void_p
            kernel32.LocalFree(result.data)
