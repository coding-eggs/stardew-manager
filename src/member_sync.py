"""User-initiated sync of catalog archives. Shared by the GUI and personal CLI."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
import tempfile
import threading
from pathlib import Path
import zipfile

from manager import APP, Problem, locked
from packs import _has_base
from repository import Storage, put_archive
import translation_delta
from update_sources import VALIDATE, PermissionDenied, RateLimited, fetch_upstream, request

BUNDLE = APP / 'private-zh.zip'


def selection(lib, preset=None, *, complete=True):
    if preset == 'translations':
        rows = [e for e in lib.rows if e['source'] == 'local']
    else:
        rows = lib.preset_plan(preset).files if preset else lib.rows
        if preset:
            # A preferred merged translation can mask its upstream file in the
            # install plan. The sync plan needs that file to reconstruct it.
            for patch in list(rows):
                if patch['source'] == 'local':
                    target = lib.by_file[patch['targetFileId']]
                    rows.extend(lib.by_file[i] for i in target['translationFileIds'] if i > 0)
        if not complete:
            rows = [e for e in rows if e['source'] != 'local']
    return list({e['sha256']: e for e in rows}.values())


def membership(key):
    if not key or not key.isascii() or not key.isprintable() or ' ' in key:
        raise Problem('请填写 Nexus API Key，或配置 NEXUS_API_KEY。')
    try:
        account = request(VALIDATE, ('api.nexusmods.com',), key=key)
    except Problem:
        raise
    except Exception:
        raise Problem('无法核对会员状态，请检查网络或密钥。') from None
    if not isinstance(account, dict) or account.get('is_premium') is not True:
        raise Problem('未确认当前账号具有 Nexus Premium 权限，已停止。')
    return key


@dataclass
class Batch:
    storage: Storage
    pending: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    existing: int = 0
    added: int = 0
    skipped: int = 0
    generated: int = 0
    recipes: dict = field(default_factory=dict)
    verified: dict = field(default_factory=dict)

    @property
    def nexus(self):
        return sum(e['source'] == 'nexus' for e in self.pending)

    def summary(self):
        generated = f'（含补全汉化 {self.generated}）' if self.generated else ''
        return (f'新增 {self.added}{generated}，已存在 {self.existing}，未随附 {len(self.missing)}，'
                f'失败 {len(self.errors)}，未执行 {self.skipped}。')


def scan(cache, rows, stop=None, progress=None, *, standalone=False):
    batch = Batch(cache.storage)
    bundled = standalone and BUNDLE.is_file()
    if not standalone and any(e['source'] == 'local' for e in rows):
        batch.recipes = translation_delta.rules()
    for n, entry in enumerate(rows, 1):
        if stop and stop.is_set():
            batch.skipped = len(batch.pending) + len(rows) - n + 1
            batch.pending.clear()
            break
        if progress:
            progress('核对仓库', n, len(rows), entry['name'])
        try:
            if _has_base(cache, entry):
                batch.existing += 1
                if entry.get('fileId'):
                    batch.verified[entry['fileId']] = entry
                continue
        except Problem as exc:
            if cache.storage.s3:
                raise
            batch.errors.append((entry, str(exc)))
            continue
        if entry['source'] == 'local' and not bundled and entry['fileId'] not in batch.recipes:
            batch.missing.append(entry)
        elif entry['source'] in ('nexus', 'github', 'local'):
            batch.pending.append(entry)
        else:
            raise Problem('不支持的下载来源。')
    return batch


def _translation(entry, target):
    with zipfile.ZipFile(BUNDLE) as bundle:
        item = bundle.getinfo(entry['sha256'])
        if item.file_size != entry['bytes']:
            raise Problem('内嵌汉化大小不符。')
        target.write_bytes(bundle.read(item))


def transfer(cache, entry, credential, stop, batch):
    source = entry['source']
    for attempt in range(3):
        if stop.is_set():
            return None
        with tempfile.TemporaryDirectory(prefix='farmmods-sync-') as tmp:
            archive = Path(tmp) / 'download.part'
            if source == 'local':
                if entry['fileId'] in batch.recipes:
                    data = translation_delta.generate(cache, entry, batch.recipes[entry['fileId']], batch.verified)
                    archive.write_bytes(data)
                else:
                    _translation(entry, archive)
            else:
                record = dict(entry, updateSource='GitHub' if source == 'github' else 'Nexus',
                              asset=entry['url'], updateFileId=entry.get('fileId'))
                try:
                    fetch_upstream(record, archive, credential=credential if source == 'nexus' else False)
                except RateLimited:
                    stop.set()
                    raise
                except PermissionDenied:
                    raise
                except Problem:
                    if attempt == 2:
                        raise
                    stop.wait(2 ** attempt)
                    continue
            # Generated, embedded and remote files all use the same verified storage path.
            return put_archive(cache, entry, archive)


def execute(home, cache, batch, credential, *, jobs=3, stop=None, progress=None):
    stop = stop or threading.Event()
    if not batch.pending or stop.is_set():
        if batch.pending:
            batch.skipped += len(batch.pending)
        return batch
    with locked(home):
        if batch.storage != cache.storage or Storage.load(home) != batch.storage:
            raise Problem('仓库设置已变化，请重新打开仓库。')
        if batch.nexus:
            credential = membership(credential)
        if cache.storage.s3:
            cache.connect()
        upstream = [e for e in batch.pending if e['source'] != 'local']
        patches = [e for e in batch.pending if e['source'] == 'local']
        for group in (upstream, patches):
            if stop.is_set():
                batch.skipped += len(group)
            elif group:
                _phase(cache, batch, group, credential, jobs, stop, progress)
    return batch


def _phase(cache, batch, group, credential, jobs, stop, progress):
    generating = group[0]['source'] == 'local' and bool(batch.recipes)
    if progress:
        progress('正在补全汉化' if generating else '正在入库', 0, len(group), group[0]['name'])
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        futures = {pool.submit(transfer, cache, e, credential, stop, batch): e for e in group}
        try:
            for n, future in enumerate(as_completed(futures), 1):
                entry = futures[future]
                try:
                    created = future.result()
                except Exception as exc:
                    # Never surface signed mirror URLs or API response bodies.
                    status = str(exc) if isinstance(exc, Problem) else type(exc).__name__
                    batch.errors.append((entry, status))
                else:
                    if created is None:
                        batch.skipped += 1
                        continue
                    if entry['source'] != 'local' and entry.get('fileId'):
                        batch.verified[entry['fileId']] = entry
                    if created:
                        batch.added += 1
                        batch.generated += int(generating)
                        status = '汉化已补全' if generating else '已入库'
                    else:
                        batch.existing += 1
                        status = '已存在'
                if progress:
                    progress(status, n, len(group), entry['name'])
        except KeyboardInterrupt:
            stop.set()
            for f in futures:
                f.cancel()
            raise
