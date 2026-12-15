"""Install a small, reversible PowerShell hook for the current Windows user."""
import codecs
import ctypes
import hashlib
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from manager import Problem, is_link


def documents_folder():
    # CSIDL_PERSONAL follows folder redirection, including OneDrive Documents.
    path = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, path) or not path.value:
        raise Problem('找不到当前用户的文档目录。')
    return Path(path.value)


def _literal(path):
    # Keep the added bytes ASCII even in BOM-less Windows PowerShell profiles.
    # PS also treats smart quotes as delimiters. Only emit printable ASCII here.
    units = str(path).encode('utf-16-le')
    parts = []
    for i in range(0, len(units), 2):
        n = int.from_bytes(units[i:i+2], 'little')
        parts.append(chr(n).replace("'", "''") if 32 <= n < 127 else f"' + [char]{n} + '")
    return "('" + ''.join(parts) + "')"


def _hook(script, created):
    ident = hashlib.sha256(str(script).casefold().encode()).hexdigest()[:16]
    path = _literal(script)
    marker = f'# >>> FarmMods sdv {ident}'
    block = (f'{marker} {"new" if created else "append"}\r\n'
             f'if (Test-Path -LiteralPath {path} -PathType Leaf) {{ . {path} }}\r\n'
             f'# <<< FarmMods sdv {ident}\r\n')
    return marker, block if created else '\r\n' + block


def _profile_bytes(before, script, enable):
    raw = before or b''
    codec = 'ascii'
    for bom, encoding in [(codecs.BOM_UTF32_LE, 'utf-32-le'), (codecs.BOM_UTF32_BE, 'utf-32-be'),
                          (codecs.BOM_UTF16_LE, 'utf-16-le'), (codecs.BOM_UTF16_BE, 'utf-16-be')]:
        if raw.startswith(bom):
            codec = encoding
            break
    marker, block = _hook(script, before is None)
    if marker.encode(codec) not in raw:
        if not enable:
            return before
        if '# SIG # Begin signature block'.encode(codec) in raw or (codec == 'ascii' and b'\0' in raw):
            raise Problem('PowerShell 启动脚本已签名或编码不受支持，已保留原文件。')
        return raw + block.encode(codec)
    # Never strip arbitrary text between markers. Only remove our exact bytes.
    for created in (False, True):
        owned = _hook(script, created)[1].encode(codec)
        if owned in raw:
            if enable:
                return before
            rest = raw.replace(owned, b'', 1)
            return None if created and not rest else rest
    raise Problem('FarmMods 补全段已被手动修改，已保留原文件。')


def _read(path):
    if not os.path.lexists(path):
        return None
    if is_link(path) or not path.is_file() or path.stat().st_nlink > 1:
        raise Problem('无法安全修改链接或特殊文件 ' + str(path))
    return path.read_bytes()


def _write(path, before, after):
    if before == after:
        return
    if _read(path) != before:
        raise Problem('文件已被其他程序修改，请重试。' + str(path))
    if after is None:
        path.unlink()
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temp = Path(file.name)
    try:
        temp.write_bytes(after)
        if _read(path) != before:
            raise Problem('文件已被其他程序修改，请重试。' + str(path))
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def configure(app, documents, source):
    """None removes the managed registration. Other values refresh it in place."""
    script = app / 'resources' / 'sdv-completion.ps1'
    enabled = source is not None
    header = b'# FarmMods managed sdv completion\r\n'
    previous = _read(script)
    if previous is not None and not previous.startswith(header):
        raise Problem('补全脚本路径已被其他文件占用。')
    generated = header + source.encode('ascii') + b'\r\n' if enabled else None
    edits = []
    for shell in ('WindowsPowerShell', 'PowerShell'):
        profile = documents / shell / 'profile.ps1'
        if os.path.lexists(profile.parent) and is_link(profile.parent):
            raise Problem('PowerShell 配置目录为链接，已跳过。' + str(profile.parent))
        before = _read(profile)
        edits.append((profile, before, _profile_bytes(before, script, enabled)))
    edits.insert(0 if enabled else len(edits), (script, previous, generated))
    done = []
    try:
        for path, before, after in edits:
            _write(path, before, after)
            if before != after:
                done.append((path, before, after))
    except Exception:
        for path, before, after in reversed(done):
            _write(path, after, before)
        raise
