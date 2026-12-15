"""Windows DPAPI for the current user. Callers supply distinct purpose strings."""
import ctypes as ct
import os
from manager import Problem


class _Blob(ct.Structure):
    _fields_=[('size',ct.c_uint32),('data',ct.c_void_p)]


def protect(raw,scope,decrypt=False):
    if os.name!='nt':
        raise Problem('加密保存密钥需要 Windows。也可以使用环境变量。')
    crypto=ct.WinDLL('crypt32')
    kernel=ct.WinDLL('kernel32')
    op=crypto.CryptUnprotectData if decrypt else crypto.CryptProtectData
    blob=ct.POINTER(_Blob)
    op.argtypes=[blob,ct.c_void_p,blob,ct.c_void_p,ct.c_void_p,ct.c_uint32,blob]
    op.restype=ct.c_int
    kernel.LocalFree.argtypes=[ct.c_void_p]
    kernel.LocalFree.restype=ct.c_void_p
    source=ct.create_string_buffer(raw)
    entropy=ct.create_string_buffer(scope)
    inp=_Blob(len(raw),ct.addressof(source))
    salt=_Blob(len(scope),ct.addressof(entropy))
    out=_Blob()
    try:
        # CRYPTPROTECT_UI_FORBIDDEN. No LOCAL_MACHINE flag.
        if not op(ct.byref(inp),None,ct.byref(salt),None,None,1,ct.byref(out)):
            raise Problem('Windows 无法解密这组密钥，请重新填写并保存。' if decrypt
                          else 'Windows 无法加密密钥，设置未保存。')
        return ct.string_at(out.data,out.size)
    finally:
        ct.memset(source,0,len(source))
        if out.data:
            ct.memset(out.data,0,out.size)
            kernel.LocalFree(out.data)
