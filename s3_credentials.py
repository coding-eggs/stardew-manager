"""User-scoped Windows protection for one S3 endpoint/bucket. Never log key material."""
import base64
import ctypes as ct
from dataclasses import replace
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from manager import PREFIX,Problem


class _Blob(ct.Structure):
    _fields_=[('size',ct.c_uint32),('data',ct.c_void_p)]


def _protect(raw,scope,decrypt=False):
    if os.name!='nt':
        raise Problem('界面保存密钥需要 Windows。也可以使用 S3 环境变量。')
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


def _scope(storage):
    return ('FarmMods/S3/v1\n'+storage.endpoint.rstrip('/').lower()+'\n'+storage.bucket).encode()


def _pair(access,secret):
    if not (access and secret):
        raise Problem('请同时填写 Access Key 和 Secret Key。')
    if any(len(k)>4096 or any(c.isspace() or not c.isprintable() for c in k) for k in (access,secret)):
        raise Problem('密钥包含空白、控制字符或长度异常，请重新核对。')
    return access,secret


def seal(storage,access,secret):
    storage.validate()
    if not storage.s3:raise Problem('请先选择 S3 兼容仓库。')
    raw=json.dumps(_pair(access.strip(),secret.strip())).encode()
    encrypted=base64.b64encode(_protect(raw,_scope(storage))).decode('ascii')
    return replace(storage,sealed=encrypted)


def credentials(storage):
    if storage.sealed:
        try:
            data=base64.b64decode(storage.sealed,validate=True)
            access,secret=json.loads(_protect(data,_scope(storage),True))
            return _pair(access,secret)
        except (TypeError,ValueError,AttributeError):
            raise Problem('已保存的 S3 密钥无效，请重新填写。') from None
    access=os.getenv('SDV_S3_ACCESS_KEY','').strip()
    secret=os.getenv('SDV_S3_SECRET_KEY','').strip()
    if access and secret:return _pair(access,secret)
    try:
        path=Path(os.getenv('SDV_CREDENTIALS',Path.home()/'Desktop'/'Nexus'))
        lines=[s.strip() for s in path.read_text(encoding='utf-8-sig').splitlines() if s.strip()]
        access,secret=[s.split(':',1)[1].strip() for s in lines[1:3]]
        return _pair(access,secret)
    except (OSError,ValueError,IndexError):
        raise Problem('未找到本机密钥，请在仓库中填写 Access Key 和 Secret Key。') from None


def client(storage,probe=False):
    if not storage.s3:raise Problem('本地仓库模式不会连接 S3。')
    storage.validate()
    access,secret=credentials(storage)
    try:
        from minio import Minio
        from urllib3 import PoolManager,Timeout,Retry
        endpoint=urlsplit(storage.endpoint)
        http=PoolManager(timeout=Timeout(connect=5,read=8 if probe else 45),
                         retries=Retry(total=0 if probe else 1,redirect=0),
                         cert_reqs='CERT_REQUIRED')
        return Minio(endpoint.netloc,access_key=access,secret_key=secret,
                     secure=endpoint.scheme=='https',http_client=http)
    except Exception:
        raise Problem('无法初始化 S3。请检查服务地址、密钥和 minio 依赖。') from None


def probe(storage):
    """Read a known object's metadata, with a bucket-only check for an empty store."""
    from minio.error import S3Error
    conn=client(storage,probe=True)
    try:
        for filename in ('index.json','custom-index.json'):
            try:
                conn.stat_object(storage.bucket,PREFIX+filename)
                return '连接成功，可读取仓库清单的文件信息。未测试写入权限。'
            except S3Error as exc:
                if exc.code not in ('NoSuchKey','NoSuchObject','NotFound'):raise
        if conn.bucket_exists(storage.bucket):
            return '已连接到桶，暂未找到仓库清单。未测试写入权限。'
        raise Problem('没有找到该桶，请核对名称。')
    except S3Error as exc:
        messages={'NoSuchBucket':'桶不存在，请核对名称。',
                  'InvalidAccessKeyId':'Access Key 无效，请核对后重试。',
                  'SignatureDoesNotMatch':'签名不匹配，请检查密钥、服务地址和本机时间。',
                  'AccessDenied':'访问被拒绝，请核对密钥及仓库读取权限。'}
        raise Problem(messages.get(exc.code,'无法访问仓库，请检查服务地址、密钥和桶权限。')) from None
    except Problem:raise
    except Exception:
        raise Problem('无法连接服务，请检查网络、端口、协议及 HTTPS 证书。') from None

